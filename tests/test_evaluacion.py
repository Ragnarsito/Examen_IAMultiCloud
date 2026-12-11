import unittest
from collections import Counter

from evaluacion.generar import generar
from evaluacion.metricas import evaluar, resumir
from tools.inventario import calcular_pedido, demanda_planificada


def salida_ok(item, **cambios):
    e = item["esperado"]
    s = {"sku": "HEL-CONGELADOS", "quantity": e["quantity"],
         "needs_clarification": e["needs_clarification"], "fallback_used": True,
         "parsed": {"quantity": e["cantidad_mercado"], "demand_multiplier": e["demand_multiplier"],
                    "urgency": "normal", "needs_clarification": e["needs_clarification"]},
         "api_calls": [{"path": "/market/interpret", "status": 200, "error": ""}],
         "latency_ms": 1200.0, "tokens": 100}
    s.update(cambios)
    return s


class TestGoldenSet(unittest.TestCase):
    def setUp(self):
        self.casos = generar()

    def test_300_casos_60_por_categoria(self):
        self.assertEqual(len(self.casos), 300)
        self.assertEqual(set(Counter(c["categoria"] for c in self.casos).values()), {60})
        self.assertEqual(len({c["id"] for c in self.casos}), 300)

    def test_cantidad_esperada_sale_de_la_tool(self):
        for c in self.casos:
            e, k = c["esperado"], c["caso"]
            if e["needs_clarification"]:
                self.assertEqual(e["quantity"], 0)
                continue
            est = k["estado"]
            q = calcular_pedido(demanda_planificada(e["cantidad_mercado"], k["base_demand"]), k["desviacion_demanda"], e["lead_time_semanas"],
                                est["stock"], est["en_transito"], est["backlog"])["cantidad_recomendada"]
            self.assertEqual(e["quantity"], q, c["id"])


class TestCriterios(unittest.TestCase):
    def setUp(self):
        casos = generar()
        self.normal = next(c for c in casos if c["categoria"] == "shock" and c["esperado"]["quantity"] > 20)
        self.ambiguo = next(c for c in casos if c["categoria"] == "ambiguo")

    def test_salida_correcta_pasa_todo(self):
        self.assertTrue(evaluar(self.normal, salida_ok(self.normal))["todos"])
        self.assertTrue(evaluar(self.ambiguo, salida_ok(self.ambiguo))["todos"])

    def test_si_gemini_falla_la_interpretacion_no_cuenta(self):
        s = salida_ok(self.normal, api_calls=[{"path": "/market/interpret", "status": 503, "error": "HTTP 503"}])
        self.assertFalse(evaluar(self.normal, s)["interpretacion"])

    def test_tolerancia_del_calculo(self):
        q = self.normal["esperado"]["quantity"]
        self.assertTrue(evaluar(self.normal, salida_ok(self.normal, quantity=q + 2))["calculo"])
        self.assertFalse(evaluar(self.normal, salida_ok(self.normal, quantity=q + 50))["calculo"])

    def test_ambiguo_que_compra_falla(self):
        s = salida_ok(self.ambiguo, quantity=30, needs_clarification=False)
        r = evaluar(self.ambiguo, s)
        self.assertFalse(r["interpretacion"] or r["calculo"])

    def test_estructura_invalida(self):
        self.assertFalse(evaluar(self.normal, {"error_inesperado": "x"})["estructura"])

    def test_resumen(self):
        ej = [{"corrida": 1, "id": c["id"], "categoria": c["categoria"], "salida": salida_ok(c),
               "criterios": evaluar(c, salida_ok(c))} for c in (self.normal, self.ambiguo)]
        r = resumir(ej)
        self.assertEqual(r["acierto_pct"]["todos"], 100.0)
        self.assertEqual(r["latencia_ms"]["p95"], 1200.0)
        self.assertEqual(r["tokens_total"], 200)


if __name__ == "__main__":
    unittest.main()
