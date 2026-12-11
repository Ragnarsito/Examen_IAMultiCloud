"""decidir(caso): una decision de compra aislada, para el golden set.

Formato del caso (solo "mensaje" es obligatorio):
{
  "mensaje": "se viene ola de calor, mandame el triple",
  "estado": {"week": 1, "stock": 100, "backlog": 0, "en_transito": 0, "last_demand": 30},
  "base_demand": 30,
  "desviacion_demanda": 0,
  "lead_time_semanas": 2,
  "simulate_delay": false
}
La cantidad se calcula con el estado del caso, sin registrar ni despachar antes el
pedido del minorista. Referencia equivalente:
calcular_pedido(demanda_planificada(demanda, base), desviacion, lead_time, stock, en_transito, backlog)
"""
import time

from agentes import distributor
from agentes.clientes import ErrorDeServicio, api_privada, servicio_gcp

SKU = "HEL-CONGELADOS"
LEAD_TIME_NORMAL, LEAD_TIME_ATRASO = 2, 4


def preparar_estado(api, estado: dict) -> None:
    """Deja la API como dice el caso. /reset no admite ordenes en transito."""
    api.llamar("POST", "/reset", "GoldenSet", repetible=True, json={
        "initial_week": estado.get("week", 1),
        "initial_stock": estado.get("stock", 100),
        "initial_backlog": estado.get("backlog", 0),
        "last_demand": estado.get("last_demand", 30),
    })
    if estado.get("en_transito", 0) > 0:
        api.llamar("POST", "/order", "GoldenSet", repetible=False, json={
            "from_tier": "DISTRIBUIDOR", "to_tier": "FABRICA", "sku": SKU,
            "quantity": estado["en_transito"], "lead_time_weeks": 1,
        })


def decidir(caso: dict, transporte_privado=None, transporte_gcp=None) -> dict:
    inicio = time.perf_counter()
    llamadas: list = []
    api = api_privada(llamadas, transporte_privado)
    gcp = servicio_gcp(llamadas, transporte_gcp)
    sku = caso.get("sku", SKU)
    salida = {"sku": sku, "quantity": 0, "needs_clarification": False,
              "fallback_used": False, "parsed": {}, "api_calls": llamadas,
              "latency_ms": 0.0, "tokens": 0}

    def terminar() -> dict:
        salida["latency_ms"] = round((time.perf_counter() - inicio) * 1000, 1)
        return salida

    try:
        preparar_estado(api, caso.get("estado", {}))
        estado = distributor.leer_estado(api)
    except ErrorDeServicio as e:
        salida.update(fallback_used=True, needs_clarification=True,
                      parsed={"error": str(e)})
        return terminar()

    mensaje = str(caso.get("mensaje", "")).strip()
    if not mensaje:
        salida["needs_clarification"] = True
        return terminar()

    base = max(1, int(caso.get("base_demand", estado["last_demand"])))
    try:
        mercado = gcp.llamar("POST", "/market/interpret", "OrchestratorAgent", repetible=True,
                             json={"week": estado["week"], "message": mensaje,
                                   "base_demand": base, "sku": sku})
        pedido = mercado["parsed_order"]
        salida["tokens"] += mercado.get("usage", {}).get("total_tokens", 0)
    except ErrorDeServicio:
        # Sin MarketAgent se asume la demanda normal y se deja marcado.
        pedido = {"quantity": base, "demand_multiplier": 1.0,
                  "urgency": "normal", "needs_clarification": False}
        salida["fallback_used"] = True
    salida["parsed"] = dict(pedido)

    if pedido["needs_clarification"]:
        salida["needs_clarification"] = True
        return terminar()

    atraso = bool(caso.get("simulate_delay", False))
    lead_time = int(caso.get("lead_time_semanas", LEAD_TIME_ATRASO if atraso else LEAD_TIME_NORMAL))
    decision = distributor.decidir_compra(
        mensaje, pedido["quantity"], lead_time, estado, base,
        float(caso.get("desviacion_demanda", 0)),
    )
    salida["tokens"] += decision["ajuste"]["tokens"]
    salida["fallback_used"] |= decision["ajuste"]["fallback"]
    salida["parsed"].update(
        demanda_usada=decision["ajuste"]["demanda_semanal"],
        lead_time_usado=decision["ajuste"]["lead_time_semanas"],
    )
    calculo = decision["calculo"]
    if "error" in calculo:
        salida.update(needs_clarification=True, fallback_used=True)
        salida["parsed"]["error"] = calculo["error"]
        return terminar()
    salida["quantity"] = calculo["cantidad_recomendada"]
    salida["parsed"]["politica_estatica"] = calculo["politica_estatica"]
    salida["parsed"]["demanda_planificada"] = calculo["demanda_planificada"]

    if salida["quantity"] > 0:
        try:
            fabrica = gcp.llamar("POST", "/factory/produce", "OrchestratorAgent", repetible=True,
                                 json={"week": estado["week"], "sku": sku, "simulate_delay": atraso,
                                       "requested_qty": min(salida["quantity"], 10000)})
            salida["tokens"] += fabrica.get("usage", {}).get("total_tokens", 0)
            salida["parsed"].update(confirmed_qty=fabrica["confirmed_qty"],
                                    factory_status=fabrica["status"])
            distributor.comprar(api, fabrica["confirmed_qty"], fabrica["lead_time_weeks"], sku)
        except ErrorDeServicio as e:
            salida["fallback_used"] = True
            salida["parsed"]["error"] = str(e)
    return terminar()
