"""Infiere la plantilla de un reporte contable a partir de correos reales.

La plantilla describe campos, tablas y columnas; el cálculo de columnas
derivadas (monedas, totales, caja, ganancia) se hace siempre en el servidor.
"""

import re
from datetime import date, datetime

from .sanitizer import CURRENCIES

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MAX_ROWS = 200
MAX_VALUE = 500
MAX_CELL = 1000
MAX_COMMENT = 4000
MAX_OPTIONS = 8
NUMERIC_HEADERS = {
    "Precio", "Cant", "Descuento", "Deuda", "M.Obra", "Miscelanea",
    "Impuesto", "Peso", "ImporteLbs", "Total", "Monto", "Imp", "Costo",
    "Lbs", "Imp_Lbs", "Ganancia", *CURRENCIES,
}
DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LEGACY_DT_RE = re.compile(r"^[A-Z][a-z]{2} \d{2}-[A-Z][a-z]{2}-\d{4} \d{2}:\d{2}:\d{2}$")
NUM_RE = re.compile(r"^(-?\d+(\.\d+)?|None)?$")


def fmt_legacy(dt) -> str:
    return (
        f"{WEEKDAYS[dt.weekday()]} {dt.day:02d}-{MONTHS[dt.month - 1]}-{dt.year} "
        f"{dt:%H:%M:%S}"
    )


def _parse_iso(value: str):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _field_legacy_date(value: str, now) -> str:
    """Acepta fecha ISO (input date), dd/mm/yyyy o formato legado y devuelve el legado."""
    text = _clean(value, 80)
    if ISO_DATE_RE.match(text):
        day = _parse_iso(text)
        if day:
            return fmt_legacy(datetime(day.year, day.month, day.day, now.hour, now.minute, now.second))
        return fmt_legacy(now)
    if LEGACY_DT_RE.match(text):
        return text
    if DATE_RE.match(text):
        dd, mm, yyyy = (int(x) for x in text.split("/"))
        try:
            return fmt_legacy(datetime(yyyy, mm, dd, now.hour, now.minute, now.second))
        except ValueError:
            return fmt_legacy(now)
    return fmt_legacy(now)


def _day_cell(value, now) -> str:
    """Celda de fecha de tabla: guarda dd/mm/yyyy, acepta input date ISO."""
    text = _clean(value)
    if DATE_RE.match(text):
        return text
    if ISO_DATE_RE.match(text):
        day = _parse_iso(text)
        if day:
            return day.strftime("%d/%m/%Y")
    return now.strftime("%d/%m/%Y")


def _row_currency(headers, row, default: str) -> str:
    if all(c in headers for c in CURRENCIES):
        for c in CURRENCIES:
            ci = headers.index(c)
            if ci < len(row) and _num(row[ci]) != 0:
                return c
    return default


def _clean(value, limit=MAX_VALUE) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _num(value) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _is_num(value) -> bool:
    text = _clean(value)
    return bool(text) and text != "None" and bool(NUM_RE.match(text))


def fmt_num(value: float) -> str:
    text = f"{round(value, 4):.4f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def _is_total_row(row) -> bool:
    return bool(row) and _clean(row[0]).lower().startswith("total")


def _distinct(values):
    seen = []
    for value in values:
        value = _clean(value, 200)
        if value and value not in seen:
            seen.append(value)
    return seen


def _table_is_multi(headers) -> bool:
    return "Descripcion" in headers or ("Codigo" in headers and "Cliente" not in headers)


def _column_kind(header: str, values, multi: bool) -> str:
    if header == "Fecha" and all(DATE_RE.match(_clean(v)) for v in values if _clean(v)):
        return "date"
    if header in NUMERIC_HEADERS or header.startswith(("Inicio ", "Ventas ", "Gasto ", "Caja ")):
        return "num"
    non_empty = [_clean(v) for v in values if _clean(v)]
    if non_empty and len(non_empty) >= min(3, len(values)) and all(_is_num(v) for v in non_empty):
        return "num"
    return "text"


