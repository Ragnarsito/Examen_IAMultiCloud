"""OrchestratorAgent (nivel 1): dirige una semana completa de la cadena.

El orden de los pasos es fijo en Python (predecible y con trazas). El modelo de
Azure solo resume la ronda; no decide cifras ni a quien llamar.

Uso: python -m agentes.orchestrator "mandame el doble" [--atraso] [--avanzar]
"""
import argparse
import json
import os

from agentes import distributor, llm
from agentes.clientes import ErrorDeServicio, api_privada, servicio_gcp

AGENTE = "OrchestratorAgent"
INSTRUCCION = """Eres OrchestratorAgent. Resume en dos frases en espanol lo que paso en
esta semana de la cadena de suministro, usando solo los datos entregados.
La posicion de inventario no es la bodega: incluye lo que viene en camino."""


def ronda(mensaje: str, atraso: bool = False, avanzar: bool = False,
          transporte_privado=None, transporte_gcp=None) -> dict:
    llamadas: list = []
    api = api_privada(llamadas, transporte_privado)
    gcp = servicio_gcp(llamadas, transporte_gcp)
    base = max(1, int(os.getenv("CHAINTWIN_BASE_DEMAND", "30")))
    traza = {"mensaje": mensaje, "fallbacks": [], "api_calls": llamadas}

    try:
        estado = distributor.leer_estado(api)
        traza["semana"] = estado["week"]

        try:
            mercado = gcp.llamar("POST", "/market/interpret", AGENTE, repetible=True,
                                 json={"week": estado["week"], "message": mensaje,
                                       "base_demand": base, "sku": estado["sku"]})
            pedido = mercado["parsed_order"]
        except ErrorDeServicio:
            pedido = None
            traza["fallbacks"].append("market")
        traza["pedido_minorista"] = pedido

        if pedido and pedido["needs_clarification"]:
            traza["resultado"] = "Se necesita aclarar el pedido; no se hizo ningun cambio."
            return traza

        # Sin MarketAgent no se inventa un pedido del minorista: solo se repone.
        if pedido:
            traza["despacho"] = distributor.registrar_y_despachar(
                api, pedido["quantity"], estado["sku"])
            estado = distributor.leer_estado(api)

        decision = distributor.decidir_compra(
            mensaje, pedido["quantity"] if pedido else base, 4 if atraso else 2, estado, base)
        traza["decision"] = decision
        if decision["ajuste"]["fallback"]:
            traza["fallbacks"].append("analytics")
        cantidad = decision["calculo"]["cantidad_recomendada"]

        if cantidad > 0:
            try:
                fabrica = gcp.llamar("POST", "/factory/produce", AGENTE, repetible=True,
                                     json={"week": estado["week"], "sku": estado["sku"],
                                           "requested_qty": min(cantidad, 10000),
                                           "simulate_delay": atraso})
                traza["fabrica"] = fabrica
                traza["compra"] = distributor.comprar(
                    api, fabrica["confirmed_qty"], fabrica["lead_time_weeks"], estado["sku"])
            except ErrorDeServicio as e:
                traza["fallbacks"].append("factory")
                traza["error"] = str(e)

        traza["explicacion"], _, sin_modelo = distributor.explicar(decision)
        if sin_modelo:
            traza["fallbacks"].append("distributor")

        if avanzar:
            traza["avance"] = api.llamar("POST", "/step", AGENTE, repetible=False)
    except ErrorDeServicio as e:
        traza["error"] = str(e)
        traza["resultado"] = "Ronda interrumpida: revisar el estado antes de repetir."
        return traza

    try:
        fabrica = traza.get("fabrica", {})
        resumen = {
            "semana": traza["semana"],
            "pedido_del_minorista": traza["pedido_minorista"],
            "despacho_al_minorista": traza.get("despacho"),
            "compra_a_fabrica": distributor.datos_para_explicar(decision["calculo"]),
            "respuesta_de_fabrica": {k: fabrica.get(k) for k in
                                     ("confirmed_qty", "lead_time_weeks", "status")},
        }
        traza["resultado"] = llm.preguntar(AGENTE, INSTRUCCION, json.dumps(resumen))[0].strip()
    except llm.ModeloNoDisponible:
        traza["fallbacks"].append("orchestrator")
        traza["resultado"] = traza["explicacion"]
    return traza


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Ejecuta una semana de ChainTwin")
    p.add_argument("mensaje")
    p.add_argument("--atraso", action="store_true", help="la fabrica se atrasa")
    p.add_argument("--avanzar", action="store_true", help="pasa a la semana siguiente")
    a = p.parse_args()
    print(json.dumps(ronda(a.mensaje, a.atraso, a.avanzar), indent=2, ensure_ascii=False))
