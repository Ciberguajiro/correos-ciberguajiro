import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ConfigTest(unittest.TestCase):
    def test_guarda_y_relee_en_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "DATA_DIR": tmp}
            code = (
                "from app.config import save_settings, settings;"
                "save_settings('demo@example.com', 'secreto', '[Gmail]/Todos', 3);"
                "s = settings();"
                "print(s.email, s.password, s.mailbox, s.months, s.db_path)"
            )
            out = subprocess.run(
                [sys.executable, "-c", code],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.split()
            self.assertEqual(out[:4], ["demo@example.com", "secreto", "[Gmail]/Todos", "3"])
            self.assertEqual(out[4], str(Path(tmp) / "correos.db"))
            self.assertEqual((Path(tmp) / ".env").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
