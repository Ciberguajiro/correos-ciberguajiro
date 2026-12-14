#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin/ciberguajiro-correos"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
ln -sf "$APP_DIR/ciberguajiro-correos" "$BIN"
cat > "$HOME/.local/share/applications/ciberguajiro-correos.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=CiberGuajiro Correos
Comment=Correos y reportes de contabilidad
Exec=$BIN
Icon=mail-message-new
Terminal=false
Categories=Office;
EOF
echo "Instalado. Buscá CiberGuajiro Correos en el menú de aplicaciones."
