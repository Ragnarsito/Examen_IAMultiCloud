"""DistributorAgent (nivel 2): lee el estado, despacha y decide la compra."""
from agentes import analytics, llm
from agentes.clientes import Cliente
from tools.inventario import demanda_planificada

AGENTE = "DistributorAgent"
INSTRUCCION = """Eres DistributorAgent de una distribuidora de congelados. Te entregan una
decision ya calculada. Explicala en dos frases simples en espanol. No cambies cifras
y habla de "cantidad recomendada", nunca de cantidad optima.
La posicion de inventario no es la bodega: incluye lo que viene en camino y resta
lo que se debe a clientes. La cantidad recomendada es objetivo menos posicion (minimo 0)."""


def leer_estado(api: Cliente) -> dict:
    estado = api.llamar("GET", "/state", AGENTE, repetible=True)
    return {
        "week": estado["week"],
        "sku": estado["sku"],
        "stock": estado["distributor"]["stock"],
        "backlog": estado["distributor"]["backlog"],
        "en_transito": sum(o["dispatched_qty"] for o in estado["orders_in_transit"]),
        "last_demand": estado["last_demand"],
    }


def registrar_y_despachar(api: Cliente, cantidad: int, sku: str) -> dict:
    """Anota el pedido del minorista y despacha todo lo que alcance el stock."""
    if cantidad > 0:
        api.llamar("POST", "/order", AGENTE, repetible=False, json={
            "from_tier": "MINORISTA", "to_tier": "DISTRIBUIDOR",
            "sku": sku, "quantity": cantidad,
        })
    return api.llamar("POST", "/dispatch", AGENTE, repetible=False, json={"sku": sku})


def comprar(api: Cliente, cantidad: int, lead_time: int, sku: str) -> dict:
    return api.llamar("POST", "/order", AGENTE, repetible=False, json={
        "from_tier": "DISTRIBUIDOR", "to_tier": "FABRICA", "sku": sku,
        "quantity": cantidad, "lead_time_weeks": lead_time, "notes": "Confirmado por fabrica",
    })


def decidir_compra(mensaje: str, demanda: float, lead_time: int, estado: dict,
                   demanda_base: int, desviacion: float = 0.0) -> dict:
    ajuste = analytics.ajustar(mensaje, demanda, lead_time)
    plan = demanda_planificada(ajuste["demanda_semanal"], demanda_base)
    calculo = analytics.recomendar(
        plan, desviacion, ajuste["lead_time_semanas"],
        estado["stock"], estado["en_transito"], estado["backlog"], demanda_base,
    )
    calculo["demanda_planificada"] = round(plan, 2)
    return {"ajuste": ajuste, "calculo": calculo}


def datos_para_explicar(calculo: dict) -> dict:
    """Solo las cifras necesarias y con nombres sin ambiguedad para el modelo."""
    return {
        "nivel_objetivo": calculo["nivel_objetivo"],
        "posicion_de_inventario": calculo["posicion_inventario"],
        "cantidad_recomendada": calculo["cantidad_recomendada"],
    }


def explicar(decision: dict) -> tuple[str, int, bool]:
    """Devuelve (explicacion, tokens, fallback)."""
    try:
        texto, tokens = llm.preguntar(AGENTE, INSTRUCCION, str(datos_para_explicar(decision["calculo"])))
        return texto.strip(), tokens, False
    except llm.ModeloNoDisponible:
        c = decision["calculo"]
        return (f"Cantidad recomendada: {c['cantidad_recomendada']} "
                f"(objetivo {c['nivel_objetivo']}, posicion {c['posicion_inventario']}).", 0, True)
