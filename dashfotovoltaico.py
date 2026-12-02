import time
import numpy as np
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Monitoraggio Impianto Fotovoltaico — Open Day DII",
    page_icon="☀️",
    layout="wide",
)


def calcola_riga_istante(
    ts: pd.Timestamp,
    kw_picco: float,
    fattore_meteo: float,
    tariffa_cessione: float,
    rng: np.random.Generator,
    passo_ore: float = 1.0,
) -> dict:
    ora = ts.hour + ts.minute / 60.0
    # Curva a campana tra le 6:00 e le 20:00
    if 6.0 <= ora <= 20.0:
        fase = np.pi * (ora - 6.0) / 14.0
        irraggiamento_base = max(0.0, np.sin(fase) ** 1.4)
    else:
        irraggiamento_base = 0.0

    # Variazione meteo/nuvole
    rumore_meteo = rng.uniform(0.75, 1.15)
    irraggiamento = round(min(1000.0, irraggiamento_base * 950.0 * fattore_meteo * rumore_meteo), 1)

    # Produzione in kW (con lieve degrado termico sopra i 25 °C)
    temp_pannello = round(14.0 + irraggiamento * 0.032 + rng.normal(0, 1.5), 1)
    perdita_termica = max(0.85, 1.0 - max(0.0, temp_pannello - 25.0) * 0.004)
    produzione_kw = round((irraggiamento / 1000.0) * kw_picco * perdita_termica, 2)

    # Consumo domestico/laboratorio (picchi mattina e sera)
    consumo_base = (
        0.7
        + 0.6 * np.exp(-((ora - 8.5) ** 2) / 4.0)
        + 1.1 * np.exp(-((ora - 19.5) ** 2) / 5.0)
    )
    consumo_kw = round(max(0.25, consumo_base + rng.normal(0, 0.2)), 2)

    autoconsumo_kw = round(min(produzione_kw, consumo_kw), 2)
    immesso_rete_kw = round(max(0.0, produzione_kw - autoconsumo_kw), 2)
    prelevato_rete_kw = round(max(0.0, consumo_kw - autoconsumo_kw), 2)

    # Energia su intervallo passo_ore (kWh = kW * ore)
    energia_prod_kwh = round(produzione_kw * passo_ore, 3)
    energia_imm_kwh = round(immesso_rete_kw * passo_ore, 3)
    energia_prel_kwh = round(prelevato_rete_kw * passo_ore, 3)
    ricavo_eur = round(energia_imm_kwh * tariffa_cessione, 3)

    return {
        "Timestamp": ts,
        "Giorno": ts.strftime("%d/%m"),
        "Ora": ts.strftime("%H:%M"),
        "Irraggiamento_Wm2": irraggiamento,
        "Temp_Pannelli_C": temp_pannello,
        "Produzione_kW": produzione_kw,
        "Consumo_kW": consumo_kw,
        "Autoconsumo_kW": autoconsumo_kw,
        "Immessi_Rete_kW": immesso_rete_kw,
        "Prelevati_Rete_kW": prelevato_rete_kw,
        "Energia_Prod_kWh": energia_prod_kwh,
        "Energia_Imm_kWh": energia_imm_kwh,
        "Energia_Prel_kWh": energia_prel_kwh,
        "Ricavo_Rete_EUR": ricavo_eur,
    }


