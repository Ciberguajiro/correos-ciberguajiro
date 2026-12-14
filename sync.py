import argparse

from app.config import settings
from app.mail import sync

parser = argparse.ArgumentParser(description="Descarga correos por IMAP a SQLite")
parser.add_argument("--months", type=int, help="Meses hacia atras (solo primera vez)")
parser.add_argument("--invoices-only", action="store_true", help="Solo facturas")
parser.add_argument("--limit", type=int, default=0, help="Maximo de correos (pruebas)")
args = parser.parse_args()

sync(settings(), months=args.months, invoices_only=args.invoices_only, limit=args.limit)
