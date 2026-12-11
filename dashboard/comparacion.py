"""Efecto látigo: la misma demanda que vio la IA, atendida con la política estática.

La política estática pide siempre la demanda base. Para compararla se repiten las
reglas de la API privada (/dispatch y luego /step) sobre una bodega simulada que
parte del mismo estado que la real.
"""
from statistics import pvariance

COSTO_STOCK, COSTO_BACKLOG = 1, 3  # mismos valores que api/main.py


def inicio_desde_estado(e: dict) -> dict:
    d = e["distributor"]
    return {"semana": e["week"], "stock": d["stock"], "backlog": d["backlog"], "costo": d["total_cost"],
            "en_transito": [(o["arrival_week"], o["dispatched_qty"]) for o in e["orders_in_transit"]]}


def simular_estatica(inicio: dict, semanas: list[dict], cantidad: int) -> float:
    """Costo acumulado de pedir siempre `cantidad`.

    Cada semana: {"demanda", "lead_time", "despacha", "pide"}. Una semana avanzada sin
    ronda no despacha ni pide (la API solo hace /step); si el mercado falló, la ronda
    no registra pedido ni despacha, pero sí repone.
    """
    semana, stock, backlog = inicio["semana"], inicio["stock"], inicio["backlog"]
    transito, costo = list(inicio["en_transito"]), 0.0
    for s in semanas:
        if s["despacha"]:
            requerido = s["demanda"] + backlog
            despacho = min(stock, requerido)
            stock, backlog = stock - despacho, requerido - despacho
        if s["pide"]:
            transito.append((semana + s["lead_time"], cantidad))
        semana += 1
        stock += sum(u for llega, u in transito if llega <= semana)
        transito = [t for t in transito if t[0] > semana]
        costo += stock * COSTO_STOCK + backlog * COSTO_BACKLOG
    return costo


def razon_latigo(demanda: list[float], pedidos: list[float]) -> float | None:
    """Varianza de los pedidos a fábrica / varianza de la demanda. 1 = no amplifica."""
    if len(demanda) < 3 or pvariance(demanda) == 0:
        return None
    return pvariance(pedidos) / pvariance(demanda)