def genera_storico_iniziale(
    giorni: int,
    kw_picco: float,
    fattore_meteo: float,
    tariffa_cessione: float,
    seed: int = 42,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    timestamps = pd.date_range(end=pd.Timestamp.now().floor("h"), periods=giorni * 24, freq="h")
    righe = [
        calcola_riga_istante(
            ts=ts,
            kw_picco=kw_picco,
            fattore_meteo=fattore_meteo,
            tariffa_cessione=tariffa_cessione,
            rng=rng,
            passo_ore=1.0,
        )
        for ts in timestamps
    ]
    return pd.DataFrame(righe)


# --- STATO IN SESSIONE ---
if "seed_fv" not in st.session_state:
    st.session_state["seed_fv"] = 42
if "rng_live" not in st.session_state:
    st.session_state["rng_live"] = np.random.default_rng(st.session_state["seed_fv"] + 1000)

# --- SIDEBAR: PARAMETRI DI SIMULAZIONE, LIVE E FILTRI ---
st.sidebar.header("⚙️ Simulazione & Filtri")

kw_picco = st.sidebar.slider("Potenza nominale impianto (kWp)", min_value=2.0, max_value=20.0, value=6.0, step=0.5)
profilo_meteo = st.sidebar.selectbox(
    "Condizioni meteo simulate",
    ["Soleggiato (100%)", "Parzialmente nuvoloso (75%)", "Nuvoloso / Invernale (45%)"],
)
mappa_meteo = {
    "Soleggiato (100%)": 1.0,
    "Parzialmente nuvoloso (75%)": 0.75,
    "Nuvoloso / Invernale (45%)": 0.45,
}
fattore_meteo = mappa_meteo[profilo_meteo]

tariffa_cessione = st.sidebar.slider(
    "Tariffa vendita in rete (€/kWh)",
    min_value=0.05,
    max_value=0.30,
    value=0.10,
    step=0.01,
)

giorni_sim = st.sidebar.slider("Finestra temporale (giorni)", min_value=1, max_value=14, value=3, step=1)
solo_diurno = st.sidebar.checkbox("Mostra solo fascia diurna (Produzione > 0)", value=False)

st.sidebar.divider()
st.sidebar.subheader("📡 Modalità Tempo Reale")
modalita_live = st.sidebar.toggle("Attiva streaming simulato", value=False)
intervallo_sec = st.sidebar.slider("Frequenza aggiornamento (sec)", min_value=1, max_value=10, value=2, step=1)
minuti_per_step = st.sidebar.select_slider(
    "Avanzamento orologio per campione",
    options=[15, 30, 60],
    value=60,
    format_func=lambda m: f"+{m} min",
)

col_btn1, col_btn2 = st.sidebar.columns(2)
if col_btn1.button("🎲 Rigenera", use_container_width=True):
    st.session_state["seed_fv"] += 1
    st.session_state["rng_live"] = np.random.default_rng(st.session_state["seed_fv"] + 1000)
    st.session_state.pop("df_fv_live", None)
    st.rerun()

if col_btn2.button("➕ 1 Campione", use_container_width=True):
    st.session_state["step_manuale"] = True

# Inizializza o aggiorna storico in sessione
config_chiave = (giorni_sim, kw_picco, fattore_meteo, tariffa_cessione, st.session_state["seed_fv"])
if "df_fv_live" not in st.session_state or st.session_state.get("config_fv") != config_chiave:
    st.session_state["df_fv_live"] = genera_storico_iniziale(
        giorni=giorni_sim,
        kw_picco=kw_picco,
        fattore_meteo=fattore_meteo,
        tariffa_cessione=tariffa_cessione,
        seed=st.session_state["seed_fv"],
    )
    st.session_state["config_fv"] = config_chiave

# Aggiunge un nuovo punto temporale se richiesto dalla modalità live o dal bottone manuale
aggiungi_punto = modalita_live or st.session_state.pop("step_manuale", False)
if aggiungi_punto:
    df_curr = st.session_state["df_fv_live"]
    ultimo_ts = pd.Timestamp(df_curr["Timestamp"].iloc[-1])
    nuovo_ts = ultimo_ts + pd.Timedelta(minutes=minuti_per_step)
    nuova_riga = calcola_riga_istante(
        ts=nuovo_ts,
        kw_picco=kw_picco,
        fattore_meteo=fattore_meteo,
        tariffa_cessione=tariffa_cessione,
        rng=st.session_state["rng_live"],
        passo_ore=minuti_per_step / 60.0,
    )
    df_aggiornato = pd.concat([df_curr, pd.DataFrame([nuova_riga])], ignore_index=True)
    # Mantiene una finestra ordinata per non far crescere all'infinito la memoria
    max_righe = max(24, giorni_sim * 24 * (60 // minuti_per_step))
    st.session_state["df_fv_live"] = df_aggiornato.tail(max_righe).reset_index(drop=True)

df = st.session_state["df_fv_live"].copy()
if solo_diurno:
    df = df[df["Produzione_kW"] > 0].copy()

# --- INTESTAZIONE E KPI ---
st.title("☀️ Smart Grid & Fotovoltaico — Dashboard Simulazione")
stato_badge = "🟢 LIVE ATTIVO" if modalita_live else "⏸️ PAUSA / STATICO"
st.caption(
    f"Simulazione telemetria energetica e ricavo da cessione in rete con Python e Streamlit — Stato: **{stato_badge}**"
)

k1, k2, k3, k4, k5 = st.columns(5)
if len(df) > 0:
    energia_prodotta_kwh = df["Energia_Prod_kWh"].sum()
    autoconsumo_kwh = (df["Autoconsumo_kW"] * (minuti_per_step / 60.0)).sum()
    pct_autoconsumo = (autoconsumo_kwh / energia_prodotta_kwh * 100) if energia_prodotta_kwh > 0 else 0.0
    picco_kw = df["Produzione_kW"].max()
    ricavo_tot_eur = df["Ricavo_Rete_EUR"].sum()
    ultimo_kw = df.sort_values("Timestamp")["Produzione_kW"].iloc[-1]

    k1.metric("Energia prodotta", f"{energia_prodotta_kwh:.1f} kWh")
    k2.metric("Picco / Ultimo", f"{picco_kw:.2f} / {ultimo_kw:.2f} kW")
    k3.metric("Autoconsumo", f"{pct_autoconsumo:.1f}%")
    k4.metric("Prelievo da rete", f"{df['Energia_Prel_kWh'].sum():.1f} kWh")
    k5.metric("Ricavo vendita rete", f"{ricavo_tot_eur:.2f} €")
else:
    k1.metric("Energia prodotta", "0.0 kWh")
    k2.metric("Picco / Ultimo", "0.00 / 0.00 kW")
    k3.metric("Autoconsumo", "0.0%")
    k4.metric("Prelievo da rete", "0.0 kWh")
    k5.metric("Ricavo vendita rete", "0.00 €")

st.divider()

# --- GRAFICI E DETTAGLI ---
tab1, tab2, tab3 = st.tabs(["📈 Produzione & Ricavi", "🌡️ Irraggiamento & Pannelli", "📋 Log Telemetria"])

with tab1:
    if len(df) > 0:
        serie_confronto = (
            df.sort_values("Timestamp")
            .set_index("Timestamp")[["Produzione_kW", "Consumo_kW", "Autoconsumo_kW"]]
            .rename(columns={
                "Produzione_kW": "Produzione (kW)",
                "Consumo_kW": "Consumo (kW)",
                "Autoconsumo_kW": "Autoconsumo (kW)",
            })
        )
        st.subheader("Andamento temporale: Produzione, Consumo e Autoconsumo (kW)")
        st.line_chart(serie_confronto)

        col_b1, col_b2 = st.columns(2)
        with col_b1:
            st.subheader("Energia giornaliera: Produzione vs Immessi vs Prelevati (kWh)")
            daily_en = (
                df.sort_values("Timestamp")
                .groupby("Giorno", sort=False)[["Energia_Prod_kWh", "Energia_Imm_kWh", "Energia_Prel_kWh"]]
                .sum()
                .rename(columns={
                    "Energia_Prod_kWh": "Prodotta (kWh)",
                    "Energia_Imm_kWh": "Immessa in rete (kWh)",
                    "Energia_Prel_kWh": "Prelevata da rete (kWh)",
                })
            )
            st.bar_chart(daily_en, stack=False)

        with col_b2:
            st.subheader("Ricavo giornaliero stimato dalla vendita in rete (€)")
            daily_eur = (
                df.sort_values("Timestamp")
                .groupby("Giorno", sort=False)[["Ricavo_Rete_EUR"]]
                .sum()
                .rename(columns={"Ricavo_Rete_EUR": "Ricavo vendita (€)"})
            )
            st.bar_chart(daily_eur)
    else:
        st.info("Nessun dato disponibile con i filtri attivi.")

with tab2:
    if len(df) > 0:
        col_a, col_b = st.columns(2)
        with col_a:
            st.subheader("Irraggiamento solare (W/m²)")
            st.area_chart(df.sort_values("Timestamp").set_index("Timestamp")["Irraggiamento_Wm2"])
        with col_b:
            st.subheader("Temperatura stimata pannelli (°C)")
            st.line_chart(df.sort_values("Timestamp").set_index("Timestamp")["Temp_Pannelli_C"])
    else:
        st.info("Nessun dato disponibile con i filtri attivi.")

with tab3:
    st.subheader("Dati simulati (storico + campioni live)")
    st.dataframe(df, use_container_width=True)
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="⬇️ Scarica CSV telemetria",
        data=csv_bytes,
        file_name="simulazione_fotovoltaico_live.csv",
        mime="text/csv",
    )

# Loop di aggiornamento in tempo reale (a fine script così tutta la UI è già disegnata)
if modalita_live:
    time.sleep(intervallo_sec)
    st.rerun()