import json
from boat import Boat, BoatType, Trip


def load_boats_from_requests(requests_path: str) -> list[Boat]:
    with open(requests_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    boats = []
    for b in data["boats"]:
        trip_obj = None
        if b["trip"] is not None:
            t = b["trip"]
            soc_fin = t["soc_final_target"] if t["soc_final_target"] is not None else b["soc_min"]
            trip_obj = Trip(
                out_hour=t["out_hour"],
                return_hour=t["return_hour"],
                trip_energy_kwh=t["trip_energy_kwh"],
                soc_final_target=soc_fin,
            )

        boats.append(
            Boat(
                boat_id=b["boat_id"],
                boat_type=BoatType(b["boat_type"]),
                battery_capacity_kwh=b["battery_capacity_kwh"],
                p_charge_max_kw=b["p_charge_max_kw"],
                p_discharge_max_kw=b["p_discharge_max_kw"],
                charge_efficiency=b["charge_efficiency"],
                discharge_efficiency=b["discharge_efficiency"],
                b2g_enabled=b["b2g_enabled"],
                arrival_hour=b["arrival_hour"],
                departure_hour=b["departure_hour"],
                soc_initial=b["soc_initial"],
                soc_target=b["soc_target"],
                soc_min=b["soc_min"],
                soc_max=b["soc_max"],
                trip=trip_obj,
            )
        )
    return boats


def _build_nav_power_map(
    n_steps: int,
    dt: float,
    trip: Trip,
    nav_profile: str = "uniform",
) -> dict[int, float]:
    """
    Costruisce la mappa {step_index: potenza_navigazione_kw} per gli step in mare.
    In entrambi i profili l'energia totale consumata coincide esattamente con trip.trip_energy_kwh.
      - 'uniform'   : potenza costante su tutta l'uscita.
      - 'realistic' : 3 fasi (25% andata ad alta potenza, 50% sosta/rada ausiliari, 25% rientro).
    """
    sea_steps = [
        t
        for t in range(n_steps)
        if (trip.out_hour - 1e-6) <= (t * dt) < (trip.return_hour - 1e-6)
    ]
    if not sea_steps:
        return {}

    if nav_profile == "uniform" or len(sea_steps) < 3:
        p_const = trip.trip_energy_kwh / (len(sea_steps) * dt)
        return {t: p_const for t in sea_steps}

    if nav_profile == "realistic":
        n = len(sea_steps)
        weights = []
        for i in range(n):
            frac = i / n
            if frac < 0.25 or frac >= 0.75:
                weights.append(1.0)   # trasferimento andata / rientro
            else:
                weights.append(0.15)  # sosta in rada

        w_sum = sum(weights)
        return {
            t: (trip.trip_energy_kwh * (w / w_sum)) / dt
            for t, w in zip(sea_steps, weights)
        }

    raise ValueError(f"nav_profile non supportato: '{nav_profile}' (usa 'uniform' o 'realistic').")


def _set_nav_power(boat: Boat, power_kw: float, is_departure: bool) -> None:
    # Imposta o aggiorna la potenza di navigazione durante l'uscita in mare.
    if not is_departure:
        boat.arrive_at_port()
    boat.depart(power_kw)


def run_boat_day_from_schedule(
    boat: Boat,
    schedule: dict,
    nav_profile: str = "uniform",
) -> dict:
    dt = schedule["dt_hours"]
    bdata = schedule["boats"][boat.boat_id]
    net_power_kw = bdata["net_power_kw"]
    expected_soc = bdata["expected_soc"]
    n_steps = len(net_power_kw)

    nav_power_map: dict[int, float] = {}
    if boat.boat_type == BoatType.RESIDENT and boat.trip is not None:
        nav_power_map = _build_nav_power_map(n_steps, dt, boat.trip, nav_profile=nav_profile)

    errors = []
    soc_at_out = None
    last_nav_kw = None

    soc_simulated: list[float | None] = [None] * n_steps
    nav_power_series: list[float] = [0.0] * n_steps
    charge_power_series: list[float] = [0.0] * n_steps
    b2g_power_series: list[float] = [0.0] * n_steps

    for t, p_kw in enumerate(net_power_kw):
        hour = t * dt
        if hour < boat.arrival_hour or hour >= boat.departure_hour:
            continue

        if boat.trip is not None:
            if abs(hour - boat.trip.out_hour) < 1e-6:
                soc_at_out = boat.soc_current
            elif abs(hour - boat.trip.return_hour) < 1e-6:
                boat.arrive_at_port()
                last_nav_kw = None

        in_sea = t in nav_power_map
        if in_sea:
            step_nav_kw = nav_power_map[t]
            is_dep = last_nav_kw is None
            if is_dep or abs(step_nav_kw - last_nav_kw) > 1e-9:
                _set_nav_power(boat, step_nav_kw, is_departure=is_dep)
                last_nav_kw = step_nav_kw
            nav_power_series[t] = step_nav_kw
        else:
            if p_kw > 1e-5:
                boat.start_charging(p_kw)
                charge_power_series[t] = p_kw
            elif p_kw < -1e-5:
                boat.start_b2g(-p_kw)
                b2g_power_series[t] = -p_kw
            else:
                boat.stop_port_operation()

        soc_before = boat.soc_current
        soc_simulated[t] = soc_before
        if expected_soc[t] is not None:
            errors.append((t, hour, soc_before, expected_soc[t], abs(soc_before - expected_soc[t])))

        boat.step(dt)

    max_step = max(errors, key=lambda item: item[4]) if errors else None
    final_target = boat.trip.soc_final_target if boat.trip is not None else boat.soc_target

    return {
        "boat_id": boat.boat_id,
        "max_abs_err": max_step[4] if max_step else 0.0,
        "worst_hour": max_step[1] if max_step else None,
        "soc_at_out": soc_at_out,
        "soc_end": boat.soc_current,
        "target_out": boat.soc_target,
        "target_end": final_target,
        # Nuove serie temporali per il Digital Twin di bordo
        "nav_profile": nav_profile,
        "soc_simulated": soc_simulated,
        "soc_expected": expected_soc,
        "charge_power_kw": charge_power_series,
        "b2g_power_kw": b2g_power_series,
        "nav_power_kw": nav_power_series,
    }