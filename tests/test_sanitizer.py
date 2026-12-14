import unittest
from pathlib import Path

from app.sanitizer import html_to_text, parse_report, report_to_text

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return (FIXTURES / name).read_text("utf-8")


class FacturaTest(unittest.TestCase):
    def setUp(self):
        self.report = parse_report(load("invoice.html"))
        self.fields = {f["label"]: f for f in self.report["fields"]}
        self.tables = {t["kind"]: t for t in self.report["tables"]}

    def test_detecta(self):
        self.assertEqual(self.report["title"], "Ventamonedas")
        self.assertEqual(self.report["report"], "Factura de venta segun monedas")

    def test_campos(self):
        self.assertEqual(self.fields["Factura"]["value"], "1234567890.00XX")
        self.assertEqual(self.fields["Factura"]["note"], "habana")
        self.assertEqual(self.fields["Usuario"]["value"], "demo")
        self.assertIn("Miami", self.fields["Dirección"]["value"])

    def test_items(self):
        items = self.tables["items"]["rows"]
        self.assertEqual(len(items), 9)  # 8 items + fila de totales
        self.assertEqual(items[0][1], "PM-30-1011-BE")
        self.assertEqual(
            items[0][2], "MOTOR DE ELECTRO HYUNDAI TQ KIA PICANTO 2012-2014"
        )

    def test_cliente_y_monedas(self):
        self.assertEqual(self.tables["customer"]["rows"][0][0], "Eventual")
        self.assertEqual(self.tables["customer"]["rows"][0][-1], "149.5")
        self.assertEqual(self.tables["currency"]["rows"][0], ["0.0", "0.0", "149.5", "0.0"])

    def test_texto(self):
        text = report_to_text(self.report)
        self.assertIn("Factura de venta segun monedas", text)
        self.assertIn("Factura: 1234567890.00XX (habana)", text)
        self.assertIn("PM-30-1011-BE", text)

    def test_no_reporte(self):
        self.assertIsNone(parse_report("<html><body><p>hola</p></body></html>"))

    def test_html_a_texto_sin_estilos(self):
        text = html_to_text(load("invoice.html"))
        self.assertNotIn("stylesheet", text)
        self.assertIn("LEDEA", text)


class GastosTest(unittest.TestCase):
    def setUp(self):
        self.report = parse_report(load("gastos.html"))
        self.fields = {f["label"]: f for f in self.report["fields"]}

    def test_detecta(self):
        self.assertEqual(self.report["title"], "Gastoscup")
        self.assertEqual(self.report["report"], "Informe de gastos CUP")

    def test_origen_con_nota(self):
        self.assertEqual(self.fields["Origen"]["value"], "")
        self.assertEqual(self.fields["Origen"]["note"], "MIAMI")

    def test_tablas(self):
        self.assertTrue(self.report["tables"])
        data = self.report["tables"][-1]
        self.assertEqual(data["headers"][:5], ["No.", "Factura", "Fecha", "Descripcion", "Monto"])
        self.assertEqual(data["rows"][0][3], "PAGO DE LA CORRIENTE DE LA CASA")
        self.assertEqual(len(data["rows"][0]), len(data["headers"]))


if __name__ == "__main__":
    unittest.main()
