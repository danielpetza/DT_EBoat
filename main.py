import argparse
import json
from pathlib import Path
import sys
from simulate_schedule import load_boats_from_requests, run_boat_day_from_schedule


def _trip_window_str(bdata: dict) -> str:
    # Ricava la fascia di uscita dalle presence_windows_hours dello schedule.
    windows = bdata.get("presence_windows_hours", [])
    if len(windows) >= 2:
        return f"{windows[0][1]:.2f}-{windows[1][0]:.2f}"
    return "-"


def _print_economic_summary(schedule: dict, baseline: dict | None = None) -> None:
    # Stampa il riepilogo economico dello schedule e, se presente, il confronto pre/post.
    cur_summary = schedule.get("port_summary", {})
    cur_cost = cur_summary.get("port_net_cost_eur")
    cur_b2g = sum(b.get("b2g_revenue_eur", 0.0) for b in schedule.get("boats", {}).values())

    print("\n=== Riepilogo economico porto ===")
    if cur_cost is not None:
        print(f"Costo netto porto        : {cur_cost:+.4f} EUR (valore negativo = ricavo netto)")
    print(f"Ricavo B2G totale flotta : {cur_b2g:.4f} EUR")

    if baseline is None:
        return

    base_summary = baseline.get("port_summary", {})
    base_cost = base_summary.get("port_net_cost_eur")
    base_b2g = sum(b.get("b2g_revenue_eur", 0.0) for b in baseline.get("boats", {}).values())

    print("\n=== Confronto negoziazione (Prima -> Dopo) ===")
    if base_cost is not None and cur_cost is not None:
        saving = base_cost - cur_cost
        print(
            f"Costo netto porto : {base_cost:+.4f} -> {cur_cost:+.4f} EUR "
            f"(risparmio porto: {saving:+.4f} EUR)"
        )
    print(
        f"Ricavo B2G flotta : {base_b2g:.4f} -> {cur_b2g:.4f} EUR "
        f"(delta: {cur_b2g - base_b2g:+.4f} EUR)"
    )

    print(
        f"\n{'Barca':<14} | {'Viaggio (prima -> dopo)':<25} | "
        f"{'Carica kWh':>10} | {'B2G kWh':>8} | {'Delta B2G EUR':>13}"
    )
    print("-" * 82)
    for bid, cur_b in schedule.get("boats", {}).items():
        base_b = baseline.get("boats", {}).get(bid, {})
        w_before = _trip_window_str(base_b)
        w_after = _trip_window_str(cur_b)
        if w_before == "-" and w_after == "-":
            trip_str = "-"
        elif w_before != w_after:
            trip_str = f"{w_before} -> {w_after}"
        else:
            trip_str = f"{w_after} (invariato)"

        chg = cur_b.get("total_charge_kwh", 0.0)
        dis = cur_b.get("total_b2g_discharge_kwh", 0.0)
        rev_delta = cur_b.get("b2g_revenue_eur", 0.0) - base_b.get("b2g_revenue_eur", 0.0)
        print(f"{bid:<14} | {trip_str:<25} | {chg:>10.2f} | {dis:>8.2f} | {rev_delta:>+13.4f}")


def main():
    parser = argparse.ArgumentParser(description="Verifica fisica ed economica dello schedule del porto.")
    parser.add_argument("requests", nargs="?", default="port_requests.json")
    parser.add_argument("schedule", nargs="?", default="port_schedule.json")
    parser.add_argument(
        "-b",
        "--baseline",
        default=None,
        help="Schedule pre-negoziazione con cui confrontare costi, B2G e fasce di uscita.",
    )
    args = parser.parse_args()

    req_path, sch_path = Path(args.requests), Path(args.schedule)
    if not req_path.exists():
        print(f"[ERRORE] File mancante: {req_path} (lancia prima: python generate_json.py)")
        sys.exit(1)
    if not sch_path.exists():
        print(f"[ERRORE] File mancante: {sch_path} (scaricalo dalla dashboard del porto)")
        sys.exit(1)

    boats = load_boats_from_requests(str(req_path))
    with open(sch_path, "r", encoding="utf-8") as f:
        schedule = json.load(f)

    baseline = None
    if args.baseline:
        base_path = Path(args.baseline)
        if not base_path.exists():
            print(f"[ERRORE] File baseline mancante: {base_path}")
            sys.exit(1)
        with open(base_path, "r", encoding="utf-8") as f:
            baseline = json.load(f)

    tol = 1e-3
    all_ok = True

    for boat in boats:
        if boat.boat_id not in schedule["boats"]:
            print(f"[ERRORE] {boat.boat_id} assente in {sch_path}")
            all_ok = False
            continue

        res = run_boat_day_from_schedule(boat, schedule)
        aligned = res["max_abs_err"] <= tol
        target_ok = res["soc_end"] + tol >= res["target_end"]
        out_ok = res["soc_at_out"] is None or (res["soc_at_out"] + tol >= res["target_out"])
        ok = aligned and target_ok and out_ok
        all_ok = all_ok and ok

        stato = "OK" if ok else "SCARTO"
        out_str = (
            f" | SoC uscita={res['soc_at_out']:.2%} (target {res['target_out']:.0%})"
            if res["soc_at_out"] is not None
            else ""
        )
        print(
            f"[{stato}] {res['boat_id']}: max scarto={res['max_abs_err']:.5f} "
            f"(ora {res['worst_hour']}){out_str} | SoC finale={res['soc_end']:.2%} "
            f"(target {res['target_end']:.0%})"
        )

    _print_economic_summary(schedule, baseline)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()