def _build_table(samples, index):
    tables = [
        r["tables"][index] for r in samples
        if index < len(r.get("tables", [])) and r["tables"][index].get("rows")
    ]
    if not tables:
        return None
    latest = tables[0]
    headers = latest["headers"]
    kind = latest.get("kind", "data")
    multi = _table_is_multi(headers)
    data_rows = [
        row for t in tables for row in t["rows"] if not _is_total_row(row)
    ]
    columns, currency_options, currency = [], [], ""
    has_currency = kind == "items" and all(c in headers for c in CURRENCIES)
    for ci, header in enumerate(headers):
        values = [
            row[ci] for row in data_rows
            if ci < len(row) and not _is_total_row(row)
        ]
        ctype = _column_kind(header, values, multi)
        if header == "":
            ctype = "text"
        auto = None
        if header == "No.":
            auto = "no"
        elif header == "Factura":
            auto = "code"
        elif header == "Fecha" and ctype == "date":
            auto = "date"
        computed = False
        if kind == "customer" and header == "Total":
            computed = True
        elif header in ("Imp", "Ganancia") and "Ganancia" in headers:
            computed = True
        elif header.startswith(("Caja ", "Gasto ")) and any(
            h.startswith(("Inicio ", "Ventas ")) for h in headers
        ):
            computed = True
        columns.append({
            "name": header,
            "index": ci,
            "type": ctype,
            "auto": auto,
            "computed": computed,
            "is_currency": bool(has_currency and header in CURRENCIES),
            "hidden": header == "",
        })
    if has_currency:
        currency_options = list(CURRENCIES)
        for row in data_rows:
            for c in CURRENCIES:
                ci = headers.index(c)
                if ci < len(row) and _num(row[ci]) != 0:
                    currency = c
                    break
            if currency:
                break
    # Solo un detalle de ejemplo; el usuario agrega más filas en el formulario.
    defaults = [
        [row[ci] if ci < len(row) else "" for ci in range(len(headers))]
        for row in latest["rows"] if not _is_total_row(row)
    ][:1]
    return {
        "headers": headers,
        "kind": kind,
        "multi": multi,
        "columns": columns,
        "defaults": defaults,
        "currency_options": currency_options,
        "currency": currency,
    }


def build_schema(reports, title: str) -> dict:
    if not reports:
        raise ValueError(f"No hay correos de ejemplo para {title}.")
    latest = reports[0]
    fields = []
    for i, field in enumerate(latest["fields"]):
        label = field["label"]
        values, notes = [], []
        for r in reports:
            same = [f for f in r.get("fields", []) if f["label"].lower() == label.lower()]
            if same:
                values.append(same[0]["value"])
                notes.append(same[0]["note"])
        value_options = _distinct(values)
        note_options = _distinct(notes)
        if label.lower() in ("fecha actual", "fecha factura", "factura"):
            value_options = []
        if label.lower() == "reporte":
            value_options = []
            note_options = []
        if len(value_options) > MAX_OPTIONS or label.lower() == "dirección":
            value_options = []
        if len(note_options) > MAX_OPTIONS:
            note_options = []
        fields.append({
            "label": label,
            "value": field["value"],
            "note": field["note"],
            "options": value_options,
            "note_options": note_options,
        })
    tables = []
    for index, sample in enumerate(latest.get("tables", [])):
        table = _build_table(reports, index)
        if table is None:
            table = dict(sample, multi=False, columns=[], defaults=[], currency_options=[], currency="")
        tables.append(table)
    has_comment = any(r.get("comment_title") or r.get("comment") for r in reports)
    return {
        "title": title,
        "report": latest.get("report") or title,
        "fields": fields,
        "comment_title": latest.get("comment_title") or "Comentario",
        "has_comment": has_comment,
        "tables": tables,
        "footer": latest.get("footer") or ["ADA 2025", "LEDEA AUTO A/C PARTS GROUP CORP"],
    }


def _blank_row(table):
    row = []
    for col in table["columns"]:
        if col["auto"] == "no":
            row.append("1")
        elif col["type"] == "num":
            row.append("0.0")
        else:
            row.append("")
    return row


