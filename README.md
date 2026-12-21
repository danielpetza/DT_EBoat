# E-boat — Digital Twin Imbarcazione

Modulo Python autonomo per la gestione lato armatore di un'imbarcazione elettrica integrata in una microgrid portuale. Permette di definire e validare richieste di ricarica/B2G, negoziare le finestre di uscita proposte dal porto (*Trip Advisor*) e verificare fisicamente gli schedule ricevuti tramite dashboard Streamlit o riga di comando.

> **Nota:** questo file descrive installazione, configurazione e utilizzo operativo. Per le scelte architetturali, i vincoli modellistici, l'integrazione con `Smart_Port` e i limiti del prototipo fare riferimento alla Relazione Tecnica di Progetto (`<nome_documento_tecnico>`).

---

## Struttura del repository

```text
E-boat/
├── app.py                   # Dashboard Streamlit single-boat (3 pagine)
├── boat.py                  # Modello fisico (Boat, Trip, FSM, validazione, export JSON)
├── simulate_schedule.py     # Caricamento richieste e simulazione fisica giornaliera
├── negotiate_trip.py        # CLI per la negoziazione Trip Advisor (interattiva / --auto)
├── github_sync.py           # Client opzionale per l'Exchange repository su GitHub
├── requirements.txt         # Dipendenze Python del progetto
├── .gitignore               # Esclude .streamlit/secrets.toml, cache e ambienti virtuali
└── .streamlit/
    └── secrets.toml         # Credenziali GitHub locali (NON versionare)
```

---

## Requisiti e installazione

- **Python** 3.10 o superiore.

Crea e attiva un ambiente virtuale:

```bash
# Windows (PowerShell)
python -m venv .venv
.venv\Scripts\Activate.ps1

# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
```

Installa tutte le dipendenze dal file `requirements.txt`:

```bash
pip install -r requirements.txt
```

---

## Configurazione dello scambio file (GitHub opzionale)

Il software funziona in due modalità equivalenti:

- **Scambio file in locale:** caricamento e download manuale dei file JSON.
- **Scambio tramite dashboard:** lettura e scrittura diretta sull'Exchange repository.

Per abilitare l'integrazione GitHub, crea il file `.streamlit/secrets.toml` con questo contenuto:

```toml
[github]
repo = "<owner>/<nome-exchange-repo>"
token = "<GITHUB_PERSONAL_ACCESS_TOKEN>"
branch = "main" # opzionale, default: "main"
```

L'Exchange repository utilizza tre cartelle:

- `requests/` — richieste barca (`port_requests*.json`, comprese quelle negoziate)
- `schedules_advisor/` — schedule Day-Ahead del porto con proposte `trip_recommendations`
- `schedules_mpc/` — schedule definitivi da validare

> **Sicurezza:** verifica sempre che `.streamlit/secrets.toml` sia presente nel `.gitignore` prima di eseguire commit o push. Se il file manca, la dashboard mostra un avviso in barra laterale ma rimane pienamente utilizzabile in modalità locale.

---

## Utilizzo della dashboard (`app.py`)

Avvia l'interfaccia web dalla root del progetto:

```bash
streamlit run app.py
```

La dashboard segue una logica **single-boat** (una sola imbarcazione attiva alla volta) articolata in tre pagine selezionabili dal menu laterale:

### 1. Profilo Imbarcazione
- Configura i parametri fisici della barca (`resident` o `transit`, batteria, potenze, finestre orarie, efficienze, limiti SoC e blocco `Trip` obbligatorio per `resident`) oppure importa un `port_requests.json` esistente dall'expander in alto.
- Clicca **Valida profilo e prepara richiesta**: se i vincoli fisici non sono rispettati viene mostrato il motivo del rifiuto.
- Esporta il JSON con **Scarica JSON richiesta**, **Salva nella cartella progetto** oppure **Invia richiesta su GitHub** (in `requests/`).
  - *Nota:* se `Servizio B2G abilitato` è disattivato, la potenza di scarica B2G viene impostata a `0.0 kW` automaticamente.

### 2. Negoziazione Trip Advisor
- Usa il profilo salvato in memoria dalla Pagina 1 oppure carica un `port_requests*.json` locale.
- Carica lo schedule con raccomandazioni dalla cartella `schedules_advisor/` su GitHub oppure in locale.
- Visualizza la tabella delle proposte ordinate per `rank`, scegli manualmente la fascia desiderata (o mantieni quella attuale) e clicca **Conferma scelta e genera richiesta negoziata**.
- Se la proposta supera la ri-validazione fisica di bordo, scarica il file negoziato o invialo in `requests/` su GitHub per il ricalcolo da parte del porto.
  - *Nota:* la negoziazione riguarda solo imbarcazioni `resident` (`trip != None`); le `transit` vengono escluse.

### 3. Monitoraggio & Grafici
- Seleziona in modo indipendente nei 3 riquadri:
  1. **Richiesta barca** (`Memoria P1`, `GitHub` o `Locale`)
  2. **Schedule da validare** (`GitHub` o `Locale`)
  3. **Baseline pre-negoziazione** (opzionale, per il confronto *prima/dopo*)
- Per le barche `resident`, scegli il profilo di consumo in navigazione:
  - *Realistico a 3 fasi* (andata / sosta in rada / rientro)
  - *Uniforme* (potenza costante)
- La pagina esegue la verifica con tolleranza `1e-3` restituendo esito **`OK`** o **`SCARTO`** (con dettaglio delle eventuali anomalie), il riepilogo energetico/economico e i grafici Plotly di SoC, flussi di potenza e confronto opzionale con la baseline.

---

## Utilizzo da terminale: negoziazione (`negotiate_trip.py`)

`negotiate_trip.py` consente di eseguire la negoziazione *Trip Advisor* da riga di comando senza aprire la dashboard ed è l'unico punto del progetto che espone la **politica automatica (`--auto`)**.

```bash
# Sintassi generale
python negotiate_trip.py [requests] [schedule] [-o OUTPUT] [--auto] [--max-shift ORE] [--min-saving EUR]

# Modalità interattiva (scelta manuale del rank da terminale)
python negotiate_trip.py port_requests.json port_schedule.json -o port_requests_negotiated.json

# Modalità automatica con policy locale personalizzata
python negotiate_trip.py port_requests.json port_schedule.json --auto --max-shift 1.5 --min-saving 0.10
```

| Argomento | Default | Descrizione |
| :--- | :--- | :--- |
| `requests` | `port_requests.json` | File JSON delle richieste iniziali |
| `schedule` | `port_schedule.json` | File JSON dello schedule con `trip_recommendations` |
| `-o`, `--output` | `port_requests_negotiated.json` | Percorso del file JSON generato in caso di modifiche |
| `--auto` | disattivo | Abilita la scelta automatica secondo le soglie locali |
| `--max-shift` | `2.0` | Spostamento orario massimo tollerato in ore (solo `--auto`) |
| `--min-saving` | `0.05` | Risparmio minimo richiesto lato porto in EUR (solo `--auto`) |

Se nessuna barca cambia finestra oraria (o mancano `trip_recommendations`), lo script termina senza creare il file di output. Le soglie `--max-shift` e `--min-saving` restano locali e non vengono esportate nel JSON.
