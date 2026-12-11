"""Dashboard del stand: control de la simulacion, operacion, trazas multinube y Golden Set.

Uso (desde la raiz, con la API privada en 8000 y servicio_gcp en 8001):
    .\\.venv\\Scripts\\python -m streamlit run dashboard\\app.py
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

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
from dashboard.comparacion import inicio_desde_estado, razon_latigo, simular_estatica  # noqa: E402

API_URL = os.getenv("CHAINTWIN_PRIVATE_API_URL", "http://127.0.0.1:8000").rstrip("/")
API_KEY = os.getenv("CHAINTWIN_PRIVATE_API_KEY", "dev-private-azure-key-2026")
GCP_URL = os.getenv("CHAINTWIN_GCP_API_URL", "http://127.0.0.1:8001").rstrip("/")
RESUMEN = RAIZ / "evaluacion" / "resultados" / "resumen.json"
BASE = max(1, int(os.getenv("CHAINTWIN_BASE_DEMAND", "30")))  # lo que pide siempre la política estática
TEAL, MOSTAZA, AQUA, OSCURO = "#53AEA4", "#E6AA4A", "#9ACBC6", "#1E4342"

ESCENARIOS = {
    "Ola de calor 35°C": ("Viene ola de calor de 35 grados todo el fin de semana", False),
    "Pedido urgente en jerga chilena": ("Quedé pato, mándeme el doble al tiro po", False),
    "Demora en fábrica": ("Mándeme lo de siempre", True),
    "Semana normal": ("Mándeme lo de siempre", False),
}

st.set_page_config(page_title="Látigo · Stand", layout="wide")
# Streamlit no expone el color de captions ni placeholders: el 60 % de opacidad por defecto queda bajo 4.5:1
st.html(f"""<style>
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: #3B5F5D; }}
input::placeholder {{ color: #3B5F5D !important; opacity: 1; }}
::selection {{ background: {AQUA}; color: {OSCURO}; }}
</style>""")


@st.cache_resource
def memoria() -> SimpleNamespace:
    """Historial compartido por todas las pestañas: recargar la página no borra los gráficos del stand."""
    return SimpleNamespace(historia=[], ultima=None, inicio=None, semanas=[])


MEM = memoria()
FUENTE = dict(family="Barlow, sans-serif", size=16, color=OSCURO)


def estilo(fig: go.Figure, titulo: str, eje_y: str) -> go.Figure:
    fig.update_layout(title=dict(text=titulo, font=dict(family="Barlow Condensed, sans-serif", size=22)), font=FUENTE, height=420,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=dict(t=60, b=40, l=60, r=10), legend=dict(orientation="h", y=-0.22),
                      yaxis=dict(title=eje_y, gridcolor="#D3E3E1", zerolinecolor="#B9CFCC"))
    fig.update_xaxes(gridcolor="#D3E3E1")
    return fig


SIN_BARRA = {"displayModeBar": False}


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
    hist = [h for h in MEM.historia if h["semana"] != foto["semana"]]
    MEM.historia = sorted(hist + [foto], key=lambda h: h["semana"])
    return e


def fijar_inicio() -> None:
    """La comparación parte del estado real justo antes de la primera semana anotada."""
    if MEM.inicio is None:
        MEM.inicio = inicio_desde_estado(api("GET", "/state"))


def correr_semana(mensaje: str, atraso: bool) -> None:
    fijar_inicio()
    with st.spinner("Los agentes están decidiendo (puede tardar hasta ~30 s)…"):
        traza = MEM.ultima = ronda(mensaje, atraso=atraso, avanzar=True)
    if traza.get("avance"):
        pedido, fabrica = traza.get("pedido_minorista"), traza.get("fabrica") or {}
        MEM.semanas.append({"semana": traza["semana"], "demanda": pedido["quantity"] if pedido else 0,
                            "pedido_ia": fabrica.get("confirmed_qty", 0) if traza.get("compra") else 0,
                            "lead_time": fabrica.get("lead_time_weeks", 4 if atraso else 2),
                            "despacha": pedido is not None, "pide": True})
    elif traza.get("error"):
        # La ronda pudo dejar cambios a medias: la comparación vuelve a partir del estado actual
        MEM.inicio, MEM.semanas = None, []
    registrar_estado()


# ---------- Encabezado y estado de servicios ----------
st.title("Látigo", anchor=False)
st.caption("Gemelo digital de la cadena del helado · Azure (distribuidora privada) + GCP Cloud Run (mercado y fábrica)")
api_ok, gcp_ok = vivo(API_URL), vivo(GCP_URL)
ESTADO = {True: ":green-badge[:material/check_circle: En línea]", False: ":red-badge[:material/error: Sin conexión]"}
c1, c2 = st.columns(2)
c1.markdown(f"**API privada (Azure)** &nbsp; {ESTADO[api_ok]}")
c2.markdown(f"**Servicio B2B (GCP)** &nbsp; {ESTADO[gcp_ok]}")
if not api_ok:
    st.error("No hay conexión con la API privada. Levántala antes de usar el dashboard (ver agentes/README.md).")
    st.stop()
if not MEM.historia:
    estado = registrar_estado()

# ---------- Control de simulación y shocks ----------
st.header("Control de simulación y shocks", anchor=False)
cols = st.columns(len(ESCENARIOS))
for col, (nombre, (mensaje, atraso)) in zip(cols, ESCENARIOS.items()):
    if col.button(nombre, use_container_width=True):
        correr_semana(mensaje, atraso)

with st.form("pedido_libre"):
    f1, f2, f3 = st.columns([4, 1, 1], vertical_alignment="bottom")
    texto = f1.text_input("Pedido del minorista en texto libre", placeholder="Necesito 80 unidades para el sábado")
    atraso_libre = f2.checkbox("Fábrica atrasada")
    if f3.form_submit_button("Ejecutar semana", use_container_width=True) and texto.strip():
        correr_semana(texto.strip(), atraso_libre)

b1, b2, _ = st.columns([1, 1, 3])
if b1.button("Avanzar semana sin pedido"):
    fijar_inicio()
    semana = api("POST", "/step")["week"] - 1
    MEM.semanas.append({"semana": semana, "demanda": 0, "pedido_ia": 0, "lead_time": 2,
                        "despacha": False, "pide": False})
    registrar_estado()
if b2.button("Reiniciar simulación"):
    api("POST", "/reset", json={"initial_week": 1, "initial_stock": 100, "initial_backlog": 0,
                                 "last_demand": 30, "clear_logs": True})
    MEM.historia, MEM.ultima, MEM.inicio, MEM.semanas = [], None, None, []
    registrar_estado()

traza = MEM.ultima
if traza:
    st.subheader(f"Última semana · {traza.get('mensaje', '')}", anchor=False)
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

# ---------- Gráficos de operación ----------
st.header("Operación de la distribuidora", anchor=False)
hist = pd.DataFrame(MEM.historia)
g1, g2 = st.columns(2)
fig = go.Figure()
fig.add_scatter(x=hist["semana"], y=hist["stock"], name="Stock", mode="lines+markers", line=dict(color=TEAL, width=3))
fig.add_scatter(x=hist["semana"], y=hist["backlog"], name="Backlog", mode="lines+markers", line=dict(color=MOSTAZA, width=3))
fig.add_scatter(x=hist["semana"], y=hist["en_transito"], name="En tránsito", mode="lines",
                line=dict(color=OSCURO, width=2, dash="dot"))
estilo(fig, "Stock vs. backlog por semana", "Unidades").update_xaxes(title="Semana", dtick=1)
g1.plotly_chart(fig, use_container_width=True, config=SIN_BARRA)
fig = go.Figure()
fig.add_bar(x=hist["semana"], y=hist["costo_stock"], name="Costo de stock (1 por u.)", marker_color=TEAL)
fig.add_bar(x=hist["semana"], y=hist["costo_backlog"], name="Costo de backlog (3 por u.)", marker_color=MOSTAZA)
ult = MEM.historia[-1]
fig.update_layout(barmode="stack")
estilo(fig, f"Costos acumulados · total {ult['costo_total']:.0f} a la semana {ult['semana']}", "Costo")
fig.update_xaxes(title="Semana", dtick=1)
g2.plotly_chart(fig, use_container_width=True, config=SIN_BARRA)

# ---------- Efecto látigo ----------
st.header("Efecto látigo: IA vs. política estática", anchor=False)
if len(MEM.semanas) < 3:
    st.info(f"Corre al menos 3 semanas para comparar (van {len(MEM.semanas)}). "
            f"La política estática pide siempre {BASE} u. a fábrica, pase lo que pase.")
else:
    sem = pd.DataFrame(MEM.semanas)
    costo_ia = MEM.historia[-1]["costo_total"] - MEM.inicio["costo"]
    costo_est = simular_estatica(MEM.inicio, MEM.semanas, BASE)
    ahorro = costo_est - costo_ia
    razon = razon_latigo(sem["demanda"].tolist(), sem["pedido_ia"].tolist())
    k = st.columns(4)
    k[0].metric("Costo con IA", f"{costo_ia:,.0f}".replace(",", "."))
    k[1].metric(f"Costo con política estática ({BASE} u./sem.)", f"{costo_est:,.0f}".replace(",", "."))
    k[2].metric("Ahorro de la IA", f"{ahorro:,.0f}".replace(",", "."),
                f"{ahorro / costo_est:+.0%}" if costo_est else None)
    k[3].metric("Razón de látigo de la IA", f"{razon:.1f}".replace(".", ",") if razon is not None else "—",
                help="Varianza de los pedidos a fábrica dividida por la varianza de la demanda. "
                     "1 = no amplifica; sobre 1, la IA le traspasa más variabilidad a la fábrica.")
    fig = go.Figure()
    fig.add_scatter(x=sem["semana"], y=sem["demanda"], name="Demanda del minorista", mode="lines+markers",
                    line=dict(color=OSCURO, width=3))
    fig.add_scatter(x=sem["semana"], y=sem["pedido_ia"], name="Pedido de la IA a fábrica", mode="lines+markers",
                    line=dict(color=TEAL, width=3))
    fig.add_scatter(x=sem["semana"], y=[BASE if p else 0 for p in sem["pide"]], name="Pedido de la política estática",
                    mode="lines", line=dict(color=MOSTAZA, width=3, dash="dash"))
    estilo(fig, f"Demanda vs. pedidos a fábrica · {len(sem)} semanas", "Unidades").update_xaxes(title="Semana", dtick=1)
    st.plotly_chart(fig, use_container_width=True, config=SIN_BARRA)
    st.caption("La política estática se simula con la misma demanda, las mismas reglas de la API y el mismo "
               "estado inicial. Sus pedidos tardan en llegar, así que su backlog se nota desde la 4.ª semana: "
               "la comparación es justa con 6 semanas o más. Si una ronda se interrumpe, vuelve a empezar.")

# ---------- Trazabilidad Multi-Cloud ----------
st.header("Trazabilidad multinube", anchor=False)
t1, t2 = st.columns(2)
with t1:
    st.subheader("Llamadas de la última semana", anchor=False)
    if traza and traza.get("api_calls"):
        llamadas = pd.DataFrame(traza["api_calls"])
        llamadas.insert(0, "nube", llamadas["service"].map({"privada": "Azure-Private", "gcp": "GCP-CloudRun"}))
        st.dataframe(llamadas[["nube", "agent", "method", "path", "status", "latency_ms", "attempts", "error"]]
                     .rename(columns={"agent": "agente", "method": "método", "path": "ruta", "status": "estado",
                                      "latency_ms": "latencia (ms)", "attempts": "intentos"}),
                     hide_index=True, use_container_width=True)
    else:
        st.caption("Ejecuta una semana para ver las llamadas a ambas nubes.")
with t2:
    st.subheader("Auditoría de la API privada (GET /logs)", anchor=False)
    logs = pd.DataFrame(api("GET", "/logs", params={"limit": 50})["logs"])
    if not logs.empty:
        logs["hora"] = pd.to_datetime(logs["timestamp"]).dt.tz_convert("America/Santiago").dt.strftime("%H:%M:%S")
        st.dataframe(logs[["hora", "caller_agent", "cloud_origin", "method", "endpoint", "status_code", "latency_ms"]]
                     .rename(columns={"caller_agent": "agente", "cloud_origin": "nube", "method": "método",
                                      "endpoint": "ruta", "status_code": "estado", "latency_ms": "latencia (ms)"}),
                     hide_index=True, use_container_width=True)
    st.caption("GCP nunca llama a la API privada: aquí solo aparecen llamadas del lado Azure.")

# ---------- Golden Set ----------
st.header("Resultados del Golden Set", anchor=False)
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
    for crit, color in (("interpretacion", TEAL), ("calculo", OSCURO), ("estructura", AQUA), ("todos", MOSTAZA)):
        fig.add_bar(x=cat["categoria"], y=cat[crit], name=crit.capitalize(), marker_color=color)
    fig.update_layout(barmode="group")
    estilo(fig, "% de acierto por categoría", "%").update_yaxes(range=[0, 100])
    st.plotly_chart(fig, use_container_width=True, config=SIN_BARRA)
    st.caption(f"{r['ejecuciones']} ejecuciones · {r['casos']} casos × {len(r['corridas'])} corridas · "
               f"Gemini no respondió en {r['fallo_mercado_pct']}% · {r['tokens_total']:,} tokens · "
               f"costo estimado US$ {r['costo_estimado_usd']} "
               f"(supuesto: US$ {r['supuesto_precio_usd_1m_tokens']} por millón de tokens)")
