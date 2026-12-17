import copy
from datetime import date
import json
import os
import tempfile

import pandas as pd
import streamlit as st
import plotly.graph_objects as go

from boat import Boat, BoatType, Trip, export_port_requests
from github_sync import list_json_files, load_json, save_json
from simulate_schedule import load_boats_from_requests, run_boat_day_from_schedule


st.set_page_config(page_title="Digital Twin Imbarcazione", layout="wide")

GH_REQUESTS_DIR = "requests"
GH_ADVISOR_DIR = "schedules_advisor"
GH_MPC_DIR = "schedules_mpc"


# --- CONFIGURAZIONE E CACHE GITHUB ---
def _get_github_config() -> dict | None:
    try:
        cfg = st.secrets["github"]
        return {"repo": cfg["repo"], "token": cfg["token"], "branch": cfg.get("branch", "main")}
    except Exception:
        return None


@st.cache_data(ttl=60, show_spinner=False)
def _gh_list(repo: str, folder: str, _token: str, branch: str) -> list[str]:
    return list_json_files(repo, folder, _token, branch)


@st.cache_data(ttl=60, show_spinner=False)
def _gh_load(repo: str, path: str, _token: str, branch: str) -> dict:
    return load_json(repo, path, _token, branch)


def _clean_json_name(filename: str) -> str:
    name = os.path.basename(filename.strip()) or "port_requests.json"
    return name if name.endswith(".json") else f"{name}.json"

def _hour_to_hhmm(hour: float) -> str:
    mins = int(round(hour * 60))
    return f"{mins // 60:02d}:{mins % 60:02d}"

def _safe_tag(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in text.strip()) or "boat"

def _fmt_gh_path(path: str) -> str:
    if path.startswith(f"{GH_REQUESTS_DIR}/"):
        return os.path.basename(path)
    if path.startswith(f"{GH_ADVISOR_DIR}/"):
        return f"[ADV] {os.path.basename(path)}"
    if path.startswith(f"{GH_MPC_DIR}/"):
        return f"[MPC] {os.path.basename(path)}"
    return path

def _warn_if_exists_on_github(gh: dict | None, folder: str, clean_name: str) -> None:
    if gh is None or not clean_name:
        return
    repo_path = f"{folder}/{clean_name}"
    try:
        existing = _gh_list(gh["repo"], folder, gh["token"], gh["branch"])
    except Exception:
        return
    if repo_path in existing:
        st.warning(f"`{repo_path}` esiste già su GitHub: l'invio lo sovrascriverà.")


# --- FUNZIONI DI SUPPORTO ---
def load_boats_from_dict(data: dict) -> tuple[list[Boat], str]:
    req_date = data.get("date", str(date.today()))
    with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".json", encoding="utf-8") as tmp:
        json.dump(data, tmp, ensure_ascii=False)
        tmp_path = tmp.name
    try:
        return load_boats_from_requests(tmp_path), req_date
    finally:
        os.remove(tmp_path)


def load_boats_from_upload(uploaded_file) -> tuple[list[Boat], str]:
    """Carica il JSON tramite load_boats_from_requests e restituisce (barche, data)."""
    raw = uploaded_file.getvalue()
    meta = json.loads(raw.decode("utf-8"))
    req_date = meta.get("date", str(date.today()))

    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        return load_boats_from_requests(tmp_path), req_date
    finally:
        os.remove(tmp_path)


def boats_to_json_str(boats: list[Boat], req_date: str) -> str:
    """Esporta la richiesta in JSON usando export_port_requests di boat.py."""
    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp:
        tmp_path = tmp.name
    try:
        export_port_requests(boats, filepath=tmp_path, date=req_date)
        with open(tmp_path, "r", encoding="utf-8") as f:
            return f.read()
    finally:
        os.remove(tmp_path)


def trip_window_label(bdata: dict) -> str:
    windows = bdata.get("presence_windows_hours", [])
    if len(windows) >= 2:
        return f"{windows[0][1]:.2f}-{windows[1][0]:.2f}"
    return "-"


