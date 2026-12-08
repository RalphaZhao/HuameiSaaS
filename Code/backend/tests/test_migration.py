import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from app.database.migration import _migrate_locked, migrate


class _ChecksumCursor:
    def __init__(self, applied_version: str, checksum: str) -> None:
        self._applied_version = applied_version
        self._checksum = checksum
        self.executions: list[tuple[str, tuple | None]] = []

    def execute(self, sql: str, parameters: tuple | None = None) -> None:
        self.executions.append((sql, parameters))

    def fetchall(self) -> list[dict]:
        return [{"version": self._applied_version, "checksum": self._checksum}]


class MigrationTests(TestCase):
    def test_invalid_and_duplicate_versions_are_rejected_before_connect(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("app.database.migration._DIRECTORY", root):
                (root / "001_bad-name.sql").write_text("SELECT 1;", encoding="utf-8")
                with self.assertRaises(ValueError):
                    migrate(object())
                (root / "001_bad-name.sql").unlink()
                (root / "001_first.sql").write_text("SELECT 1;", encoding="utf-8")
                (root / "001_second.sql").write_text("SELECT 2;", encoding="utf-8")
                with self.assertRaises(ValueError):
                    migrate(object())

    def test_applied_checksum_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            version_file = root / "001_existing.sql"
            version_file.write_text("SELECT 1;", encoding="utf-8")
            cursor = _ChecksumCursor("001", "0" * 64)
            with self.assertRaisesRegex(ValueError, "校验失败"):
                _migrate_locked(cursor, {"001": version_file})
            self.assertEqual(len(cursor.executions), 2)