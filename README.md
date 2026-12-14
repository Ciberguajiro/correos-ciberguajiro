# CiberGuajiro Correos

App de escritorio (Linux/Windows) para descargar y consultar los correos que
envía la app contable (Ventamonedas, Gastoscup/Gastosusd, Compra). Guarda una
copia del `.eml` y muestra una versión sanitizada: los reportes HTML con rutas de
Windows, CSS y scripts se convierten en campos y tablas limpias.

Sitio: https://ciberguajiro.dev

## Descarga

Los binarios portables se publican en
https://github.com/Ciberguajiro/correos-ciberguajiro/releases (o en los artifacts
del workflow **build**).

- **Linux**: `ciberguajiro-correos-linux-x86_64.tar.gz`. Descomprimir y ejecutar
  `ciberguajiro-correos`. Para el menú de aplicaciones: `./install-linux.sh`.
  Requiere WebKitGTK del sistema (`webkit2gtk-4.1`; en Ubuntu además
  `python3-gi`).
- **Windows**: `ciberguajiro-correos-windows-x86_64.zip`. Descomprimir y ejecutar
  `ciberguajiro-correos.exe`. Requiere WebView2 (viene con Windows 11).

La primera vez la app pide email y contraseña de aplicación de Gmail; después se
usa el botón **Sincronizar** de la lista. La descarga corre en un proceso aparte:
podés seguir buscando y navegando, ver el progreso y cancelarla.

## Desarrollo

Requiere Python 3.11+ y una contraseña de aplicación de Gmail
(Cuenta de Google → Seguridad → Contraseñas de aplicaciones).

```bash
# Linux: el venv debe ver el PyGObject del sistema para la ventana GTK
uv venv --system-site-packages .venv
uv pip install --python .venv/bin/python -r requirements-desktop.txt

# Windows
python -m venv .venv
.venv\Scripts\pip install -r requirements-desktop.txt
```

Opcional: `.env` en la raíz con `EMAIL` y `PASSWORD` (ver `.env.example`). La
página **Configuración** guarda esos datos en la carpeta de usuario.

```bash
.venv/bin/python desktop.py            # app de escritorio
.venv/bin/python desktop.py --debug    # con devtools y logs
.venv/bin/python desktop.py --no-tray  # sin icono en la bandeja del sistema

.venv/bin/uvicorn app.main:app         # modo navegador en http://127.0.0.1:8000
.venv/bin/python sync.py               # sync por CLI
.venv/bin/python sync.py --invoices-only
.venv/bin/python sync.py --months 12
```

El sync es incremental: guarda el último UID por carpeta y no vuelve a descargar
lo que ya está en la base. `--months` solo se aplica cuando la carpeta todavía no
tiene estado.

## Datos

- Linux: `~/.local/share/ciberguajiro-correos/`
- Windows: `%LOCALAPPDATA%\ciberguajiro-correos\`

Ahí viven `correos.db` (SQLite con FTS5), `eml/`, `.env` (credenciales,
permisos `600`), `app.log` y `sync.log`. La primera ejecución migra
automáticamente un `data/` viejo del proyecto. `DATA_DIR` permite elegir otra
carpeta.

## Qué hace

- Conecta a IMAP en modo lectura; no marca correos como leídos.
- Deduplica por `Message-ID` aunque el correo esté en varias carpetas.
- Detecta los reportes de la app (`#dir p.reporte` o pie LEDEA) y extrae campos
  del encabezado, todas las tablas (cliente, monedas, ítems, gastos), comentario
  y pie.
- Descarta `<script>`, `<style>`, imágenes y rutas locales. El HTML original
  nunca se sirve.
- Correos normales: se muestran como texto plano.
- Buscar asunto/remitente/contenido con FTS5 (con fallback a `LIKE`), filtrar
  por "Solo contabilidad", tipo de reporte, remitente y rango de fechas, y
  descargar el `.eml` original.
- **Redactar**: crea un reporte nuevo (o precarga uno existente con "Crear /
  reenviar desde este correo"). La plantilla, los valores por defecto y los
  campos/columnas se infieren de los últimos correos de cada tipo; los totales,
  caja, moneda y ganancia se recalculan en el servidor.
- Envía el reporte real por SMTP al destinatario indicado (por defecto tu propio
  email) con el mismo formato de asunto y adjunto HTML que la app contable, y
  guarda una copia local para verla al instante.
- `/health` informa estado de la base, versión y si hay un sync corriendo.
- La app queda en la bandeja del sistema: cerrar la ventana la oculta y el menú
  del icono permite **Abrir** o **Salir** (cierra la app y cancela el sync).
- Si la ventana GTK/WebKit no puede abrir, la app cae a abrir el navegador local.

## Variables de entorno

| Variable    | Default                              |
|-------------|--------------------------------------|
| `EMAIL`     | —                                    |
| `PASSWORD`  | —                                    |
| `IMAP_HOST` | `imap.gmail.com`                     |
| `IMAP_PORT` | `993`                                |
| `SMTP_HOST` | `smtp.gmail.com`                     |
| `SMTP_PORT` | `465`                                |
| `MAILBOX`   | `[Gmail]/Todos`                      |
| `MONTHS`    | `6`                                  |
| `HOST`      | `127.0.0.1`                          |
| `PORT`      | `8000`                               |
| `DATA_DIR`  | carpeta de datos del usuario         |

## Estructura

```
app/
  paths.py       # carpeta de datos por sistema y migración
  config.py      # lectura/escritura de credenciales
  db.py          # SQLite, migraciones y búsquedas con filtros
  sanitizer.py   # HTML crudo -> reporte estructurado + texto
  report_schema.py # plantilla dinámica y cálculo de reportes
  sender.py      # HTML legado, MIME y envío por SMTP
  mail.py        # IMAP, dedupe y sync incremental
  sync_runner.py # controlador del worker de sync (estado en SQLite)
  sync_worker.py # proceso aparte que descarga y sanitiza
  logging_setup.py
  main.py        # FastAPI
  templates/     # lista, detalle, redactar, configuración, acerca de, error
desktop.py       # ventana pywebview + uvicorn
sync.py          # CLI de descarga
build-linux.sh   # PyInstaller Linux
build-windows.bat
packaging/       # instalador de menú Linux
.github/workflows/build.yml
tests/
```

## Pruebas

```bash
.venv/bin/python -m unittest discover -s tests -v
```

## Notas

- Para reindexar desde cero: borrar `correos.db` y `eml/` de la carpeta de datos.
- Si Gmail cambia el `UIDVALIDITY`, el sync de esa carpeta se reinicia solo.
- La app escucha en localhost y no tiene autenticación: los correos contienen
  datos financieros, no la expongas en red.
- Una sola instancia por carpeta de datos (lock de archivo); al cerrar se cancela
  el sync en curso.
- Errores y fallback: los 404/500 muestran una página propia, las rutas de API
  devuelven JSON y los detalles quedan en `app.log`/`sync.log` (rotativos).
