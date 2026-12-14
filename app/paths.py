import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEGACY_DATA = ROOT / "data"


def data_dir() -> Path:
    override = os.getenv("DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.getenv("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "ciberguajiro-correos"


def ensure_data_dir() -> Path:
    """Crea el directorio de datos y migra ./data una sola vez."""
    target = data_dir()
    target.mkdir(parents=True, exist_ok=True)
    if (
        target != LEGACY_DATA
        and not (target / "correos.db").exists()
        and (LEGACY_DATA / "correos.db").exists()
    ):
        shutil.copytree(LEGACY_DATA, target, dirs_exist_ok=True)
    return target