def initial_payload(schema: dict, code: str, now, source: dict | None = None) -> dict:
    fields = []
    source_fields = {
        f["label"].lower(): f for f in (source or {}).get("fields", [])
    }
    for f in schema["fields"]:
        label = f["label"].lower()
        value, note = f["value"], f["note"]
        src = source_fields.get(label)
        if src:
            value = src["value"]
            note = src["note"] or note
        if label == "factura":
            value = code
        elif label in ("fecha actual", "fecha factura"):
            value = fmt_legacy(now)
        fields.append({"label": f["label"], "value": value, "note": note})

    source_tables = (source or {}).get("tables", [])
    tables = []
    for ti, table in enumerate(schema["tables"]):
        headers = table["headers"]
        rows = table["defaults"]
        if (
            ti < len(source_tables)
            and source_tables[ti].get("headers") == headers
        ):
            rows = source_tables[ti].get("rows", [])
        rows = [
            list(row) + [""] * (len(headers) - len(row))
            for row in rows
            if not _is_total_row(row)
        ]
        if not table["multi"]:
            rows = rows[:1]
        if not rows:
            rows = [_blank_row(table)]
        for ri, row in enumerate(rows):
            for ci, col in enumerate(table["columns"]):
                if col["auto"] == "no":
                    row[ci] = str(ri + 1)
                elif col["auto"] == "code":
                    row[ci] = code
                elif col["auto"] == "date":
                    row[ci] = now.strftime("%d/%m/%Y")
        default_currency = table["currency"]
        if not default_currency and table["currency_options"]:
            default_currency = table["currency_options"][0]
        currencies = [
            _row_currency(headers, row, default_currency)
            for row in rows
        ] if table["currency_options"] else []
        tables.append({
            "headers": headers,
            "kind": table["kind"],
            "rows": rows,
            "currency": default_currency,
            "currencies": currencies,
        })
    return {
        "type": schema["title"],
        "code": code,
        "fields": fields,
        "comment_title": schema["comment_title"],
        "comment": (source or {}).get("comment", ""),
        "tables": tables,
    }


def _compute_tables(schema_tables, raw_tables, currency_code, now):
    tables = []
    for ti, spec in enumerate(schema_tables):
        columns = spec["columns"]
        ncols = len(columns)
        posted = raw_tables[ti] if ti < len(raw_tables) and isinstance(raw_tables[ti], dict) else {}
        raw_rows = posted.get("rows") if isinstance(posted.get("rows"), list) else []
        rows = []
        for raw in raw_rows[:MAX_ROWS]:
            if not isinstance(raw, (list, tuple)):
                continue
            cells = [_clean(cell, MAX_CELL) for cell in raw][:ncols]
            cells += [""] * (ncols - len(cells))
            if _is_total_row(cells):
                continue
            rows.append(cells)
        if not spec["multi"]:
            rows = rows[:1]
        if not rows:
            rows = [_blank_row(spec)]

        names = [col["name"] for col in columns]
        currency_options = spec.get("currency_options") or []
        currency = posted.get("currency") if posted.get("currency") in currency_options else spec.get("currency")
        if currency_options and not currency:
            currency = currency_options[0]
        posted_currencies = posted.get("currencies") if isinstance(posted.get("currencies"), list) else []
        row_currencies = []
        currency_indices = [ci for ci, name in enumerate(names) if name in CURRENCIES]
        for ri, row in enumerate(rows):
            row_currency = posted_currencies[ri] if ri < len(posted_currencies) else ""
            if row_currency not in currency_options:
                row_currency = currency
            row_currencies.append(row_currency)
            # Si el formulario no envió importes en monedas, se calculan solos.
            posted_currency = any(row[ci] != "" for ci in currency_indices)
            for ci, col in enumerate(columns):
                if col["auto"] == "no":
                    row[ci] = str(ri + 1)
                elif col["auto"] == "code":
                    row[ci] = currency_code
                elif col["auto"] == "date":
                    row[ci] = _day_cell(row[ci], now)
                elif col["type"] == "num" and not col["computed"] and not col["auto"]:
                    if col["name"].startswith("Inicio "):
                        row[ci] = row[ci] or "None"
                    else:
                        row[ci] = fmt_num(_num(row[ci]))
            if (
                "Precio" in names and "Cant" in names and currency_options
                and not posted_currency
            ):
                line = _num(row[names.index("Precio")]) * _num(row[names.index("Cant")])
                for ci, name in enumerate(names):
                    if name in CURRENCIES:
                        row[ci] = fmt_num(line if name == row_currency else 0.0)
        if "Imp" in names and "Ganancia" in names and "Costo" in names:
            pi, qi = names.index("Precio"), names.index("Cant")
            ii, ci_ = names.index("Imp"), names.index("Costo")
            gi = names.index("Ganancia")
            li = names.index("Imp_Lbs") if "Imp_Lbs" in names else None
            for row in rows:
                imp = _num(row[pi]) * _num(row[qi])
                imp_lbs = _num(row[li]) if li is not None else 0.0
                row[ii] = fmt_num(imp)
                row[gi] = fmt_num(imp - _num(row[ci_]) - imp_lbs)
        tables.append({"headers": spec["headers"], "rows": rows})

    # Tablas de resumen: Gasto = suma de Monto; Caja = Inicio + Ventas - Gasto
    gasto_total = 0.0
    for table in tables:
        names = [h for h in table["headers"]]
        if "Monto" in names and "Descripcion" in names:
            mi = names.index("Monto")
            gasto_total += sum(_num(row[mi]) for row in table["rows"])
    for table in tables:
        names = table["headers"]
        if not any(h.startswith("Caja ") for h in names):
            continue
        for row in table["rows"]:
            for ci, header in enumerate(names):
                if header.startswith("Gasto "):
                    row[ci] = fmt_num(gasto_total)
                elif header.startswith("Caja "):
                    cur = header.split(" ", 1)[1]
                    inicio = row[names.index(f"Inicio {cur}")] if f"Inicio {cur}" in names else "0"
                    ventas = row[names.index(f"Ventas {cur}")] if f"Ventas {cur}" in names else "0"
                    gasto = row[names.index(f"Gasto {cur}")] if f"Gasto {cur}" in names else "0"
                    row[ci] = fmt_num(_num(inicio) + _num(ventas) - _num(gasto))

    # Total de la tabla de cliente = suma de los importes por moneda de items
    line_total = 0.0
    currency_sums = {c: 0.0 for c in CURRENCIES}
    for table in tables:
        names = table["headers"]
        if "Precio" in names and "Cant" in names and any(c in names for c in CURRENCIES):
            for row in table["rows"]:
                for c in CURRENCIES:
                    if c in names:
                        currency_sums[c] += _num(row[names.index(c)])
    line_total = sum(currency_sums.values())
    for table in tables:
        names = table["headers"]
        if "Cliente" in names and "Total" in names:
            ti_ = names.index("Total")
            for row in table["rows"]:
                row[ti_] = fmt_num(line_total)
        if all(c in names for c in CURRENCIES) and "No." not in names and "Cliente" not in names:
            for row in table["rows"]:
                for c in CURRENCIES:
                    row[names.index(c)] = fmt_num(currency_sums[c])
    return tables


