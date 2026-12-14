import unittest
from datetime import datetime
from pathlib import Path

from app.report_schema import build_schema, initial_payload, normalize_report
from app.sanitizer import parse_report

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 14, 10, 30, 0)
CODE = "1797258600.42JO"


def fixture(name):
    return parse_report((FIXTURES / name).read_text(encoding="utf-8"))


class GastosTest(unittest.TestCase):
    def setUp(self):
        self.report = fixture("gastos.html")
        self.schema = build_schema([self.report], "Gastoscup")

    def test_infiere_campos_y_tablas(self):
        labels = [f["label"] for f in self.schema["fields"]]
        self.assertEqual(labels, ["Dirección", "Telefono", "Reporte", "Fecha Actual",
                                  "Fecha Factura", "Origen", "Usuario"])
        self.assertEqual(self.schema["tables"][1]["headers"][:5],
                         ["No.", "Factura", "Fecha", "Descripcion", "Monto"])
        self.assertEqual(self.schema["tables"][1]["columns"][5]["hidden"], True)

    def test_calcula_gasto_y_caja(self):
        payload = initial_payload(self.schema, CODE, NOW)
        summary = payload["tables"][0]["rows"][0]
        summary[0] = "0.0"
        summary[1] = "1000.0"
        report = normalize_report(self.schema, payload, CODE, NOW)
        row = report["tables"][0]["rows"][0]
        self.assertEqual(row[0], "0.0")
        self.assertEqual(row[2], "580.0")
        self.assertEqual(row[3], "420.0")

    def test_autocompleta_movimiento(self):
        payload = initial_payload(self.schema, CODE, NOW)
        report = normalize_report(self.schema, payload, CODE, NOW)
        row = report["tables"][1]["rows"][0]
        self.assertEqual(row[0], "1")
        self.assertEqual(row[1], CODE)
        self.assertEqual(row[2], "14/12/2026")
        self.assertEqual(row[5], "0")
        self.assertEqual(row[6], "miami")

    def test_origen_con_nota(self):
        payload = initial_payload(self.schema, CODE, NOW)
        origen = next(f for f in payload["fields"] if f["label"] == "Origen")
        self.assertEqual((origen["value"], origen["note"]), ("", "MIAMI"))

    def test_fecha_movimiento_editable(self):
        payload = initial_payload(self.schema, CODE, NOW)
        self.assertEqual(len(payload["tables"][1]["rows"]), 1)
        payload["tables"][1]["rows"][0][2] = "2026-11-30"
        report = normalize_report(self.schema, payload, CODE, NOW)
        self.assertEqual(report["tables"][1]["rows"][0][2], "30/11/2026")


class FacturaTest(unittest.TestCase):
    def setUp(self):
        self.report = fixture("invoice.html")
        self.schema = build_schema([self.report], "Ventamonedas")

    def test_tabla_items_y_total(self):
        names = [c["name"] for c in self.schema["tables"][2]["columns"]]
        self.assertIn("Codigo", names)
        self.assertEqual(self.schema["tables"][2]["currency"], "USD")

        payload = initial_payload(self.schema, CODE, NOW, source=self.report)
        rows = payload["tables"][2]["rows"]
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0][0], "1")
        report = normalize_report(self.schema, payload, CODE, NOW)
        total = report["tables"][2]["rows"][-1]
        self.assertEqual(total[0], "Total:")
        self.assertEqual(total[3], "149.5")
        self.assertEqual(total[7], "149.5")

    def test_solo_un_detalle_de_ejemplo(self):
        payload = initial_payload(self.schema, CODE, NOW)
        self.assertEqual(len(payload["tables"][2]["rows"]), 1)
        self.assertEqual(payload["tables"][2]["currencies"], ["USD"])

    def test_reporte_editable_y_fechas_iso(self):
        payload = initial_payload(self.schema, CODE, NOW)
        for field in payload["fields"]:
            if field["label"] == "Reporte":
                field["value"] = "Factura de venta especial"
            elif field["label"] in ("Fecha Actual", "Fecha Factura"):
                field["value"] = "2026-12-01"
        report = normalize_report(self.schema, payload, CODE, NOW)
        reporte = next(f for f in report["fields"] if f["label"] == "Reporte")
        self.assertEqual(reporte["value"], "Factura de venta especial")
        fecha = next(f for f in report["fields"] if f["label"] == "Fecha Factura")
        self.assertTrue(fecha["value"].startswith("Tue 01-Dec-2026 "))

    def test_cliente_y_monedas_suman(self):
        payload = initial_payload(self.schema, CODE, NOW, source=self.report)
        report = normalize_report(self.schema, payload, CODE, NOW)
        self.assertEqual(report["tables"][0]["rows"][0][-1], "149.5")
        self.assertEqual(report["tables"][1]["rows"][0][2], "149.5")

    def test_cambia_moneda(self):
        payload = initial_payload(self.schema, CODE, NOW)
        table = payload["tables"][2]
        table["currencies"] = ["CUP"]
        headers = table["headers"]
        for c in ("CUP", "MLC", "USD", "EUR"):
            table["rows"][0][headers.index(c)] = ""
        report = normalize_report(self.schema, payload, CODE, NOW)
        first = report["tables"][2]["rows"][0]
        self.assertEqual(first[5], "35.0")
        self.assertEqual(first[7], "0.0")
        self.assertEqual(report["tables"][1]["rows"][0][0], "35.0")

    def test_edita_importe_moneda_a_mano(self):
        payload = initial_payload(self.schema, CODE, NOW, source=self.report)
        table = payload["tables"][2]
        headers = table["headers"]
        for row in table["rows"]:
            for c in ("CUP", "MLC", "USD", "EUR"):
                row[headers.index(c)] = "0.0"
        table["rows"][0][headers.index("USD")] = "200.5"
        report = normalize_report(self.schema, payload, CODE, NOW)
        self.assertEqual(report["tables"][2]["rows"][0][7], "200.5")
        total = report["tables"][2]["rows"][-1]
        self.assertEqual(total[7], "200.5")
        self.assertEqual(report["tables"][0]["rows"][0][-1], "200.5")
        self.assertEqual(report["tables"][1]["rows"][0][2], "200.5")


class CompraTest(unittest.TestCase):
    def test_calcula_imp_y_ganancia(self):
        report = {
            "title": "Compra",
            "report": "Factura de Inventario",
            "fields": [
                {"label": "Dirección", "value": "Calle 1", "note": ""},
                {"label": "Reporte", "value": "Factura de Inventario", "note": ""},
                {"label": "Factura", "value": "1.2JO", "note": "miami"},
                {"label": "Usuario", "value": "demo", "note": ""},
            ],
            "comment_title": "Comentario",
            "comment": "",
            "footer": ["ADA 2025"],
            "tables": [{
                "headers": ["Codigo", "Descripcion", "Precio", "Cant", "Imp",
                            "Costo", "Lbs", "Imp_Lbs", "Ganancia"],
                "kind": "items",
                "rows": [
                    ["A-1", "Filtro", "15.0", "2", "0.0", "5.0", "1.0", "2.0", "0.0"],
                ],
            }],
        }
        schema = build_schema([report], "Compra")
        payload = initial_payload(schema, CODE, NOW)
        result = normalize_report(schema, payload, CODE, NOW)
        row = result["tables"][0]["rows"][0]
        self.assertEqual(row[4], "30.0")
        self.assertEqual(row[8], "23.0")
        self.assertEqual(result["tables"][0]["rows"][-1][0], "Total:")


if __name__ == "__main__":
    unittest.main()
