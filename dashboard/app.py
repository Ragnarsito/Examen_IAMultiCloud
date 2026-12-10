"""Dashboard del stand: control de la simulacion, operacion, trazas multinube y Golden Set.

Uso (desde la raiz, con la API privada en 8000 y servicio_gcp en 8001):
    .\\.venv\\Scripts\\python -m streamlit run dashboard\\app.py
"""
import json
import os
import sys
from pathlib import Path

import httpx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
load_dotenv(RAIZ / ".env")
os.environ.setdefault("CHAINTWIN_CLOUD_ORIGIN", "Azure-Private")

from agentes.orchestrator import ronda  # noqa: E402

API_URL = os.getenv("CHAINTWIN_PRIVATE_API_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("CHAINTWIN_PRIVATE_API_KEY", "dev-private-azure-key-2026")
GCP_URL = os.getenv("CHAINTWIN_GCP_API_URL", "http://127.0.0.1:8001")
RESUMEN = RAIZ / "evaluacion" / "resultados" / "resumen.json"
AZUL, VERDE, OXIDO, MOSTAZA = "#1D4F91", "#276B45", "#9C3B2A", "#D99A1E"

ESCENARIOS = {
    "Ola de calor 35°C": ("Viene ola de calor de 35 grados todo el fin de semana", False),
    "Pedido urgente en jerga chilena": ("Quedé pato, mándeme el doble al tiro po", False),
    "Demora en fábrica": ("Mándeme lo de siempre", True),
    "Semana normal": ("Mándeme lo de siempre", False),
}

st.set_page_config(page_title="ChainTwin AI · Stand", layout="wide")


def api(metodo: str, ruta: str, **kw):
    r = httpx.request(metodo, API_URL + ruta, timeout=10,
                      headers={"X-PRIVATE-API-Key": API_KEY, "X-Agent-Name": "Dashboard",
                               "X-Cloud-Origin": "Azure-Private"}, **kw)
    r.raise_for_status()
    return r.json()


def vivo(url: str) -> bool:
    try:
        return httpx.get(url + "/health", timeout=2).is_success
    except httpx.HTTPError:
        return False


def registrar_estado() -> dict:
    """La API no guarda historial: se toma una foto de /state tras cada accion."""
    e = api("GET", "/state")
    d = e["distributor"]
    foto = {"semana": e["week"], "stock": d["stock"], "backlog": d["backlog"],
            "costo_stock": d["holding_cost"], "costo_backlog": d["backlog_cost"],
            "costo_total": d["total_cost"], "en_transito": sum(o["dispatched_qty"] for o in e["orders_in_transit"])}
    hist = [h for h in st.session_state.historia if h["semana"] != foto["semana"]]
    st.session_state.historia = sorted(hist + [foto], key=lambda h: h["semana"])
    return e


def correr_semana(mensaje: str, atraso: bool) -> None:
    with st.spinner("Los agentes están decidiendo (puede tardar hasta ~30 s)…"):
        st.session_state.ultima = ronda(mensaje, atraso=atraso, avanzar=True)
    registrar_estado()


st.session_state.setdefault("historia", [])
st.session_state.setdefault("ultima", None)

# ---------- Encabezado y estado de servicios ----------
st.title("ChainTwin AI")
st.caption("Gemelo digital de la cadena del helado · Azure (distribuidora privada) + GCP Cloud Run (mercado y fábrica)")
c1, c2 = st.columns(2)
api_ok, gcp_ok = vivo(API_URL), vivo(GCP_URL)
c1.markdown(f"**API privada (Azure)** {'🟢 en línea' if api_ok else '🔴 sin conexión'} · `{API_URL}`")
c2.markdown(f"**Servicio B2B (GCP)** {'🟢 en línea' if gcp_ok else '🔴 sin conexión'} · `{GCP_URL}`")
if not api_ok:
    st.error("No hay conexión con la API privada. Levántala antes de usar el dashboard (ver agentes/README.md).")
    st.stop()
if not st.session_state.historia:
    estado = registrar_estado()

# ---------- 1. Control de simulación y shocks ----------
st.header("1 · Control de simulación y shocks")
cols = st.columns(len(ESCENARIOS))
for col, (nombre, (mensaje, atraso)) in zip(cols, ESCENARIOS.items()):
    if col.button(nombre, use_container_width=True):
        correr_semana(mensaje, atraso)

with st.form("pedido_libre"):
    f1, f2, f3 = st.columns([4, 1, 1])
    texto = f1.text_input("Pedido del minorista en texto libre", placeholder="Ej: necesito 80 unidades para el sábado")
    atraso_libre = f2.checkbox("Fábrica atrasada")
    if f3.form_submit_button("Ejecutar semana", use_container_width=True) and texto.strip():
        correr_semana(texto.strip(), atraso_libre)

b1, b2, _ = st.columns([1, 1, 3])
if b1.button("Avanzar semana sin pedido"):
    api("POST", "/step")
    registrar_estado()
if b2.button("Reiniciar simulación"):
    api("POST", "/reset", json={"initial_week": 1, "initial_stock": 100, "initial_backlog": 0,
                                 "last_demand": 30, "clear_logs": True})
    st.session_state.historia, st.session_state.ultima = [], None
    registrar_estado()

traza = st.session_state.ultima
if traza:
    st.subheader(f"Última semana · {traza.get('mensaje', '')}")
    pedido = traza.get("pedido_minorista") or {}
    calculo = (traza.get("decision") or {}).get("calculo", {})
    fabrica = traza.get("fabrica") or {}
    m = st.columns(4)
    m[0].metric("Pedido interpretado", pedido.get("quantity", "—"),
                f"×{pedido.get('demand_multiplier', 1)} · {pedido.get('urgency', '—')}" if pedido else None)
    m[1].metric("Despachado al minorista", (traza.get("despacho") or {}).get("dispatched_qty", "—"))
    m[2].metric("Compra recomendada", calculo.get("cantidad_recomendada", "—"),
                f"estática: {calculo.get('politica_estatica', '—')}" if calculo else None, delta_color="off")
    m[3].metric("Confirmado por fábrica", fabrica.get("confirmed_qty", "—"),
                f"{fabrica.get('status', '')} · {fabrica.get('lead_time_weeks', '')} sem" if fabrica else None,
                delta_color="off")
    st.info(traza.get("resultado", ""))
    if traza.get("fallbacks"):
        st.warning("Respaldo con reglas fijas en: " + ", ".join(traza["fallbacks"]))
    if traza.get("error"):
        st.error(traza["error"])

# ---------- 2. Gráficos de operación ----------
st.header("2 · Operación de la distribuidora")
hist = pd.DataFrame(st.session_state.historia)
g1, g2 = st.columns(2)
fig = go.Figure()
fig.add_scatter(x=hist["semana"], y=hist["stock"], name="Stock", mode="lines+markers", line=dict(color=AZUL, width=3))
fig.add_scatter(x=hist["semana"], y=hist["backlog"], name="Backlog", mode="lines+markers", line=dict(color=OXIDO, width=3))
fig.add_scatter(x=hist["semana"], y=hist["en_transito"], name="En tránsito", mode="lines",
                line=dict(color=MOSTAZA, width=2, dash="dot"))
fig.update_layout(title="Stock vs. backlog por semana", xaxis_title="Semana", yaxis_title="Unidades",
                  height=360, margin=dict(t=50, b=40, l=40, r=10), legend=dict(orientation="h", y=-0.25))
g1.plotly_chart(fig, use_container_width=True)
fig = go.Figure()
fig.add_bar(x=hist["semana"], y=hist["costo_stock"], name="Costo de stock (1 por u.)", marker_color=AZUL)
fig.add_bar(x=hist["semana"], y=hist["costo_backlog"], name="Costo de backlog (3 por u.)", marker_color=OXIDO)
fig.update_layout(barmode="stack", title="Costos acumulados", xaxis_title="Semana", yaxis_title="Costo",
                  height=360, margin=dict(t=50, b=40, l=40, r=10), legend=dict(orientation="h", y=-0.25))
g2.plotly_chart(fig, use_container_width=True)
ult = st.session_state.historia[-1]
st.caption(f"Semana {ult['semana']} · costo total acumulado {ult['costo_total']:.0f}")

# ---------- 3. Trazabilidad Multi-Cloud ----------
st.header("3 · Trazabilidad multinube")
t1, t2 = st.columns(2)
with t1:
    st.subheader("Llamadas de la última semana")
    if traza and traza.get("api_calls"):
        llamadas = pd.DataFrame(traza["api_calls"])
        llamadas.insert(0, "nube", llamadas["service"].map({"privada": "Azure-Private", "gcp": "GCP-CloudRun"}))
        st.dataframe(llamadas[["nube", "agent", "method", "path", "status", "latency_ms", "attempts", "error"]],
                     hide_index=True, use_container_width=True)
    else:
        st.caption("Ejecuta una semana para ver las llamadas a ambas nubes.")
with t2:
    st.subheader("Auditoría de la API privada (GET /logs)")
    logs = pd.DataFrame(api("GET", "/logs", params={"limit": 50})["logs"])
    if not logs.empty:
        st.dataframe(logs[["timestamp", "caller_agent", "cloud_origin", "method", "endpoint",
                           "status_code", "latency_ms"]], hide_index=True, use_container_width=True)
    st.caption("GCP nunca llama a la API privada: aquí solo aparecen llamadas del lado Azure.")

# ---------- 4. Golden Set ----------
st.header("4 · Resultados del Golden Set")
if not RESUMEN.exists():
    st.info("Aún no hay resultados. Corre `python -m evaluacion.correr` (ver evaluacion/README.md).")
else:
    r = json.loads(RESUMEN.read_text(encoding="utf-8"))
    a = r["acierto_pct"]
    k = st.columns(5)
    k[0].metric("Acierto en los 3 criterios", f"{a['todos']}%")
    k[1].metric("Interpretación", f"{a['interpretacion']}%")
    k[2].metric("Cálculo del pedido", f"{a['calculo']}%")
    k[3].metric("Salida estructurada", f"{a['estructura']}%")
    k[4].metric("Latencia prom. / p95", f"{r['latencia_ms']['promedio'] / 1000:.1f} / {r['latencia_ms']['p95'] / 1000:.1f} s")
    cat = pd.DataFrame(r["por_categoria"]).T.reset_index(names="categoria")
    fig = go.Figure()
    for crit, color in (("interpretacion", VERDE), ("calculo", AZUL), ("estructura", MOSTAZA), ("todos", OXIDO)):
        fig.add_bar(x=cat["categoria"], y=cat[crit], name=crit.capitalize(), marker_color=color)
    fig.update_layout(barmode="group", title="% de acierto por categoría", yaxis=dict(range=[0, 100], title="%"),
                      height=380, margin=dict(t=50, b=40, l=40, r=10), legend=dict(orientation="h", y=-0.2))
    st.plotly_chart(fig, use_container_width=True)
    st.caption(f"{r['ejecuciones']} ejecuciones · {r['casos']} casos × {len(r['corridas'])} corridas · "
               f"Gemini no respondió en {r['fallo_mercado_pct']}% · {r['tokens_total']:,} tokens · "
               f"costo estimado US$ {r['costo_estimado_usd']} "
               f"(supuesto: US$ {r['supuesto_precio_usd_1m_tokens']} por millón de tokens)")
