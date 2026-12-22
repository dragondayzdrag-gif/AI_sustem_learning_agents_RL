"""Отрицательные проверки локальной и независимой сверки результатов Блейма."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from audit_archive import archive_db
from audit_transfer import audit
from transfer_round import DOCS


class ArchiveTest(unittest.TestCase):
    def test_refuse_unfinished_or_writable_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "research.sqlite3"
            with closing(sqlite3.connect(file)) as db:
                db.execute("CREATE TABLE sample (n INTEGER)")
            with archive_db(file) as db:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("INSERT INTO sample VALUES (1)")
            file.with_name(file.name + "-wal").touch()
            with self.assertRaises(ValueError), archive_db(file):
                pass

    def test_proof_covers_protocol_and_unchanged_aggregate(self):
        # Имитация подмены контрольной суммы маршрута. Среднее и число захватов останутся прежними.
        source = DOCS / "review-015"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "docs" / "blame-series" / "review-015"
            folder.mkdir(parents=True)
            for name in ("registration.json", "status.json", "verification.json", "Заезды.csv", "Итог.json"):
                (folder / name).write_bytes((source / name).read_bytes())
            protocol = folder.parent / "round-015-preregistration.md"
            text = (DOCS / protocol.name).read_text(encoding="utf-8")
            protocol.write_text(text, encoding="utf-8")
            with patch("audit_transfer.DOCS", folder.parent):
                table = folder / "Заезды.csv"
                data = table.read_bytes()
                index = data.splitlines()[0].split(b",").index(b"traceSha256")
                digest = data.splitlines()[1].split(b",")[index]
                table.write_bytes(data.replace(digest, b"f" * 64, 1))
                with self.assertRaisesRegex(ValueError, "опубликованные данные"):
                    audit(15)
                table.write_bytes(data)
                protocol.write_text(text + "\nРедакция без согласования\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "протокол изменился"):
                    audit(15)
                status = folder / "status.json"
                payload = json.loads(status.read_bytes())
                del payload["outputs"]["word"]
                status.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "не завершён"):
                    audit(15)


if __name__ == "__main__":
    unittest.main()
