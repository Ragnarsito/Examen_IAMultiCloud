import unittest

from tools.inventario import calcular_pedido


class TestCalcularPedido(unittest.TestCase):
    def test_sin_variabilidad(self):
        r = calcular_pedido(100, 0, 2, 80, 50, 0)
        self.assertEqual(r["cantidad_recomendada"], 170)  # 300 - 130

    def test_backlog_aumenta_pedido(self):
        r = calcular_pedido(100, 0, 2, 80, 50, 20)
        self.assertEqual(r["cantidad_recomendada"], 190)

    def test_sobrestock_no_pide(self):
        r = calcular_pedido(10, 0, 2, 500, 0, 0)
        self.assertEqual(r["cantidad_recomendada"], 0)

    def test_negativo_es_error(self):
        self.assertIn("error", calcular_pedido(-1, 0, 2, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
