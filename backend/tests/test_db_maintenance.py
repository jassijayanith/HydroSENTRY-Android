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


from db_maintenance import backup_bundle, restore_bundle, verify_bundle


def test_backup_bundle_restores_database_and_report_photos(tmp_path):
    live_db = tmp_path / "live" / "hydrosentry.db"
    live_db.parent.mkdir()
    uploads = tmp_path / "live" / "uploads"
    uploads.mkdir()
    create_database(live_db, "report row in backup")
    (uploads / "report-photo.jpg").write_bytes(b"fake-jpeg-bytes")
    nested = uploads / "nested"
    nested.mkdir()
    (nested / "evidence.png").write_bytes(b"fake-png-bytes")

    bundle = tmp_path / "protected" / "hydrosentry-full.zip"
    backup_bundle(live_db, uploads, bundle)
    result = verify_bundle(bundle)
    assert result == {"database": "verified", "photos": 2, "integrity": "ok"}

    # Restore into a separate disposable target, never the source database.
    restored_db = tmp_path / "drill" / "restored.db"
    restored_uploads = tmp_path / "drill" / "uploads"
    restored_uploads.mkdir(parents=True)
    (restored_uploads / "existing.txt").write_text("keep this file", encoding="utf-8")

    restored = restore_bundle(bundle, restored_db, restored_uploads)

    assert restored["photos_restored"] == 2
    assert restored["photos_added"] == 2
    assert read_value(restored_db) == "report row in backup"
    assert (restored_uploads / "report-photo.jpg").read_bytes() == b"fake-jpeg-bytes"
    assert (restored_uploads / "nested" / "evidence.png").read_bytes() == b"fake-png-bytes"
    assert (restored_uploads / "existing.txt").read_text(encoding="utf-8") == "keep this file"
    assert verify_database(restored_db) == restored_db.resolve()


def test_bundle_restore_detects_photo_conflict_without_changing_database(tmp_path):
    live_db = tmp_path / "source.db"
    uploads = tmp_path / "source-uploads"
    uploads.mkdir()
    create_database(live_db, "backup version")
    (uploads / "photo.jpg").write_bytes(b"backup photo")
    bundle = tmp_path / "backup.zip"
    backup_bundle(live_db, uploads, bundle)

    target_db = tmp_path / "target.db"
    create_database(target_db, "current version")
    target_uploads = tmp_path / "target-uploads"
    target_uploads.mkdir()
    (target_uploads / "photo.jpg").write_bytes(b"different existing photo")

    with pytest.raises(FileExistsError):
        restore_bundle(bundle, target_db, target_uploads)

    assert read_value(target_db) == "current version"
    assert (target_uploads / "photo.jpg").read_bytes() == b"different existing photo"


def test_bundle_verification_rejects_tampered_photo(tmp_path):
    live_db = tmp_path / "source.db"
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    create_database(live_db, "data")
    (uploads / "photo.jpg").write_bytes(b"original photo")
    bundle = tmp_path / "backup.zip"
    backup_bundle(live_db, uploads, bundle)

    import zipfile
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(bundle, "r") as source, zipfile.ZipFile(tampered, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "uploads/photo.jpg":
                data = b"changed photo"
            target.writestr(item, data)

    with pytest.raises(ValueError, match="Photo checksum"):
        verify_bundle(tampered)
