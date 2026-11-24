from pathlib import Path
import sqlite3

import pytest

from db_maintenance import backup_database, restore_database, verify_database


def create_database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample(value) VALUES (?)", (value,))


def read_value(path: Path) -> str:
    with sqlite3.connect(path) as connection:
        return connection.execute("SELECT value FROM sample WHERE id=1").fetchone()[0]


def test_backup_is_consistent_and_passes_integrity_check(tmp_path):
    source = tmp_path / "live.db"
    destination = tmp_path / "backups" / "snapshot.db"
    create_database(source, "original data")

    result = backup_database(source, destination)

    assert result == destination.resolve()
    assert read_value(destination) == "original data"
    assert verify_database(destination) == destination.resolve()


def test_backup_refuses_to_overwrite_existing_file(tmp_path):
    source = tmp_path / "live.db"
    destination = tmp_path / "backup.db"
    create_database(source, "source")
    destination.write_text("do not overwrite", encoding="utf-8")

    with pytest.raises(FileExistsError):
        backup_database(source, destination)

    assert destination.read_text(encoding="utf-8") == "do not overwrite"


def test_restore_preserves_pre_restore_database_and_restores_backup(tmp_path):
    live = tmp_path / "live.db"
    backup = tmp_path / "backup.db"
    create_database(live, "current data")
    create_database(backup, "backup data")

    restored, pre_restore = restore_database(backup, live)

    assert restored == live.resolve()
    assert pre_restore is not None
    assert pre_restore.is_file()
    assert read_value(pre_restore) == "current data"
    assert read_value(live) == "backup data"
    assert verify_database(live) == live.resolve()


def test_restore_rejects_corrupt_backup_without_changing_live_database(tmp_path):
    live = tmp_path / "live.db"
    corrupt = tmp_path / "corrupt.db"
    create_database(live, "must remain")
    corrupt.write_bytes(b"not a sqlite database")

    with pytest.raises(ValueError):
        restore_database(corrupt, live)

    assert read_value(live) == "must remain"


def test_backup_rejects_missing_source_and_same_source_destination(tmp_path):
    missing = tmp_path / "missing.db"
    source = tmp_path / "source.db"
    create_database(source, "data")

    with pytest.raises(FileNotFoundError):
        backup_database(missing, tmp_path / "backup.db")
    with pytest.raises(ValueError):
        backup_database(source, source)