def init_form_defaults() -> None:
    """Inizializza una sola volta i valori di default del profilo imbarcazione."""
    defaults = {
        "inp_boat_id": "resident_01",
        "inp_tipo": "resident",
        "inp_b2g": True,
        "inp_cap": 40.0,
        "inp_p_chg": 11.0,
        "inp_p_dis": 11.0,
        "inp_arr": 0.0,
        "inp_dep": 24.0,
        "inp_soc_init": 0.40,
        "inp_soc_tgt": 0.90,
        "inp_chg_eff": 0.95,
        "inp_dis_eff": 0.95,
        "inp_soc_min": 0.10,
        "inp_soc_max": 1.00,
        "inp_out": 10.0,
        "inp_ret": 16.0,
        "inp_trip_e": 16.0,
        "inp_soc_fin": 0.80,
        "inp_date": date(2026, 5, 1),
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def sync_form_from_boat(boat: Boat, req_date_str: str) -> None:
    """Popola il form della Pagina 1 a partire da un oggetto Boat importato."""
    st.session_state["inp_boat_id"] = boat.boat_id
    st.session_state["inp_tipo"] = boat.boat_type.value
    st.session_state["inp_b2g"] = bool(boat.b2g_enabled)
    st.session_state["inp_cap"] = float(boat.battery_capacity_kwh)
    st.session_state["inp_p_chg"] = float(boat.p_charge_max_kw)
    st.session_state["inp_p_dis"] = float(boat.p_discharge_max_kw)
    st.session_state["inp_arr"] = float(boat.arrival_hour)
    st.session_state["inp_dep"] = float(boat.departure_hour)
    st.session_state["inp_soc_init"] = float(boat.soc_initial)
    st.session_state["inp_soc_tgt"] = float(boat.soc_target)
    st.session_state["inp_chg_eff"] = float(boat.charge_efficiency)
    st.session_state["inp_dis_eff"] = float(boat.discharge_efficiency)
    st.session_state["inp_soc_min"] = float(boat.soc_min)
    st.session_state["inp_soc_max"] = float(boat.soc_max)
    if boat.trip is not None:
        st.session_state["inp_out"] = float(boat.trip.out_hour)
        st.session_state["inp_ret"] = float(boat.trip.return_hour)
        st.session_state["inp_trip_e"] = float(boat.trip.trip_energy_kwh)
        st.session_state["inp_soc_fin"] = float(boat.trip.soc_final_target)
    try:
        st.session_state["inp_date"] = date.fromisoformat(req_date_str)
    except ValueError:
        pass


def resolve_single_boat(up_req, key_prefix: str) -> tuple[Boat | None, list[Boat], str]:
    """
    Restituisce la singola barca attiva:
    - se l'utente carica un JSON di richiesta, usa quello (con selettore se contiene più barche);
    - altrimenti usa il profilo configurato nella Pagina 1 (se presente).
    """
    if up_req is not None:
        boats, req_date = load_boats_from_upload(up_req)
        if not boats:
            st.error("Il file di richiesta non contiene alcuna imbarcazione.")
            return None, [], req_date
        if len(boats) == 1:
            return boats[0], boats, req_date
        chosen_id = st.selectbox(
            "Il file contiene più barche: seleziona la tua imbarcazione",
            [b.boat_id for b in boats],
            key=f"{key_prefix}_pick_boat",
        )
        boat = next(b for b in boats if b.boat_id == chosen_id)
        return boat, boats, req_date

    active = st.session_state.get("my_boat")
    if active is not None:
        req_date = st.session_state.get("my_boat_date", str(date.today()))
        st.caption(f"Profilo in uso dalla Pagina 1: **{active.boat_id}** (carica un file sopra per sovrascriverlo).")
        return active, [active], req_date

    return None, [], str(date.today())


init_form_defaults()

if "my_boat" not in st.session_state:
    st.session_state.my_boat = None
if "my_boat_date" not in st.session_state:
    st.session_state.my_boat_date = str(date(2026, 5, 1))


# --- MENU LATERALE ---
st.sidebar.title("Digital Twin di Bordo")
pagina = st.sidebar.radio(
    "Navigazione",
    [
        "1. Profilo Imbarcazione",
        "2. Negoziazione Trip Advisor",
        "3. Monitoraggio & Grafici",
    ],
)

st.sidebar.divider()
if _get_github_config() is None:
    st.sidebar.warning("GitHub non configurato: manca `.streamlit/secrets.toml` con `[github]`.")

if st.session_state.my_boat is not None:
    b_act = st.session_state.my_boat
    st.sidebar.success(f"Barca attiva: **{b_act.boat_id}** ({b_act.boat_type.value})")
    if b_act.trip is not None:
        st.sidebar.caption(
            f"Uscita: {b_act.trip.out_hour:.2f}–{b_act.trip.return_hour:.2f} "
            f"({b_act.trip.trip_energy_kwh:.1f} kWh)"
        )
else:
    st.sidebar.info("Nessun profilo configurato in memoria.")


# ==============================================================================
# PAGINA 1: PROFILO IMBARCAZIONE (SINGLE-BOAT)
# ==============================================================================
if pagina == "1. Profilo Imbarcazione":
    st.header("Digital Twin Imbarcazione")

    # Importazione opzionale da un port_requests.json esistente
    with st.expander("Importa parametri da un file port_requests.json esistente", expanded=False):
        up_import = st.file_uploader("Seleziona file JSON", type="json", key="p1_import")
        if up_import is not None:
            try:
                imp_boats, imp_date = load_boats_from_upload(up_import)
                if imp_boats:
                    imp_id = (
                        imp_boats[0].boat_id
                        if len(imp_boats) == 1
                        else st.selectbox("Seleziona barca da importare", [b.boat_id for b in imp_boats])
                    )
                    if st.button("Carica parametri nel modulo"):
                        target_b = next(b for b in imp_boats if b.boat_id == imp_id)
                        sync_form_from_boat(target_b, imp_date)
                        st.session_state.my_boat = target_b
                        st.session_state.my_boat_date = imp_date
                        st.rerun()
            except Exception as e:
                st.error(f"Errore lettura file: {e}")

    st.subheader("Parametri della tua imbarcazione")
    c1, c2, c3 = st.columns(3)
    boat_id = c1.text_input("ID Imbarcazione", key="inp_boat_id")
    tipo_str = c2.selectbox("Tipologia", ["resident", "transit"], key="inp_tipo")
    b2g_enabled = c3.checkbox("Servizio B2G abilitato", key="inp_b2g")

    c1, c2, c3 = st.columns(3)
    cap = c1.number_input("Capacità batteria (kWh)", min_value=5.0, step=5.0, key="inp_cap")
    p_chg = c2.number_input("Potenza max carica (kW)", min_value=1.0, step=1.0, key="inp_p_chg")
    p_dis = c3.number_input(
        "Potenza max scarica B2G (kW)",
        min_value=0.0,
        step=1.0,
        disabled=not b2g_enabled,
        key="inp_p_dis",
    )

    c1, c2, c3, c4 = st.columns(4)
    arr_h = c1.number_input("Arrivo in porto (ora)", 0.0, 23.75, step=0.25, key="inp_arr")
    dep_h = c2.number_input("Partenza dal porto (ora)", 0.25, 24.0, step=0.25, key="inp_dep")
    soc_init = c3.number_input("SoC iniziale (0-1)", 0.0, 1.0, step=0.05, key="inp_soc_init")
    soc_tgt = c4.number_input(
        "SoC target uscita (0-1)" if tipo_str == "resident" else "SoC target partenza (0-1)",
        0.0,
        1.0,
        step=0.05,
        key="inp_soc_tgt",
    )

    with st.expander("Parametri avanzati batteria (efficienze e limiti SoC)", expanded=False):
        a1, a2, a3, a4 = st.columns(4)
        chg_eff = a1.number_input("Efficienza carica (0-1]", 0.01, 1.0, step=0.01, key="inp_chg_eff")
        dis_eff = a2.number_input("Efficienza scarica (0-1]", 0.01, 1.0, step=0.01, key="inp_dis_eff")
        soc_min = a3.number_input("SoC minimo (0-1)", 0.0, 1.0, step=0.05, key="inp_soc_min")
        soc_max = a4.number_input("SoC massimo (0-1)", 0.0, 1.0, step=0.05, key="inp_soc_max")

    if tipo_str == "resident":
        st.caption("Pianificazione uscita in mare (obbligatoria per RESIDENT)")
        t1, t2, t3, t4 = st.columns(4)
        out_h = t1.number_input("Ora uscita", 0.25, 23.5, step=0.25, key="inp_out")
        ret_h = t2.number_input("Ora rientro", 0.5, 23.75, step=0.25, key="inp_ret")
        trip_e = t3.number_input("Energia stimata viaggio (kWh)", 0.5, 500.0, step=1.0, key="inp_trip_e")
        soc_fin = t4.number_input("SoC target fine giornata (0-1)", 0.0, 1.0, step=0.05, key="inp_soc_fin")

    c_date, c_file = st.columns(2)
    req_date = c_date.date_input("Data scenario", key="inp_date")
    bid_tag = _safe_tag(boat_id)
    out_filename = c_file.text_input(
        "Nome file richiesta per il porto",
        value=f"port_requests_{bid_tag}.json",
        key=f"p1_fname_{bid_tag}",
    )
    if st.button("Valida profilo e prepara richiesta", type="primary"):
        try:
            trip_obj = None
            if tipo_str == "resident":
                trip_obj = Trip(
                    out_hour=out_h,
                    return_hour=ret_h,
                    trip_energy_kwh=trip_e,
                    soc_final_target=soc_fin,
                )

            boat = Boat(
                boat_id=boat_id.strip(),
                boat_type=BoatType(tipo_str),
                battery_capacity_kwh=cap,
                p_charge_max_kw=p_chg,
                p_discharge_max_kw=p_dis if b2g_enabled else 0.0,
                charge_efficiency=chg_eff,
                discharge_efficiency=dis_eff,
                b2g_enabled=b2g_enabled,
                arrival_hour=arr_h,
                departure_hour=dep_h,
                soc_initial=soc_init,
                soc_target=soc_tgt,
                soc_min=soc_min,
                soc_max=soc_max,
                trip=trip_obj,
            )
            st.session_state.my_boat = boat
            st.session_state.my_boat_date = str(req_date)
            st.success(f"Profilo '{boat.boat_id}' validato con successo (tutti i vincoli fisici rispettati).")
        except ValueError as e:
            st.error(f"Richiesta non ammissibile: {e}")

    if st.session_state.my_boat is not None:
        b = st.session_state.my_boat
        st.divider()
        st.subheader("Riepilogo profilo pronto per l'invio al porto")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Imbarcazione", f"{b.boat_id} ({b.boat_type.value})")
        m2.metric("Batteria / Limiti SoC", f"{b.battery_capacity_kwh:.0f} kWh ({b.soc_min:.0%}–{b.soc_max:.0%})")
        m3.metric("Potenze Chg / B2G", f"{b.p_charge_max_kw:.1f} / {b.p_discharge_max_kw:.1f} kW")
        if b.trip is not None:
            m4.metric("Viaggio previsto", f"{b.trip.out_hour:.2f}–{b.trip.return_hour:.2f} ({b.trip.trip_energy_kwh:.1f} kWh)")
        else:
            m4.metric("Sosta in porto", f"{b.arrival_hour:.2f}–{b.departure_hour:.2f}")

        json_str = boats_to_json_str([b], st.session_state.my_boat_date)
        clean_out_name = _clean_json_name(out_filename)
        gh = _get_github_config()
        _warn_if_exists_on_github(gh, GH_REQUESTS_DIR, clean_out_name)
        c_dl, c_save, c_gh = st.columns(3)
        c_dl.download_button(
            "Scarica JSON richiesta",
            data=json_str,
            file_name=clean_out_name,
            mime="application/json",
            type="primary",
            use_container_width=True,
        )
        if c_save.button("Salva nella cartella progetto", use_container_width=True):
            with open(clean_out_name, "w", encoding="utf-8") as f:
                f.write(json_str)
            st.success(f"File salvato in '{clean_out_name}'.")
        if c_gh.button("Invia richiesta su GitHub", disabled=gh is None, use_container_width=True):
            try:
                repo_path = f"{GH_REQUESTS_DIR}/{clean_out_name}"
                sha = save_json(
                    gh["repo"],
                    repo_path,
                    json.loads(json_str),
                    gh["token"],
                    f"Update boat request ({b.boat_id})",
                    gh["branch"],
                )
                st.cache_data.clear()
                st.success(f"Richiesta salvata in `{repo_path}` (commit `{sha}`).")
            except Exception as e:
                st.error(f"Errore invio GitHub: {e}")


# ==============================================================================
# PAGINA 2: NEGOZIAZIONE TRIP ADVISOR (SOLO LA PROPRIA BARCA)
# ==============================================================================
elif pagina == "2. Negoziazione Trip Advisor":
    st.header("Negoziazione Finestra di Uscita (Trip Advisor)")

    c1, c2 = st.columns(2)
    up_req = c1.file_uploader(
        "1. Richiesta inviata (opzionale se usi il profilo di Pagina 1)",
        type="json",
        key="neg_req",
    )
    up_sch = c2.file_uploader(
        "2. Schedule con Trip Advisor locale (opzionale se usi GitHub sotto)",
        type="json",
        key="neg_sch",
    )

    try:
        boat, all_boats, req_date = resolve_single_boat(up_req, "neg")
    except Exception as e:
        st.error(f"Errore lettura file di richiesta: {e}")
        st.stop()

    if boat is None:
        st.info("Configura la tua barca nella Pagina 1 oppure carica il file `port_requests.json`.")
        st.stop()

    gh = _get_github_config()
    adv_files = []
    if gh is not None:
        r1, r2 = st.columns([4, 1])
        r1.caption(f"Schedule disponibili in `{GH_ADVISOR_DIR}/` su GitHub")
        if r2.button("Aggiorna lista", key="ref_p2_adv", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
        try:
            adv_files = _gh_list(gh["repo"], GH_ADVISOR_DIR, gh["token"], gh["branch"])
        except Exception as e:
            st.error(f"Errore elenco GitHub: {e}")

    sel_adv = st.selectbox(
        "Seleziona schedule Advisor da GitHub",
        ["— seleziona —"] + adv_files,
        format_func=_fmt_gh_path,
        disabled=gh is None,
        key="sel_p2_adv",
    )

    if up_sch is not None:
        try:
            schedule = json.loads(up_sch.getvalue().decode("utf-8"))
            st.caption(f"Schedule attivo (locale): `{up_sch.name}`")
        except Exception as e:
            st.error(f"Errore lettura schedule: {e}")
            st.stop()
    elif sel_adv != "— seleziona —" and gh is not None:
        try:
            schedule = _gh_load(gh["repo"], sel_adv, gh["token"], gh["branch"])
            st.success(f"Schedule attivo da GitHub: `{sel_adv}`")
        except Exception as e:
            st.error(f"Errore lettura `{sel_adv}`: {e}")
            st.stop()
    else:
        st.info("Seleziona uno schedule Advisor da GitHub oppure caricalo in locale.")
        st.stop()

    sch_boats = schedule.get("boats", {})
    if boat.boat_id not in sch_boats:
        st.error(
            f"Imbarcazione '{boat.boat_id}' non trovata nello schedule caricato! "
            f"ID presenti nello schedule: {sorted(sch_boats.keys())}. "
            "Verifica di aver caricato i file dello stesso scenario."
        )
        st.stop()

    if boat.trip is None:
        st.warning(f"'{boat.boat_id}' è di tipo TRANSIT (senza viaggio): la negoziazione Trip Advisor riguarda solo le RESIDENT.")
        st.stop()

    bdata = sch_boats[boat.boat_id]
    recs = bdata.get("trip_recommendations")
    if not recs:
        st.info(f"Nessuna proposta Trip Advisor presente nello schedule per '{boat.boat_id}'.")
        st.stop()

    st.subheader(
        f"Proposte del porto per {boat.boat_id} "
        f"(fascia attuale: {boat.trip.out_hour:.2f}–{boat.trip.return_hour:.2f})"
    )

    df_recs = pd.DataFrame(
        [
            {
                "Rank": r.get("rank"),
                "Fascia proposta": r.get("window_label"),
                "Costo netto porto (EUR)": r.get("port_net_cost_eur"),
                "Risparmio vs attuale (EUR)": r.get("port_saving_vs_current_eur"),
                "Attuale": "SI" if r.get("is_current") else "",
            }
            for r in recs
        ]
    )
    st.dataframe(df_recs, use_container_width=True, hide_index=True)

    opzioni = ["Mantieni fascia attuale"] + [
        f"Rank {r['rank']}: {r['window_label']} (risparmio porto: {r.get('port_saving_vs_current_eur'):+.4f} EUR)"
        for r in recs
    ]
    idx = st.selectbox(
        "Seleziona la fascia desiderata",
        range(len(opzioni)),
        format_func=lambda i: opzioni[i],
    )

    neg_tag = _safe_tag(boat.boat_id)
    out_neg_name = st.text_input(
        "Nome file richiesta negoziata",
        value=f"port_requests_{neg_tag}_negotiated.json",
        key=f"p2_fname_{neg_tag}",
    )
    clean_neg_name = _clean_json_name(out_neg_name)

    if st.button("Conferma scelta e genera richiesta negoziata", type="primary"):
        if idx == 0:
            st.session_state.pop("neg_json_ready", None)
            st.info("Hai mantenuto la fascia attuale: lo schedule corrente è già definitivo.")
        else:
            chosen = recs[idx - 1]
            boats_copy = copy.deepcopy(all_boats)
            target_copy = next(b for b in boats_copy if b.boat_id == boat.boat_id)
            try:
                target_copy.update_trip_window(chosen["out_hour"], chosen["return_hour"])
                neg_json = boats_to_json_str(boats_copy, req_date)
                with open(clean_neg_name, "w", encoding="utf-8") as f:
                    f.write(neg_json)

                if st.session_state.my_boat and st.session_state.my_boat.boat_id == target_copy.boat_id:
                    st.session_state.my_boat = target_copy
                    sync_form_from_boat(target_copy, req_date)

                st.session_state["neg_json_ready"] = neg_json
                st.session_state["neg_window_label"] = chosen["window_label"]
                st.success(f"Finestra aggiornata a {chosen['window_label']} e salvata in '{clean_neg_name}'.")
            except ValueError as e:
                st.error(f"Proposta rifiutata dai vincoli fisici di bordo: {e}")

    if st.session_state.get("neg_json_ready"):
        _warn_if_exists_on_github(gh, GH_REQUESTS_DIR, clean_neg_name)
        c_dl_n, c_gh_n = st.columns(2)
        c_dl_n.download_button(
            "Scarica JSON richiesta negoziata",
            data=st.session_state["neg_json_ready"],
            file_name=clean_neg_name,
            mime="application/json",
            use_container_width=True,
        )
        if c_gh_n.button("Invia richiesta negoziata su GitHub", disabled=gh is None, use_container_width=True):
            try:
                repo_path = f"{GH_REQUESTS_DIR}/{clean_neg_name}"
                sha = save_json(
                    gh["repo"],
                    repo_path,
                    json.loads(st.session_state["neg_json_ready"]),
                    gh["token"],
                    f"Negotiated window {st.session_state['neg_window_label']} ({boat.boat_id})",
                    gh["branch"],
                )
                st.cache_data.clear()
                st.success(f"Richiesta negoziata salvata in `{repo_path}` (commit `{sha}`).")
            except Exception as e:
                st.error(f"Errore invio GitHub: {e}")


# ==============================================================================
# PAGINA 3: MONITORAGGIO & GRAFICI DI BORDO (DIGITAL TWIN)
# ==============================================================================
elif pagina == "3. Monitoraggio & Grafici":
    st.header("Monitoraggio di Bordo & Validazione Fisica")

    gh = _get_github_config()
    h1, h2 = st.columns([4, 1])
    h1.caption("Seleziona sorgente e file direttamente in ciascuno dei 3 riquadri (da GitHub o in locale).")
    if h2.button("Aggiorna lista GitHub", key="ref_p3_gh", disabled=gh is None, use_container_width=True):
        st.cache_data.clear()
        st.rerun()

    gh_req_files, gh_adv_files, gh_mpc_files = [], [], []
    if gh is not None:
        try:
            gh_req_files = _gh_list(gh["repo"], GH_REQUESTS_DIR, gh["token"], gh["branch"])
            gh_adv_files = _gh_list(gh["repo"], GH_ADVISOR_DIR, gh["token"], gh["branch"])
            gh_mpc_files = _gh_list(gh["repo"], GH_MPC_DIR, gh["token"], gh["branch"])
        except Exception as e:
            st.error(f"Errore lettura liste GitHub: {e}")

    gh_sch_for_val = gh_mpc_files + gh_adv_files
    gh_sch_for_base = gh_adv_files + gh_mpc_files

    c1, c2, c3 = st.columns(3)

    # --- SLOT 1: RICHIESTA BARCA ---
    with c1, st.container(border=True):
        st.markdown("**1. Richiesta barca**")
        src_req = st.radio(
            "Sorgente richiesta",
            ["Memoria P1", "GitHub", "Locale"],
            horizontal=True,
            key="v3_src_req",
            label_visibility="collapsed",
        )
        boat = None
        if src_req == "Memoria P1":
            boat = st.session_state.get("my_boat")
            if boat:
                st.success(f"Attiva: `{boat.boat_id}` (da Pagina 1)")
            else:
                st.warning("Nessuna barca in memoria.")
        elif src_req == "GitHub":
            sel_r = st.selectbox(
                f"File in `{GH_REQUESTS_DIR}/`",
                ["— seleziona —"] + gh_req_files,
                format_func=_fmt_gh_path,
                disabled=gh is None,
                key="v3_gh_req",
            )
            if sel_r != "— seleziona —" and gh is not None:
                try:
                    boats_r, _ = load_boats_from_dict(_gh_load(gh["repo"], sel_r, gh["token"], gh["branch"]))
                    if not boats_r:
                        st.error("Il file non contiene alcuna imbarcazione.")
                    elif len(boats_r) == 1:
                        boat = boats_r[0]
                    else:
                        picked = st.selectbox("Barca", [x.boat_id for x in boats_r], key="v3_pick_gh")
                        boat = next(b for b in boats_r if b.boat_id == picked)
                    if boat is not None:
                        st.success(f"Attivo: `{sel_r}` (`{boat.boat_id}`)")
                except Exception as e:
                    st.error(f"Errore lettura `{sel_r}`: {e}")
            else:
                st.info("Nessun file selezionato.")
        else:
            up_req = st.file_uploader("Carica port_requests*.json", type="json", key="val_req")
            if up_req is not None:
                try:
                    boat, _, _ = resolve_single_boat(up_req, "val")
                    if boat:
                        st.success(f"Attivo: `{up_req.name}` (`{boat.boat_id}`)")
                except Exception as e:
                    st.error(f"Errore lettura file: {e}")

    # --- SLOT 2: SCHEDULE DA VALIDARE ---
    with c2, st.container(border=True):
        st.markdown("**2. Schedule da validare**")
        src_sch = st.radio(
            "Sorgente schedule",
            ["GitHub", "Locale"],
            horizontal=True,
            key="v3_src_sch",
            label_visibility="collapsed",
        )
        schedule = None
        if src_sch == "GitHub":
            sel_s = st.selectbox(
                "Schedule su GitHub",
                ["— seleziona —"] + gh_sch_for_val,
                format_func=_fmt_gh_path,
                disabled=gh is None,
                key="v3_gh_sch",
            )
            if sel_s != "— seleziona —" and gh is not None:
                try:
                    schedule = _gh_load(gh["repo"], sel_s, gh["token"], gh["branch"])
                    st.success(f"Attivo: `{sel_s}`")
                except Exception as e:
                    st.error(f"Errore lettura `{sel_s}`: {e}")
            else:
                st.info("Nessuno schedule selezionato.")
        else:
            up_sch = st.file_uploader("Carica port_schedule*.json", type="json", key="val_sch")
            if up_sch is not None:
                try:
                    schedule = json.loads(up_sch.getvalue().decode("utf-8"))
                    st.success(f"Attivo: `{up_sch.name}`")
                except Exception as e:
                    st.error(f"Errore lettura schedule: {e}")

    # --- SLOT 3: BASELINE PRE-NEGOZIAZIONE (OPZIONALE) ---
    with c3, st.container(border=True):
        st.markdown("**3. Baseline pre-negoziazione (opzionale)**")
        src_base = st.radio(
            "Sorgente baseline",
            ["Nessuna", "GitHub", "Locale"],
            horizontal=True,
            key="v3_src_base",
            label_visibility="collapsed",
        )
        baseline = None
        if src_base == "Nessuna":
            st.info("Confronto disattivato.")
        elif src_base == "GitHub":
            sel_b = st.selectbox(
                "Baseline su GitHub",
                ["— seleziona —"] + gh_sch_for_base,
                format_func=_fmt_gh_path,
                disabled=gh is None,
                key="v3_gh_base",
            )
            if sel_b != "— seleziona —" and gh is not None:
                try:
                    baseline = _gh_load(gh["repo"], sel_b, gh["token"], gh["branch"])
                    st.success(f"Attivo: `{sel_b}`")
                except Exception as e:
                    st.error(f"Errore lettura `{sel_b}`: {e}")
            else:
                st.info("Nessuna baseline selezionata.")
        else:
            up_base = st.file_uploader("Carica baseline .json", type="json", key="val_base")
            if up_base is not None:
                try:
                    baseline = json.loads(up_base.getvalue().decode("utf-8"))
                    st.success(f"Attivo: `{up_base.name}`")
                except Exception as e:
                    st.error(f"Errore lettura baseline: {e}")

    if boat is None or schedule is None:
        st.stop()

    sch_boats = schedule.get("boats", {})
    if boat.boat_id not in sch_boats:
        st.error(
            f"Imbarcazione '{boat.boat_id}' assente nello schedule! "
            f"ID trovati nel file: {sorted(sch_boats.keys())}."
        )
        st.stop()

    # Scelta profilo di navigazione (solo se RESIDENT)
    nav_profile = "uniform"
    if boat.trip is not None:
        prof_label = st.radio(
            "Modello di consumo durante la navigazione in mare",
            ["Realistico a 3 fasi (andata / sosta in rada / rientro)", "Uniforme (potenza costante)"],
            horizontal=True,
        )
        nav_profile = "realistic" if prof_label.startswith("Realistico") else "uniform"

    # Esegue la simulazione su una copia per non alterare lo stato della barca in memoria
    res = run_boat_day_from_schedule(copy.deepcopy(boat), schedule, nav_profile=nav_profile)

    # --- 1. VERIFICA FISICA BATTERIA ---
    tol = 1e-3
    aligned = res["max_abs_err"] <= tol
    target_ok = res["soc_end"] + tol >= res["target_end"]
    out_ok = res["soc_at_out"] is None or (res["soc_at_out"] + tol >= res["target_out"])
    ok = aligned and target_ok and out_ok

    st.subheader(f"Verifica fisica batteria — {boat.boat_id}")
    if ok:
        st.success(f"[OK] Piano del porto fisicamente coerente con il Digital Twin di '{boat.boat_id}'.")
    else:
        motivi = []
        if not aligned:
            motivi.append(f"scarto modello SoC elevato ({res['max_abs_err']:.5f} alle ore {res['worst_hour']})")
        if not out_ok:
            motivi.append(f"SoC all'uscita sotto target ({res['soc_at_out']:.2%} < {res['target_out']:.0%})")
        if not target_ok:
            motivi.append(f"SoC finale sotto target ({res['soc_end']:.2%} < {res['target_end']:.0%})")
        st.error("[SCARTO] " + " | ".join(motivi))

    v1, v2, v3, v4 = st.columns(4)
    v1.metric("Esito verifica", "OK" if ok else "SCARTO")
    v2.metric("Max scarto SoC", f"{res['max_abs_err']:.5f}", f"ora {res['worst_hour']}" if res["worst_hour"] is not None else None)
    if res["soc_at_out"] is not None:
        v3.metric("SoC all'uscita", f"{res['soc_at_out']:.2%}", f"target {res['target_out']:.0%}")
    else:
        v3.metric("Sosta in porto", f"{boat.arrival_hour:.2f}–{boat.departure_hour:.2f}")
    v4.metric("SoC finale", f"{res['soc_end']:.2%}", f"target {res['target_end']:.0%}")

    # --- 2. RIEPILOGO ENERGETICO ED ECONOMICO DI BORDO ---
    bdata = sch_boats[boat.boat_id]
    cur_b2g_rev = bdata.get("b2g_revenue_eur", 0.0)
    cur_chg_kwh = bdata.get("total_charge_kwh", 0.0)
    cur_dis_kwh = bdata.get("total_b2g_discharge_kwh", 0.0)
    cur_port_cost = schedule.get("port_summary", {}).get("port_net_cost_eur")

    st.subheader("Riepilogo energetico ed economico")
    e1, e2, e3, e4 = st.columns(4)
    if baseline and boat.boat_id in baseline.get("boats", {}):
        base_b = baseline["boats"][boat.boat_id]
        base_b2g_rev = base_b.get("b2g_revenue_eur", 0.0)
        base_port_cost = baseline.get("port_summary", {}).get("port_net_cost_eur")

        e1.metric("Ricavo B2G barca", f"{cur_b2g_rev:.4f} EUR", f"{cur_b2g_rev - base_b2g_rev:+.4f} EUR")
        e2.metric("Carica / B2G", f"{cur_chg_kwh:.2f} / {cur_dis_kwh:.2f} kWh")
        e3.metric("Fascia viaggio", trip_window_label(bdata), f"prima: {trip_window_label(base_b)}")
        if cur_port_cost is not None and base_port_cost is not None:
            saving = base_port_cost - cur_port_cost
            e4.metric("Risparmio porto vs baseline", f"{saving:+.4f} EUR", f"costo: {cur_port_cost:+.4f}")
    else:
        e1.metric("Ricavo B2G barca", f"{cur_b2g_rev:.4f} EUR")
        e2.metric("Energia caricata", f"{cur_chg_kwh:.2f} kWh")
        e3.metric("Energia ceduta B2G", f"{cur_dis_kwh:.2f} kWh")
        if cur_port_cost is not None:
            e4.metric("Costo netto porto", f"{cur_port_cost:+.4f} EUR")

    # --- 3. GRAFICI TEMPORALI (SOLO LA PROPRIA BARCA) ---
    st.divider()
    st.subheader(f"Andamento giornaliero (24h) — {boat.boat_id}")
    timestamps = list(schedule.get("timestamps", [f"{i:02d}" for i in range(len(res["soc_simulated"]))]))

    # Serie SoC (%) continua su 24h (aggiunge 24:00 se la barca resta fino a mezzanotte)
    soc_index = list(timestamps)
    soc_sim_pct = [v * 100.0 if v is not None else None for v in res["soc_simulated"]]
    soc_exp_pct = [v * 100.0 if v is not None else None for v in res["soc_expected"]]
    if boat.departure_hour >= 24.0:
        soc_index.append("24:00")
        soc_sim_pct.append(res["soc_end"] * 100.0)
        soc_exp_pct.append(None)

    out_lbl = _hour_to_hhmm(boat.trip.out_hour) if boat.trip is not None else None
    ret_lbl = _hour_to_hhmm(boat.trip.return_hour) if boat.trip is not None else None

    col_g1, col_g2 = st.columns(2)

    with col_g1:
        fig_soc = go.Figure()
        fig_soc.add_trace(
            go.Scatter(
                x=soc_index,
                y=soc_sim_pct,
                name="SoC Bordo (Digital Twin)",
                line=dict(color="#0284c7", width=2.4),
            )
        )
        fig_soc.add_trace(
            go.Scatter(
                x=soc_index,
                y=soc_exp_pct,
                name="SoC Piano Porto (expected)",
                line=dict(color="#f59e0b", width=2.0, dash="dash"),
            )
        )
        fig_soc.add_hline(
            y=boat.soc_target * 100.0,
            line_dash="dot",
            line_color="#16a34a",
            annotation_text="Target uscita/partenza",
            annotation_position="top left",
        )
        if boat.trip is not None:
            fig_soc.add_hline(
                y=boat.trip.soc_final_target * 100.0,
                line_dash="dot",
                line_color="#9333ea",
                annotation_text="Target fine giornata",
                annotation_position="bottom left",
            )
            if out_lbl in soc_index and ret_lbl in soc_index:
                fig_soc.add_vrect(
                    x0=out_lbl,
                    x1=ret_lbl,
                    fillcolor="rgba(148, 163, 184, 0.18)",
                    line_width=0,
                    annotation_text="Navigazione",
                    annotation_position="top left",
                )
        fig_soc.add_hline(
            y=boat.soc_min * 100.0,
            line_dash="dot",
            line_color="#dc2626",
            annotation_text="SoC min",
            annotation_position="bottom right",
        )
        fig_soc.update_layout(
            title="Stato di Carica SoC (%) — Digital Twin vs Piano Porto",
            yaxis_title="SoC [%]",
            yaxis_range=[0, 105],
            xaxis=dict(type="category", categoryorder="array", categoryarray=soc_index),
            hovermode="x unified",
            height=400,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        )
        st.plotly_chart(fig_soc, use_container_width=True)

    with col_g2:
        fig_pwr = go.Figure()
        fig_pwr.add_trace(
            go.Bar(x=timestamps, y=res["charge_power_kw"], name="Carica da porto (+kW)", marker_color="#0ea5e9")
        )
        fig_pwr.add_trace(
            go.Bar(x=timestamps, y=[-x for x in res["b2g_power_kw"]], name="Scarica B2G (-kW)", marker_color="#f97316")
        )
        fig_pwr.add_trace(
            go.Bar(x=timestamps, y=[-x for x in res["nav_power_kw"]], name="Navigazione / Motori (-kW)", marker_color="#64748b")
        )
        fig_pwr.add_hline(y=0, line_color="#334155", line_width=1)
        if out_lbl in timestamps and ret_lbl in timestamps:
            fig_pwr.add_vrect(
                x0=out_lbl,
                x1=ret_lbl,
                fillcolor="rgba(148, 163, 184, 0.15)",
                line_width=0,
            )
        fig_pwr.update_layout(
            title="Flussi di potenza di bordo (kW)",
            yaxis_title="Potenza [kW]",
            barmode="relative",
            xaxis=dict(type="category", categoryorder="array", categoryarray=timestamps),
            hovermode="x unified",
            height=400,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        )
        st.plotly_chart(fig_pwr, use_container_width=True)

    if baseline and boat.boat_id in baseline.get("boats", {}):
        with st.expander("Confronto grafico SoC: Prima vs Dopo negoziazione", expanded=True):
            base_exp = [
                v * 100.0 if v is not None else None
                for v in baseline["boats"][boat.boat_id].get("expected_soc", [])
            ]
            fig_cmp = go.Figure()
            fig_cmp.add_trace(
                go.Scatter(
                    x=timestamps,
                    y=base_exp,
                    name="SoC Piano Porto (Prima)",
                    line=dict(color="#94a3b8", width=2.0, dash="dash"),
                )
            )
            fig_cmp.add_trace(
                go.Scatter(
                    x=timestamps,
                    y=[v * 100.0 if v is not None else None for v in res["soc_simulated"]],
                    name="SoC Bordo Digital Twin (Dopo)",
                    line=dict(color="#0284c7", width=2.4),
                )
            )
            fig_cmp.update_layout(
                title="Confronto SoC — Prima vs Dopo negoziazione",
                yaxis_title="SoC [%]",
                yaxis_range=[0, 105],
                xaxis=dict(type="category", categoryorder="array", categoryarray=timestamps),
                hovermode="x unified",
                height=360,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            )
            st.plotly_chart(fig_cmp, use_container_width=True)