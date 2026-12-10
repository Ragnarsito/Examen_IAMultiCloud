"""Los 3 criterios por ejecucion y el resumen para el dashboard y el pitch.

Uso para recalcular el resumen sin volver a correr: python -m evaluacion.metricas
"""
import json
import math
import os
from collections import defaultdict
from pathlib import Path

RESULTADOS = Path(__file__).with_name("resultados")
TOLERANCIA_UNIDADES = 2
TOLERANCIA_RELATIVA = 0.05
# Supuesto para estimar costo; ajustar con el precio real del modelo usado.
PRECIO_USD_1M_TOKENS = float(os.getenv("CHAINTWIN_PRECIO_USD_1M_TOKENS", "0.50"))

CAMPOS = {"sku": str, "quantity": int, "needs_clarification": bool, "fallback_used": bool,
          "parsed": dict, "api_calls": list, "latency_ms": (int, float), "tokens": int}


def mercado_fallo(salida: dict) -> bool:
    """decidir marca fallback_used tambien cuando falta Azure; aqui solo importa Gemini."""
    for c in salida.get("api_calls", []):
        if c.get("path") == "/market/interpret":
            return bool(c.get("error")) or c.get("status") != 200
    return True  # nunca se llamo a MarketAgent


def criterio_interpretacion(esperado: dict, salida: dict) -> bool:
    if esperado["needs_clarification"]:
        return salida.get("needs_clarification") is True and not mercado_fallo(salida)
    if salida.get("needs_clarification") or mercado_fallo(salida):
        return False
    p = salida.get("parsed", {})
    return (p.get("quantity") == esperado["cantidad_mercado"]
            or abs(float(p.get("demand_multiplier", -1)) - esperado["demand_multiplier"]) <= 0.05)


def criterio_calculo(esperado: dict, salida: dict) -> bool:
    if esperado["needs_clarification"]:
        return salida.get("quantity") == 0  # no se compra sin aclarar
    q, objetivo = salida.get("quantity"), esperado["quantity"]
    if not isinstance(q, int):
        return False
    return abs(q - objetivo) <= max(TOLERANCIA_UNIDADES, TOLERANCIA_RELATIVA * objetivo)


def criterio_estructura(salida: dict) -> bool:
    for campo, tipo in CAMPOS.items():
        valor = salida.get(campo)
        if not isinstance(valor, tipo) or (tipo is int and isinstance(valor, bool)):
            return False
    if salida["quantity"] < 0 or "error" in salida["parsed"]:
        return False
    if not salida["needs_clarification"]:
        p = salida["parsed"]
        return (isinstance(p.get("quantity"), int)
                and isinstance(p.get("demand_multiplier"), (int, float))
                and p.get("urgency") in ("normal", "alta", "ambigua"))
    return True


def evaluar(item: dict, salida: dict) -> dict:
    e = item["esperado"]
    criterios = {
        "interpretacion": criterio_interpretacion(e, salida),
        "calculo": criterio_calculo(e, salida),
        "estructura": criterio_estructura(salida),
    }
    criterios["todos"] = all(criterios.values())
    return criterios


def _p95(valores: list) -> float:
    if not valores:
        return 0.0
    orden = sorted(valores)
    return orden[min(len(orden) - 1, math.ceil(0.95 * len(orden)) - 1)]


def _pct(n: int, total: int) -> float:
    return round(100 * n / total, 1) if total else 0.0


def resumir(ejecuciones: list[dict]) -> dict:
    claves = ("interpretacion", "calculo", "estructura", "todos")
    por_cat: dict = defaultdict(lambda: defaultdict(int))
    for ej in ejecuciones:
        c = por_cat[ej["categoria"]]
        c["n"] += 1
        for k in claves:
            c[k] += ej["criterios"][k]
    latencias = [ej["salida"].get("latency_ms", 0) for ej in ejecuciones]
    tokens = sum(ej["salida"].get("tokens", 0) for ej in ejecuciones)
    total = len(ejecuciones)
    por_corrida = defaultdict(lambda: [0, 0])
    for ej in ejecuciones:
        por_corrida[ej["corrida"]][0] += 1
        por_corrida[ej["corrida"]][1] += ej["criterios"]["todos"]
    return {
        "ejecuciones": total,
        "casos": len({ej["id"] for ej in ejecuciones}),
        "corridas": sorted(por_corrida),
        "acierto_pct": {k: _pct(sum(ej["criterios"][k] for ej in ejecuciones), total) for k in claves},
        "por_categoria": {cat: {"n": c["n"], **{k: _pct(c[k], c["n"]) for k in claves}}
                          for cat, c in sorted(por_cat.items())},
        "por_corrida_todos_pct": {str(r): _pct(ok, n) for r, (n, ok) in sorted(por_corrida.items())},
        "latencia_ms": {"promedio": round(sum(latencias) / total, 1) if total else 0.0,
                        "p95": round(_p95(latencias), 1)},
        "fallo_mercado_pct": _pct(sum(mercado_fallo(ej["salida"]) for ej in ejecuciones), total),
        "fallback_pct": _pct(sum(bool(ej["salida"].get("fallback_used")) for ej in ejecuciones), total),
        "tokens_total": tokens,
        "costo_estimado_usd": round(tokens / 1_000_000 * PRECIO_USD_1M_TOKENS, 4),
        "supuesto_precio_usd_1m_tokens": PRECIO_USD_1M_TOKENS,
    }


def leer_ejecuciones(archivo: Path) -> list[dict]:
    if not archivo.exists():
        return []
    return [json.loads(l) for l in archivo.read_text(encoding="utf-8").splitlines() if l.strip()]


if __name__ == "__main__":
    ejecuciones = leer_ejecuciones(RESULTADOS / "ejecuciones.jsonl")
    resumen = resumir(ejecuciones)
    (RESULTADOS / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False, indent=2))