def _totals_row(spec, rows) -> list:
    headers = spec["headers"]
    columns = spec["columns"]
    has_currency = bool(spec.get("currency_options"))
    names = [c["name"] for c in columns]
    total = []
    for ci, col in enumerate(columns):
        if ci == 0:
            total.append("Total:")
            continue
        name = col["name"]
        if col["type"] != "num" or col["auto"] or not rows:
            total.append("")
            continue
        if name == "No.":
            total.append("")
        elif has_currency and name == "Precio":
            ci_list = [ci for ci, n in enumerate(names) if n in CURRENCIES]
            total.append(fmt_num(sum(_num(r[ci]) for r in rows for ci in ci_list)))
        else:
            total.append(fmt_num(sum(_num(r[ci]) for r in rows)))
    return total


def normalize_report(schema: dict, payload: dict, code: str, now) -> dict:
    posted_fields = payload.get("fields") if isinstance(payload.get("fields"), list) else []
    by_label = {
        _clean(f.get("label"), 80).lower(): f
        for f in posted_fields if isinstance(f, dict)
    }
    fields = []
    for f in schema["fields"]:
        label = f["label"]
        lower = label.lower()
        posted = by_label.get(lower, {})
        value = _clean(posted.get("value", f["value"]), MAX_VALUE)
        note = _clean(posted.get("note", f["note"]), 80)
        if lower == "reporte":
            value = value or schema["report"]
        elif lower == "factura":
            value = code
        elif lower in ("fecha actual", "fecha factura"):
            value = _field_legacy_date(value, now)
        if f["options"] and value not in f["options"]:
            value = f["value"]
        if f["note_options"] and note not in f["note_options"]:
            note = f["note"] or f["note_options"][0]
        fields.append({"label": label, "value": value, "note": note})

    tables = _compute_tables(schema["tables"], payload.get("tables") or [], code, now)
    out_tables = []
    for spec, table in zip(schema["tables"], tables):
        rows = table["rows"]
        report_rows = [list(r) for r in rows]
        if spec["kind"] == "items":
            report_rows.append(_totals_row(spec, rows))
        out_tables.append({
            "headers": table["headers"],
            "rows": report_rows,
            "kind": spec["kind"],
        })

    comment = _clean(payload.get("comment", ""), MAX_COMMENT)
    return {
        "title": schema["title"],
        "report": schema["report"],
        "fields": fields,
        "comment_title": schema.get("comment_title", "Comentario") if comment else "",
        "comment": comment,
        "tables": out_tables,
        "footer": schema.get("footer", []),
    }
