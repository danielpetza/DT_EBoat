import argparse
import json
from pathlib import Path
import sys

from boat import export_port_requests
from simulate_schedule import load_boats_from_requests


def _pick_auto(options: list[dict], orig_out: float, max_shift_h: float, min_saving: float) -> dict | None:
    # Sceglie l'opzione con rank migliore entro max_shift_h e almeno min_saving.
    for opt in sorted(options, key=lambda o: o["rank"]):
        if opt.get("is_current"):
            return None  # l'attuale è già ottima o migliore di ogni alternativa ammissibile
        shift_h = abs(opt["out_hour"] - orig_out)
        saving = opt.get("port_saving_vs_current_eur")
        if shift_h <= max_shift_h and saving is not None and saving >= min_saving:
            return opt
    return None


def _pick_interactive(options: list[dict]) -> dict | None:
    # Chiede da terminale il rank da accettare (Invio = mantieni orario attuale).
    by_rank = {opt["rank"]: opt for opt in options}
    while True:
        raw = input("Inserisci il rank da accettare (Invio per mantenere l'orario attuale): ").strip()
        if raw == "":
            return None
        if raw.isdigit() and int(raw) in by_rank:
            chosen = by_rank[int(raw)]
            return None if chosen.get("is_current") else chosen
        print(f"Valore non valido. Rank disponibili: {sorted(by_rank)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Negoziazione finestre di uscita (Trip Advisor).")
    parser.add_argument("requests", nargs="?", default="port_requests.json")
    parser.add_argument("schedule", nargs="?", default="port_schedule.json")
    parser.add_argument("-o", "--output", default="port_requests_negotiated.json")
    parser.add_argument("--auto", action="store_true", help="Accetta automaticamente secondo policy.")
    parser.add_argument("--max-shift", type=float, default=2.0, help="Spostamento massimo accettato (ore).")
    parser.add_argument("--min-saving", type=float, default=0.05, help="Risparmio minimo del porto (EUR).")
    args = parser.parse_args()

    req_path, sch_path = Path(args.requests), Path(args.schedule)
    if not req_path.exists() or not sch_path.exists():
        print(f"[ERRORE] File mancante tra {req_path} e {sch_path}.")
        sys.exit(1)

    with open(req_path, "r", encoding="utf-8") as f:
        req_meta = json.load(f)
    with open(sch_path, "r", encoding="utf-8") as f:
        schedule = json.load(f)

    boats = load_boats_from_requests(str(req_path))
    changed = False
    found_recs = False

    for boat in boats:
        bdata = schedule["boats"].get(boat.boat_id, {})
        recs = bdata.get("trip_recommendations")
        if not recs:
            continue
        if boat.trip is None:
            print(f"[ATTENZIONE] {boat.boat_id} ha trip_recommendations nello schedule, ma è una barca senza trip: ignorate.")
            continue

        found_recs = True

        orig_out, orig_ret = boat.trip.out_hour, boat.trip.return_hour
        print(f"\n=== Proposte Trip Advisor per {boat.boat_id} (attuale: {orig_out:.2f} - {orig_ret:.2f}) ===")
        print(f"{'Rank':>4} | {'Finestra':<13} | {'Shift (h)':>9} | {'Costo porto (EUR)':>17} | {'Risparmio (EUR)':>15} | Note")
        print("-" * 82)
        for opt in sorted(recs, key=lambda o: o["rank"]):
            shift = opt["out_hour"] - orig_out
            sav = opt.get("port_saving_vs_current_eur")
            sav_str = f"{sav:+.4f}" if sav is not None else "n/d"
            note = "ATTUALE" if opt.get("is_current") else ""
            print(
                f"{opt['rank']:>4} | {opt['window_label']:<13} | {shift:+9.2f} | "
                f"{opt['port_net_cost_eur']:>17.4f} | {sav_str:>15} | {note}"
            )

        chosen = (
            _pick_auto(recs, orig_out, args.max_shift, args.min_saving)
            if args.auto
            else _pick_interactive(recs)
        )

        if chosen is None:
            print(f"[{boat.boat_id}] Nessun cambio: confermato {orig_out:.2f} - {orig_ret:.2f}.")
            continue

        try:
            boat.update_trip_window(chosen["out_hour"], chosen["return_hour"])
        except ValueError as e:
            print(f"[{boat.boat_id}] Proposta rifiutata dai vincoli di bordo: {e}")
            continue

        changed = True
        sav = chosen.get("port_saving_vs_current_eur")
        sav_str = f"{sav:+.4f} EUR" if sav is not None else "n/d"
        print(f"[{boat.boat_id}] Accettata fascia {chosen['window_label']} (risparmio porto: {sav_str}).")

    if not found_recs:
        print("\n[INFO] Nessuna proposta Trip Advisor presente nel file (trip_recommendations è null o vuoto).")
        sys.exit(0)

    if not changed:
        print("\nNessuna modifica richiesta: il port_schedule.json attuale è già definitivo.")
        sys.exit(0)

    export_port_requests(
        boats=boats,
        filepath=args.output,
        date=req_meta["date"],
        dt_hours=req_meta["dt_hours"],
        schema_version=req_meta.get("schema_version", "1.0"),
    )
    print(f"\nSalvato {args.output}. Invialo al porto per il ricalcolo Day-Ahead definitivo.")


if __name__ == "__main__":
    main()