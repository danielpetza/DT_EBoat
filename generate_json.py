from boat import Boat, BoatType, Trip, export_port_requests

flotta = [
    Boat(
        boat_id="transit_01",
        boat_type=BoatType.TRANSIT,
        battery_capacity_kwh=40.0,
        p_charge_max_kw=11.0,
        p_discharge_max_kw=11.0,
        b2g_enabled=True,
        arrival_hour=8.0,
        departure_hour=18.0,
        soc_initial=0.3,
        soc_target=0.9,
    ),
    Boat(
        boat_id="resident_01",
        boat_type=BoatType.RESIDENT,
        battery_capacity_kwh=30.0,
        p_charge_max_kw=11.0,
        p_discharge_max_kw=11.0,
        b2g_enabled=True,
        arrival_hour=0.0,
        departure_hour=24.0,
        soc_initial=0.5,
        soc_target=0.9,
        trip=Trip(
            out_hour=10.0,
            return_hour=13.0,
            trip_energy_kwh=12.0,
            soc_final_target=0.8,
        ),
    ),
    Boat(
        boat_id="resident_02",
        boat_type=BoatType.RESIDENT,
        battery_capacity_kwh=45.0,
        p_charge_max_kw=11.0,
        p_discharge_max_kw=11.0,
        b2g_enabled=True,
        arrival_hour=0.0,
        departure_hour=24.0,
        soc_initial=0.4,
        soc_target=0.9,
        trip=Trip(
            out_hour=14.0,
            return_hour=17.0,
            trip_energy_kwh=18.0,
            soc_final_target=0.8,
        ),
    
)
]

if __name__ == "__main__":
    export_port_requests(flotta, filepath="port_requests.json", date="2026-06-01")
    print(f"Generato file json con {len(flotta)} barche.")