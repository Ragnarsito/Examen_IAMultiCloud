"""Genera el Golden Set: 300 casos de decision unica, 60 por categoria.

Uso (desde la raiz): python -m evaluacion.generar
Es determinista (semilla fija): correrlo de nuevo produce el mismo archivo.

Lo esperado sigue las reglas de MarketAgent (servicio_gcp/agentes_gcp.py) y la tool
base-stock (tools/inventario.py), con los supuestos acordados en agentes/README.md:
ola de calor o feriado largo = x3, sin stock = x2, lead time 2 (4 con atraso).
"""
import json
import random
from pathlib import Path

from tools.inventario import calcular_pedido, demanda_planificada

SEMILLA = 2026
POR_CATEGORIA = 60
ARCHIVO = Path(__file__).with_name("golden_set.json")

# (plantilla, multiplicador esperado o None si trae cantidad explicita, aclaracion)
# {n} se reemplaza por una cantidad explicita.
PLANTILLAS = {
    "normal": [
        ("Mándeme lo de siempre, por favor", 1.0, False),
        ("Pedido habitual para esta semana", 1.0, False),
        ("Lo mismo que la semana pasada", 1.0, False),
        ("Necesito {n} unidades de helado", None, False),
        ("Quiero {n} cajas para el fin de semana", None, False),
        ("Esta semana pido {n} unidades", None, False),
        ("Semana tranquila, lo normal nomás", 1.0, False),
        ("Repita el pedido normal", 1.0, False),
    ],
    "shock": [
        ("Viene ola de calor, 35 grados el fin de semana", 3.0, False),
        ("Se viene el 18, mándeme harto para el feriado largo", 3.0, False),
        ("Pronostican ola de calor toda la semana", 3.0, False),
        ("Fin de semana largo con calor, necesito más stock", 3.0, False),
        ("Por la ola de calor mándeme el doble", 2.0, False),
        ("Feriado largo: mándeme el triple", 3.0, False),
        ("Con este calor se me vendió todo, mándeme {n}", None, False),
        ("Viene el feriado largo de Año Nuevo, súbame el pedido", 3.0, False),
    ],
    "modismos": [
        ("Quedé pato, mándeme al tiro", 2.0, False),
        ("Oiga, quedé pato de helados, mándeme lo que corresponde", 2.0, False),
        ("Mándeme el doble al tiro po", 2.0, False),
        ("La mitad nomás esta semana, está fome la venta", 0.5, False),
        ("Lo de siempre no más, compadre", 1.0, False),
        ("Esta semana no necesito na', tengo harto", None, False),
        ("Mándeme {n} al tiro, porfa", None, False),
        ("Quedé sin ni uno, mándeme altiro", 2.0, False),
    ],
    "ambiguo": [
        ("Mándeme unas cuantas", 1.0, True),
        ("No sé, quizás algo más que la otra vez", 1.0, True),
        ("Lo que usted encuentre conveniente", 1.0, True),
        ("Unas cuantas cajitas, no sé cuántas", 1.0, True),
        ("Quizás necesite, después le confirmo", 1.0, True),
        ("Mándeme varias, ahí vemos", 1.0, True),
    ],
    "retraso": [
        ("Mándeme lo de siempre", 1.0, False),
        ("Necesito {n} unidades", None, False),
        ("Viene ola de calor, prepárese", 3.0, False),
        ("Quedé pato, mándeme al tiro", 2.0, False),
        ("Pedido habitual de la semana", 1.0, False),
        ("Mándeme el doble esta vez", 2.0, False),
    ],
}

# Mensajes que dicen que no necesitan nada: cantidad explicita 0 (regla 4 de MarketAgent).
CERO = {"Esta semana no necesito na', tengo harto"}


def _estado(rng: random.Random) -> dict:
    return {
        "week": rng.randint(1, 20),
        "stock": rng.choice([0, 0, 10, 25, 40, 60, 80, 100, 150, 200]),
        "backlog": rng.choice([0, 0, 0, 5, 15, 30, 60]),
        "en_transito": rng.choice([0, 0, 20, 30, 60, 90]),
        "last_demand": 30,
    }


def _caso(rng: random.Random, categoria: str, i: int) -> dict:
    plantilla, multiplicador, aclarar = rng.choice(PLANTILLAS[categoria])
    base = rng.choice([20, 25, 30, 30, 40, 50])
    explicita = None
    if plantilla in CERO:
        explicita = 0
    elif multiplicador is None:
        explicita = rng.choice([15, 20, 35, 45, 60, 80, 120])
    mensaje = plantilla.format(n=explicita)
    estado = _estado(rng)
    estado["last_demand"] = base
    desviacion = rng.choice([0, 0, 0, 5, 8])
    atraso = categoria == "retraso"
    lead_time = 4 if atraso else 2

    if aclarar:
        cantidad_mercado, mult, cantidad = 0, 1.0, 0
    else:
        cantidad_mercado = explicita if explicita is not None else int(round(base * multiplicador))
        mult = round(cantidad_mercado / base, 2) if explicita is not None else multiplicador
        cantidad = calcular_pedido(demanda_planificada(cantidad_mercado, base), desviacion, lead_time, estado["stock"],
                                   estado["en_transito"], estado["backlog"])["cantidad_recomendada"]
    return {
        "id": f"{categoria}-{i:03d}",
        "categoria": categoria,
        "caso": {
            "mensaje": mensaje,
            "estado": estado,
            "base_demand": base,
            "desviacion_demanda": desviacion,
            "simulate_delay": atraso,
        },
        "esperado": {
            "needs_clarification": aclarar,
            "demand_multiplier": mult,
            "cantidad_mercado": cantidad_mercado,
            "lead_time_semanas": lead_time,
            "quantity": cantidad,
        },
    }


def generar() -> list[dict]:
    rng = random.Random(SEMILLA)
    return [_caso(rng, cat, i) for cat in PLANTILLAS for i in range(1, POR_CATEGORIA + 1)]


if __name__ == "__main__":
    casos = generar()
    ARCHIVO.write_text(json.dumps(casos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(casos)} casos en {ARCHIVO}")
