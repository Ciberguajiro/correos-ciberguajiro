"""Convierte los HTML de reportes de la app contable en datos legibles.

La app (Ventamonedas, Gastoscup, ...) envia adjuntos HTML con rutas locales de
Windows, scripts y saltos de linea dentro de las celdas. Nunca se reenvia ese
HTML al navegador: se extrae a JSON y texto plano.
"""

import re

from bs4 import BeautifulSoup

CURRENCIES = ("CUP", "MLC", "USD", "EUR")
MARKERS = ("ledea auto a/c parts group", "ada 2025")


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def _cell(el) -> str:
    return _clean(el.get_text(" ", strip=True))


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "noscript"]):
        tag.decompose()
    text = soup.get_text("\n")
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line for line in lines if line))


def _parse_fields(soup):
    fields = []
    first = soup.select_one("#dir > div > div:first-of-type")
    if first is None:
        return fields
    for p in first.find_all("p"):
        text = _clean(p.get_text())
        if not text:
            continue
        label, value = "", text
        if ":" in text and text.index(":") <= 30:
            label, value = (part.strip() for part in text.split(":", 1))
        note = ""
        match = re.search(r"\((.*?)\)\s*$", value)
        if match:
            note = match.group(1).strip()
            value = value[: match.start()].strip()
        if not label:
            label = "Dirección" if not fields else "Campo"
        fields.append({"label": label, "value": value, "note": note})
    return fields


def _parse_comment(soup):
    box = soup.select_one("#dir > div > div:nth-of-type(2)")
    if box is None:
        return "", ""
    parts = [_cell(p) for p in box.find_all("p")]
    parts = [part for part in parts if part]
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def _parse_tables(soup):
    tables = []
    for table in soup.find_all("table"):
        headers = [_cell(th) for th in table.select("tr.inicio th")]
        rows = []
        for tr in table.select("tr"):
            if tr.select("th"):
                continue
            cells = [_cell(td) for td in tr.find_all("td")]
            if cells:
                rows.append(cells)
        if not rows:
            continue
        width = max([len(headers)] + [len(row) for row in rows])
        headers += [""] * (width - len(headers))
        rows = [row + [""] * (width - len(row)) for row in rows]
        if "Codigo" in headers:
            kind = "items"
        elif set(CURRENCIES).issubset(headers):
            kind = "currency"
        elif "Cliente" in headers:
            kind = "customer"
        else:
            kind = "data"
        tables.append({"headers": headers, "rows": rows, "kind": kind})
    return tables


def parse_report(html: str):
    soup = BeautifulSoup(html, "html.parser")
    title = _clean(soup.title.get_text()) if soup.title else ""
    footer = [_cell(p) for p in soup.select("#fin p")]
    report_el = soup.select_one("#dir p.reporte")
    signature = f"{title} {' '.join(footer)}".lower()
    if report_el is None and not any(m in signature for m in MARKERS):
        return None

    fields = _parse_fields(soup)
    report = next(
        (f["value"] for f in fields if f["label"].lower() == "reporte"), ""
    )
    comment_title, comment = _parse_comment(soup)
    return {
        "title": title,
        "report": report,
        "fields": fields,
        "comment_title": comment_title,
        "comment": comment,
        "tables": _parse_tables(soup),
        "footer": footer,
    }


def report_to_text(report) -> str:
    lines = [f"{report['title']} — {report['report']}"]
    for field in report["fields"]:
        value = field["value"]
        if field["note"]:
            value = f"{value} ({field['note']})".strip()
        lines.append(f"{field['label']}: {value}")
    if report["comment"]:
        lines.append(f"{report['comment_title'] or 'Comentario'}: {report['comment']}")
    for table in report["tables"]:
        lines.append("")
        if any(table["headers"]):
            lines.append(" | ".join(h for h in table["headers"] if h))
        for row in table["rows"]:
            lines.append(" | ".join(row))
    if report["footer"]:
        lines.append("")
        lines.extend(report["footer"])
    return "\n".join(lines)
