#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PY=.venv/bin/python
"$PY" -m PyInstaller --noconfirm --clean --windowed \
  --name ciberguajiro-correos \
  --add-data "app/templates:app/templates" \
  --add-data "packaging/ciberguajiro-correos.png:packaging" \
  --collect-submodules webview --collect-submodules pystray \
  --hidden-import gi --hidden-import app.sync_worker \
  --exclude-module numpy --exclude-module Cython --exclude-module gevent \
  --exclude-module yaml --exclude-module lxml \
  desktop.py

APP=dist/ciberguajiro-correos
rm -rf "$APP/_internal/share/icons"
cp packaging/install-linux.sh "$APP/install-linux.sh"
chmod +x "$APP/install-linux.sh" "$APP/ciberguajiro-correos"
tar -C dist -czf dist/ciberguajiro-correos-linux-x86_64.tar.gz ciberguajiro-correos
echo "Listo: dist/ciberguajiro-correos-linux-x86_64.tar.gz"
