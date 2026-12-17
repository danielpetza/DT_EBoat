from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, List
import json

class BoatState(Enum):
    IN_PORTO_FERMA = "IN_PORTO_FERMA"
    IN_CARICA = "IN_CARICA"
    IN_B2G = "IN_B2G"
    IN_NAVIGAZIONE = "IN_NAVIGAZIONE"

class BoatType(Enum):
    TRANSIT = "transit"
    RESIDENT = "resident"

@dataclass
class Trip:
    out_hour: float           # ora di uscita in mare (0.0 - 24.0)
    return_hour: float        # ora di rientro in porto (0.0 - 24.0)
    trip_energy_kwh: float    # energia richiesta dal viaggio (kWh) / consumo netto lato batteria
    soc_final_target: float   # SoC desiderato a fine giornata [0, 1]

    def to_dict(self) -> dict:
        return {
            "out_hour": self.out_hour,
            "return_hour": self.return_hour,
            "trip_energy_kwh": self.trip_energy_kwh,
            "soc_final_target": self.soc_final_target,
        }

@dataclass
class Boat:
    # VARIABILI PRESE DAL FILE ENTITIES.PY (quasi tutte)
    # Identificativo della barca (es. 'boat_1').
    boat_id: str

    # --- Caratteristiche fisiche della barca ---
    battery_capacity_kwh: float          # capacità della batteria di bordo
    p_charge_max_kw: float                # potenza massima di ricarica (7-50 kW)
    p_discharge_max_kw: float = 0.0       # potenza massima in scarica (B2G), 0 se non abilitata
    charge_efficiency: float = 0.95       # efficienza di conversione in carica
    discharge_efficiency: float = 0.95    # efficienza di conversione in scarica (B2G)

    # --- Stato energetico ---
    soc_initial: float = 0.5              # SoC all'arrivo, in frazione [0, 1]
    soc_target: float = 0.9               # SoC desiderato alla partenza, in frazione [0, 1]
    soc_min: float = 0.1                  # SoC minimo operativo (tutela batteria)
    soc_max: float = 1.0                  # SoC massimo operativo

    # --- B2G ---
    # Se True la barca può anche restituire energia al porto (serve un caricatore
    # bidirezionale); se False p_discharge_max_kw deve restare 0.
    b2g_enabled: bool = False

    # --- Tipologia e pianificazione (ore decimali 0.0 - 24.0) ---
    boat_type: BoatType = BoatType.TRANSIT
    arrival_hour: float = 0.0             # ora di arrivo in porto (es. 9.5 = 09:30)
    departure_hour: float = 24.0          # ora di partenza dal porto
    trip: Optional[Trip] = None           # obbligatorio se RESIDENT, None se TRANSIT

    # --- Stato dinamico in tempo reale (gestito a bordo) ---
    # VARIABILI NUOVE
    soc_current: float = field(init=False)
    state: BoatState = field(default=BoatState.IN_PORTO_FERMA, init=False)
    active_power_kw: float = field(default=0.0, init=False)

    # Viene eseguito subito dopo aver creato l'oggetto e copiamo il valore soc_initial all'interno si soc_current
    def __post_init__(self):
        self._validate()
        self.soc_current = self.soc_initial
        
    # Metodo per controllare errori di impostazione nelle variabili ripreso dal file entities.py degli elettrici
    def _validate(self):
        # Controlli di coerenza sui parametri della batteria
        if self.battery_capacity_kwh <= 0:
            raise ValueError(f"[{self.boat_id}] battery_capacity_kwh deve essere > 0")
        if self.p_charge_max_kw <= 0:
            raise ValueError(f"[{self.boat_id}] p_charge_max_kw deve essere > 0")
        if self.p_discharge_max_kw < 0:
            raise ValueError(f"[{self.boat_id}] p_discharge_max_kw deve essere >= 0")
        if not self.b2g_enabled and self.p_discharge_max_kw != 0.0:
            raise ValueError(f"[{self.boat_id}] Se b2g_enabled=False, p_discharge_max_kw deve essere 0")
        if not (0.0 < self.charge_efficiency <= 1.0) or not (0.0 < self.discharge_efficiency <= 1.0):
            raise ValueError(f"[{self.boat_id}] I rendimenti devono essere in (0, 1]")
        if not (0.0 <= self.soc_min <= self.soc_max <= 1.0):
            raise ValueError(f"[{self.boat_id}] Limiti SoC non validi: [{self.soc_min}, {self.soc_max}]")
        if not (self.soc_min <= self.soc_initial <= self.soc_max):
            raise ValueError(f"[{self.boat_id}] soc_initial fuori dal range [soc_min, soc_max]")
        if not (self.soc_min <= self.soc_target <= self.soc_max):
            raise ValueError(f"[{self.boat_id}] soc_target fuori dal range [soc_min, soc_max]")
        # Controllo tipologia imbarcazione
        if not isinstance(self.boat_type, BoatType):
            raise ValueError(f"[{self.boat_id}] boat_type deve essere un valore di BoatType")

        # Controllo orari in decimali nel range [0.0, 24.0]
        if not (0.0 <= self.arrival_hour < self.departure_hour <= 24.0):
            raise ValueError(
                f"[{self.boat_id}] Orari non validi: serve 0.0 <= arrival_hour < departure_hour <= 24.0"
            )

        # Controllo coerenza tra boat_type e trip
        if self.boat_type == BoatType.TRANSIT and self.trip is not None:
            raise ValueError(f"[{self.boat_id}] Una barca TRANSIT non può avere un trip (deve essere None)")
        if self.boat_type == BoatType.RESIDENT and self.trip is None:
            raise ValueError(f"[{self.boat_id}] Una barca RESIDENT deve avere il blocco trip")

        # Controlli interni al blocco trip (solo se presente)
        if self.trip is not None:
            if not isinstance(self.trip, Trip):
                raise ValueError(f"[{self.boat_id}] trip deve essere un oggetto Trip o None")
            if not (self.arrival_hour < self.trip.out_hour < self.trip.return_hour < self.departure_hour):
                raise ValueError(
                    f"[{self.boat_id}] Orari del trip non validi: devono stare in "
                    f"[{self.arrival_hour}, {self.departure_hour}] con out_hour < return_hour"
                )
            if not (self.soc_min <= self.trip.soc_final_target <= self.soc_max):
                raise ValueError(
                    f"[{self.boat_id}] trip.soc_final_target fuori dal range [soc_min, soc_max]"
                )
            max_trip_energy = (self.soc_max - self.soc_min) * self.battery_capacity_kwh
            if not (0.0 < self.trip.trip_energy_kwh <= max_trip_energy):
                raise ValueError(
                    f"[{self.boat_id}] trip_energy_kwh deve essere > 0 e <= {max_trip_energy:.2f} kWh"
                )

        # Controllo ammissibilità fisica del tempo di ricarica (a potenza massima) in 
        # modo da non inviare al porto richieste impossibili da soddisfare 
        
        max_chg_rate_soc = (self.p_charge_max_kw * self.charge_efficiency) / self.battery_capacity_kwh

        if self.boat_type == BoatType.TRANSIT:
            t_stay = self.departure_hour - self.arrival_hour
            max_soc_end = min(self.soc_max, self.soc_initial + max_chg_rate_soc * t_stay)
            if max_soc_end + 1e-6 < self.soc_target:
                raise ValueError(
                    f"{self.boat_id}: tempo insufficiente per raggiungere soc_target="
                    f"{self.soc_target:.0%} (massimo fisico raggiungibile: {max_soc_end:.2%})."
                )
        else:
            t_before = self.trip.out_hour - self.arrival_hour
            max_soc_out = min(self.soc_max, self.soc_initial + max_chg_rate_soc * t_before)
            if max_soc_out + 1e-6 < self.soc_target:
                raise ValueError(
                    f"{self.boat_id}: tempo insufficiente prima dell'uscita alle {self.trip.out_hour:.2f} "
                    f"(target {self.soc_target:.0%}, massimo fisico raggiungibile: {max_soc_out:.2%})."
                )

            trip_delta_soc = self.trip.trip_energy_kwh / self.battery_capacity_kwh
            max_soc_return = max_soc_out - trip_delta_soc
            if max_soc_return + 1e-6 < self.soc_min:
                raise ValueError(
                    f"{self.boat_id}: energia del viaggio non sostenibile senza scendere sotto soc_min="
                    f"{self.soc_min:.0%} (massimo al rientro: {max_soc_return:.2%})."
                )

            t_after = self.departure_hour - self.trip.return_hour
            max_soc_end = min(self.soc_max, max_soc_return + max_chg_rate_soc * t_after)
            if max_soc_end + 1e-6 < self.trip.soc_final_target:
                raise ValueError(
                    f"{self.boat_id}: tempo insufficiente dopo il rientro alle {self.trip.return_hour:.2f} "
                    f"(target finale {self.trip.soc_final_target:.0%}, massimo raggiungibile: {max_soc_end:.2%})."
                )

    def stop_port_operation(self):
        # Ferma carica o scarica lasciando la barca ferma in porto
        if self.state != BoatState.IN_NAVIGAZIONE:
            self.state = BoatState.IN_PORTO_FERMA
            self.active_power_kw = 0.0

    def start_charging(self, power_kw: float) -> bool:
        # Avvia la ricarica in porto rispettando i limiti della barca
        if self.state == BoatState.IN_NAVIGAZIONE:
            print(f"[{self.boat_id}] Errore: non puoi caricare mentre navighi.")
            return False
        if self.soc_current >= self.soc_max:
            print(f"[{self.boat_id}] Batteria già al massimo ({self.soc_max:.0%}).")
            self.stop_port_operation()
            return False

        # Taglia la potenza tra 0 e il massimo consentito dalla barca in modo da  
        # non poter inserire valori negativi o valori troppo elevati
        self.active_power_kw = max(0.0, min(power_kw, self.p_charge_max_kw))
        if self.active_power_kw == 0.0:
            self.stop_port_operation()
            return False

        self.state = BoatState.IN_CARICA
        return True

    def start_b2g(self, power_kw: float) -> bool:
        # Avvia la scarica B2G verso il porto rispettando i limiti della barca.
        if self.state == BoatState.IN_NAVIGAZIONE:
            print(f"[{self.boat_id}] Errore: non puoi fare B2G mentre navighi.")
            return False
        if not self.b2g_enabled:
            print(f"[{self.boat_id}] Comando B2G rifiutato: barca non abilitata.")
            return False
        if self.soc_current <= self.soc_min:
            print(f"[{self.boat_id}] Comando B2G rifiutato: batteria già al minimo ({self.soc_min:.0%}).")
            self.stop_port_operation()
            return False

        # Taglia la potenza tra 0 e il massimo di scarica consentito
        self.active_power_kw = max(0.0, min(power_kw, self.p_discharge_max_kw))
        if self.active_power_kw == 0.0:
            self.stop_port_operation()
            return False

        self.state = BoatState.IN_B2G
        return True

    def step(self, dt_hours: float = 0.25):
        # Aggiorna il SoC della batteria per un intervallo di tempo dt_hours.
        if self.state == BoatState.IN_PORTO_FERMA:
            return

        if self.state == BoatState.IN_CARICA:
            delta_soc = (self.charge_efficiency * self.active_power_kw * dt_hours) / self.battery_capacity_kwh
            self.soc_current = min(self.soc_max, self.soc_current + delta_soc)
            if self.soc_current >= self.soc_max:
                self.stop_port_operation()

        elif self.state == BoatState.IN_B2G:
            delta_soc = (self.active_power_kw * dt_hours) / (self.discharge_efficiency * self.battery_capacity_kwh)
            self.soc_current = max(self.soc_min, self.soc_current - delta_soc)
            if self.soc_current <= self.soc_min:
                self.stop_port_operation()

        elif self.state == BoatState.IN_NAVIGAZIONE:
            delta_soc = (self.active_power_kw * dt_hours) / (self.battery_capacity_kwh)
            self.soc_current = max(0.0, self.soc_current - delta_soc)
            if self.soc_current <= self.soc_min:
                print(f"[{self.boat_id}] ATTENZIONE: batteria sotto il minimo in mare ({self.soc_current:.1%})!")

    def depart(self, nav_power_kw: float) -> bool:
        # Fa partire la barca dal porto impostando la potenza di navigazione.
        if self.state == BoatState.IN_NAVIGAZIONE:
            print(f"[{self.boat_id}] La barca è già in navigazione.")
            return False
        if self.soc_current <= self.soc_min:
            print(f"[{self.boat_id}] Partenza bloccata: batteria troppo bassa ({self.soc_current:.1%}).")
            return False
        if nav_power_kw <= 0:
            print(f"[{self.boat_id}] Errore: la potenza di navigazione deve essere > 0.")
            return False

        self.state = BoatState.IN_NAVIGAZIONE
        self.active_power_kw = nav_power_kw
        return True

    def arrive_at_port(self):
        # Fa rientrare la barca in porto spegnendo il motore.
        if self.state != BoatState.IN_NAVIGAZIONE:
            print(f"[{self.boat_id}] La barca è già in porto.")
            return

        self.state = BoatState.IN_PORTO_FERMA
        self.active_power_kw = 0.0

    def update_trip_window(self, new_out_hour: float, new_return_hour: float) -> None:
        # Aggiorna la finestra di uscita/rientro mantenendo validi i vincoli della barca.
        if self.trip is None:
            raise ValueError(f"[{self.boat_id}] Solo le barche RESIDENT hanno un trip modificabile.")

        new_out = float(new_out_hour)
        new_ret = float(new_return_hour)

        old_out, old_ret = self.trip.out_hour, self.trip.return_hour
        self.trip.out_hour = new_out
        self.trip.return_hour = new_ret
        try:
            self._validate()
        except ValueError:
            self.trip.out_hour, self.trip.return_hour = old_out, old_ret
            raise

    def print_status(self, label: str = ""):
        # Stampa in una riga leggibile stato, batteria e potenza attuale.
        prefisso = f"{label:<22} | " if label else f"[{self.boat_id}] "
        print(
            f"{prefisso}"
            f"Stato: {self.state.value:<14} | "
            f"SoC: {self.soc_current:5.1%} | "
            f"Potenza: {self.active_power_kw:4.1f} kW"
        )

    def to_dict(self) -> dict:
        # Converte i parametri della barca nel dizionario richiesto dal porto.
        return {
            "boat_id": self.boat_id,
            "boat_type": self.boat_type.value,
            "battery_capacity_kwh": self.battery_capacity_kwh,
            "p_charge_max_kw": self.p_charge_max_kw,
            "p_discharge_max_kw": self.p_discharge_max_kw,
            "charge_efficiency": self.charge_efficiency,
            "discharge_efficiency": self.discharge_efficiency,
            "b2g_enabled": self.b2g_enabled,
            "arrival_hour": self.arrival_hour,
            "departure_hour": self.departure_hour,
            "soc_initial": self.soc_initial,
            "soc_target": self.soc_target,
            "soc_min": self.soc_min,
            "soc_max": self.soc_max,
            "trip": self.trip.to_dict() if self.trip is not None else None,
        }

def export_port_requests(
    boats: List[Boat],
    filepath: str,
    date: str,
    dt_hours: float = 0.25,
    schema_version: str = "1.0",
) -> None:
    """Esporta una lista di barche nel formato JSON richiesto dal porto."""
    if dt_hours <= 0:
        raise ValueError("dt_hours deve essere > 0")

    n_steps = int(round(24.0 / dt_hours))

    payload = {
        "date": date,
        "dt_hours": dt_hours,
        "n_steps": n_steps,
        "boats": [boat.to_dict() for boat in boats],
        "schema_version": schema_version,
    }

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)