#!/usr/bin/env bash
# Genera el AppImage a partir de dist/ciberguajiro-correos-linux-x86_64.tar.gz
set -euo pipefail
cd "$(dirname "$0")"

VERSION="${1:-$(.venv/bin/python -c 'from app import __version__; print(__version__)' 2>/dev/null || sed -n 's/__version__ = "\(.*\)"/\1/p' app/__init__.py)}"
TOOL="${APPIMAGETOOL:-/tmp/appimagetool-x86_64.AppImage}"
if [ ! -x "$TOOL" ]; then
  curl -sSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi

APP=build/AppDir
rm -rf "$APP"; mkdir -p "$APP/usr/bin"
tar -C "$APP/usr/bin" -xzf dist/ciberguajiro-correos-linux-x86_64.tar.gz --strip-components=1
cp packaging/ciberguajiro-correos.png "$APP/ciberguajiro-correos.png"
cp "$APP/ciberguajiro-correos.png" "$APP/.DirIcon"
sed "s/__VERSION__/$VERSION/" packaging/ciberguajiro-correos.desktop > "$APP/ciberguajiro-correos.desktop"
printf '#!/bin/sh\nexec "$APPDIR/usr/bin/ciberguajiro-correos" "$@"\n' > "$APP/AppRun"
chmod +x "$APP/AppRun"

OUT="dist/CiberGuajiro-Correos-${VERSION}-x86_64.AppImage"
ARCH=x86_64 VERSION="$VERSION" "$TOOL" --no-appstream "$APP" "$OUT" >/dev/null 2>&1
echo "Listo: $OUT"
