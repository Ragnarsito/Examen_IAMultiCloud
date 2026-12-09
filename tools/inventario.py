"""Tool determinista de reposicion (politica base-stock, revision semanal)."""
import math


def calcular_pedido(
    demanda_semanal: float,
    desviacion_demanda: float,
    lead_time_semanas: int,
    stock_disponible: int,
    en_transito: int,
    backlog: int,
    z: float = 1.65,
) -> dict:
    """Calcula la cantidad recomendada a pedir a fabrica.

    Args:
        demanda_semanal: demanda esperada por semana, en unidades.
        desviacion_demanda: desviacion estandar de la demanda semanal.
        lead_time_semanas: semanas que tarda en llegar un pedido.
        stock_disponible: unidades en bodega.
        en_transito: unidades pedidas que aun no llegan.
        backlog: unidades adeudadas a clientes.
        z: factor de nivel de servicio (1.65 es aprox. 95%).
    """
    valores = (demanda_semanal, desviacion_demanda, lead_time_semanas,
               stock_disponible, en_transito, backlog, z)
    if any(v < 0 for v in valores):
        return {"error": "Los parametros no pueden ser negativos."}

    periodo = lead_time_semanas + 1  # lead time + 1 semana de revision
    stock_seguridad = z * desviacion_demanda * math.sqrt(periodo)
    nivel_objetivo = demanda_semanal * periodo + stock_seguridad
    posicion = stock_disponible + en_transito - backlog

    return {
        "cantidad_recomendada": max(0, math.ceil(nivel_objetivo - posicion)),
        "stock_seguridad": round(stock_seguridad, 2),
        "nivel_objetivo": round(nivel_objetivo, 2),
        "posicion_inventario": posicion,
    }
