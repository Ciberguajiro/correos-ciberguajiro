from dataclasses import dataclass
from pathlib import Path
import json
import os

from dotenv import dotenv_values, load_dotenv

from . import paths

ROOT = paths.ROOT
load_dotenv(ROOT / ".env")
CONFIG_FILE = paths.ensure_data_dir() / ".env"


def _setting(key: str, default: str = "") -> str:
    values = dotenv_values(CONFIG_FILE) if CONFIG_FILE.exists() else {}
    value = values.get(key)
    if value is None:
        value = os.getenv(key, default)
    return (value or default).strip()


@dataclass(frozen=True)
class Settings:
    email: str
    password: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    mailbox: str
    months: int
    data_dir: Path
    host: str
    port: int

    @property
    def db_path(self) -> Path:
        return self.data_dir / "correos.db"

    @property
    def eml_dir(self) -> Path:
        return self.data_dir / "eml"

    @property
    def configured(self) -> bool:
        return bool(self.email and self.password)


def settings() -> Settings:
    return Settings(
        email=_setting("EMAIL"),
        password=_setting("PASSWORD"),
        imap_host=_setting("IMAP_HOST", "imap.gmail.com"),
        imap_port=int(_setting("IMAP_PORT", "993")),
        smtp_host=_setting("SMTP_HOST", "smtp.gmail.com"),
        smtp_port=int(_setting("SMTP_PORT", "465")),
        mailbox=_setting("MAILBOX", "[Gmail]/Todos"),
        months=int(_setting("MONTHS", "6")),
        data_dir=paths.data_dir(),
        host=_setting("HOST", "127.0.0.1"),
        port=int(_setting("PORT", "8000")),
    )


def save_settings(email: str, password: str, mailbox: str, months: int) -> None:
    values = {
        "EMAIL": email,
        "PASSWORD": password,
        "IMAP_HOST": _setting("IMAP_HOST", "imap.gmail.com"),
        "IMAP_PORT": _setting("IMAP_PORT", "993"),
        "SMTP_HOST": _setting("SMTP_HOST", "smtp.gmail.com"),
        "SMTP_PORT": _setting("SMTP_PORT", "465"),
        "MAILBOX": mailbox,
        "MONTHS": str(months),
    }
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        "".join(f"{key}={json.dumps(value, ensure_ascii=False)}\n" for key, value in values.items()),
        encoding="utf-8",
    )
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except OSError:
        pass
