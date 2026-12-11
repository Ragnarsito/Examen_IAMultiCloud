import unittest

from dashboard.comparacion import razon_latigo, simular_estatica

INICIO = {"semana": 1, "stock": 100, "backlog": 0, "costo": 0, "en_transito": []}


def ronda(demanda, lead_time=2):
    return {"demanda": demanda, "lead_time": lead_time, "despacha": True, "pide": True}


class TestSimularEstatica(unittest.TestCase):
    def test_reglas_de_la_api(self):
        # S1: despacha 30, quedan 70. S2: pide 90, hay 70 -> backlog 20; llega el pedido de S1 (30).
        semanas = [ronda(30), ronda(90)]
        self.assertEqual(simular_estatica(INICIO, semanas, 30), 70 + (30 + 20 * 3))

    def test_respeta_lo_que_ya_venia_en_camino(self):
        inicio = dict(INICIO, stock=0, en_transito=[(2, 50)])
        self.assertEqual(simular_estatica(inicio, [ronda(0)], 30), 50)

    def test_avanzar_sin_ronda_no_despacha_ni_pide(self):
        inicio = dict(INICIO, backlog=10)
        sin_ronda = {"demanda": 0, "lead_time": 2, "despacha": False, "pide": False}
        self.assertEqual(simular_estatica(inicio, [sin_ronda], 30), 100 + 10 * 3)


class TestRazonLatigo(unittest.TestCase):
    def test_amplificacion(self):
        self.assertAlmostEqual(razon_latigo([30, 60, 30], [0, 120, 0]), 16.0)

    def test_pocos_datos_o_demanda_plana(self):
        self.assertIsNone(razon_latigo([30, 60], [30, 60]))
        self.assertIsNone(razon_latigo([30, 30, 30], [10, 50, 20]))
