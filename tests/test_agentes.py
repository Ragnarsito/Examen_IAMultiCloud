"""Pruebas sin modelos ni red: los servicios se simulan en memoria."""
import json
import os
import unittest
from unittest import mock

import httpx

from agentes import analytics, clientes, llm
from agentes.decidir import decidir
from agentes.orchestrator import ronda
from tools.inventario import calcular_pedido, demanda_planificada


def privada(llamadas):
    def manejar(req):
        llamadas.append((req.method, req.url.path))
        if req.url.path == "/state":
            return httpx.Response(200, json={
                "week": 1, "sku": "HEL-CONGELADOS", "last_demand": 30,
                "distributor": {"stock": 80, "backlog": 0}, "orders_in_transit": []})
        return httpx.Response(200, json={"status": "ok"})
    return httpx.MockTransport(manejar)


def gcp(cuerpos, aclarar=False, caido=False):
    def manejar(req):
        cuerpos.append(json.loads(req.content))
        if caido:
            return httpx.Response(503)
        if req.url.path == "/market/interpret":
            return httpx.Response(200, json={"parsed_order": {
                "quantity": 90, "demand_multiplier": 3.0, "urgency": "alta",
                "needs_clarification": aclarar}, "usage": {"total_tokens": 10}})
        return httpx.Response(200, json={
            "confirmed_qty": 190, "lead_time_weeks": 2, "status": "CONFIRMED"})
    return httpx.MockTransport(manejar)


@mock.patch.object(llm, "azure_configurado", lambda: False)
@mock.patch.object(clientes, "ESPERA_BASE", 0)
class TestDecidir(unittest.TestCase):
    CASO = {"mensaje": "mandame el triple", "estado": {"stock": 80}}

    def test_cantidad_sale_de_la_tool(self):
        r = decidir(self.CASO, privada([]), gcp([]))
        esperado = calcular_pedido(demanda_planificada(90, 30), 0, 2, 80, 0, 0)["cantidad_recomendada"]
        self.assertEqual(r["quantity"], esperado)
        self.assertEqual(r["tokens"], 10)
        self.assertTrue(r["fallback_used"])  # sin Azure queda marcado

    def test_aclaracion_no_compra(self):
        llamadas = []
        r = decidir(self.CASO, privada(llamadas), gcp([], aclarar=True))
        self.assertTrue(r["needs_clarification"])
        self.assertEqual(r["quantity"], 0)
        self.assertNotIn(("POST", "/order"), llamadas)

    def test_gcp_caido_usa_demanda_normal_y_reintenta(self):
        r = decidir(self.CASO, privada([]), gcp([], caido=True))
        self.assertTrue(r["fallback_used"])
        self.assertEqual(r["quantity"], calcular_pedido(30, 0, 2, 80, 0, 0)["cantidad_recomendada"])
        mercado = [c for c in r["api_calls"] if c["path"] == "/market/interpret"]
        self.assertEqual(mercado[0]["attempts"], 3)

    def test_gcp_no_recibe_inventario_ni_costos(self):
        cuerpos = []
        decidir(self.CASO, privada([]), gcp(cuerpos))
        permitidos = {"week", "message", "base_demand", "sku", "requested_qty", "simulate_delay"}
        for cuerpo in cuerpos:
            self.assertLessEqual(set(cuerpo), permitidos)

    def test_mensaje_vacio(self):
        self.assertTrue(decidir({"mensaje": " "}, privada([]), gcp([]))["needs_clarification"])

    def test_ronda_completa(self):
        llamadas = []
        r = ronda("mandame el triple", transporte_privado=privada(llamadas), transporte_gcp=gcp([]))
        self.assertIn(("POST", "/dispatch"), llamadas)
        self.assertIn("compra", r)


class TestReintentos(unittest.TestCase):
    def test_escritura_no_se_repite(self):
        veces = []

        def manejar(req):
            veces.append(1)
            raise httpx.ReadTimeout("lento")

        api = clientes.api_privada([], httpx.MockTransport(manejar))
        with self.assertRaises(clientes.ErrorDeServicio):
            api.llamar("POST", "/order", "x", repetible=False, json={})
        self.assertEqual(len(veces), 1)


class TestAjusteAzure(unittest.TestCase):
    def test_ajuste_del_modelo_queda_acotado(self):
        respuesta = '{"demanda_semanal": 9999, "lead_time_semanas": 1, "razon": "x"}'
        with mock.patch.object(llm, "preguntar", return_value=(respuesta, 5)):
            r = analytics.ajustar("hola", 100, 2)
        self.assertEqual((r["demanda_semanal"], r["lead_time_semanas"]), (150, 2))


if __name__ == "__main__":
    unittest.main()
