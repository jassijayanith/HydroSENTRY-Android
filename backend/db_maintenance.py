"""Safe HYDROSENTRY SQLite and report-photo backup/restore helpers.

For a consistent database + photo snapshot, stop the API before running
backup-bundle. Restore also requires the API to be stopped.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tempfile
import zipfile


BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE = BACKEND_DIR / "floodlens.db"
DEFAULT_BACKUP_DIR = BACKEND_DIR / "backups"
DEFAULT_UPLOADS = BACKEND_DIR / "uploads"
BUNDLE_VERSION = 1


def _same_file_path(left: Path, right: Path) -> bool:
    return left.resolve() == right.resolve()


def _integrity_check(database_path: Path) -> None:
    if not database_path.is_file():
        raise FileNotFoundError(f"Database file not found: {database_path}")
    uri = database_path.resolve().as_uri() + "?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=20) as connection:
            result = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"Database cannot be read or is corrupt: {database_path}") from exc
    if not result or result[0] != "ok":
        detail = result[0] if result else "no integrity result"
        raise ValueError(f"SQLite integrity check failed for {database_path}: {detail}")


def verify_database(database_path: str | Path) -> Path:
    path = Path(database_path)
    _integrity_check(path)
    return path.resolve()


def _write_online_backup(source_path: Path, temporary_path: Path) -> None:
    with sqlite3.connect(source_path, timeout=20) as source:
        with sqlite3.connect(temporary_path, timeout=20) as destination:
            source.backup(destination)


def backup_database(
    source_path: str | Path = DEFAULT_DATABASE,
    destination_path: str | Path | None = None,
) -> Path:
    source = Path(source_path)
    if not source.is_file():
        raise FileNotFoundError(f"Source database not found: {source}")
    if destination_path is None:
        DEFAULT_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = DEFAULT_BACKUP_DIR / f"hydrosentry-{stamp}.db"
        suffix = 1
        while destination.exists():
            destination = DEFAULT_BACKUP_DIR / f"hydrosentry-{stamp}-{suffix}.db"
            suffix += 1
    else:
        destination = Path(destination_path)
    if _same_file_path(source, destination):
        raise ValueError("Backup destination must differ from the source database.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {destination}")
    fd, name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        _write_online_backup(source, temporary)
        _integrity_check(temporary)
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination.resolve()


def restore_database(
    backup_path: str | Path,
    destination_path: str | Path = DEFAULT_DATABASE,
) -> tuple[Path, Path | None]:
    backup = Path(backup_path)
    destination = Path(destination_path)
    verify_database(backup)
    if _same_file_path(backup, destination):
        raise ValueError("Restore source and destination must be different files.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    pre_restore = None
    if destination.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        pre_restore = destination.with_name(
            f"{destination.stem}.pre-restore-{stamp}{destination.suffix or '.db'}"
        )
        counter = 1
        while pre_restore.exists():
            pre_restore = destination.with_name(
                f"{destination.stem}.pre-restore-{stamp}-{counter}{destination.suffix or '.db'}"
            )
            counter += 1
        backup_database(destination, pre_restore)
    fd, name = tempfile.mkstemp(prefix=f".{destination.name}.restore.", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        _write_online_backup(backup, temporary)
        _integrity_check(temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination.resolve(), pre_restore.resolve() if pre_restore else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_bundle(
    database_path: str | Path = DEFAULT_DATABASE,
    uploads_path: str | Path = DEFAULT_UPLOADS,
    destination_path: str | Path | None = None,
) -> Path:
    """Create a verified archive containing a consistent DB snapshot and photos.

    Stop the API first so report rows and uploaded files cannot change mid-snapshot.
    """
    database = Path(database_path)
    uploads = Path(uploads_path)
    if not database.is_file():
        raise FileNotFoundError(f"Database file not found: {database}")
    if not uploads.is_dir():
        raise FileNotFoundError(f"Uploads directory not found: {uploads}")
    if destination_path is None:
        DEFAULT_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = DEFAULT_BACKUP_DIR / f"hydrosentry-full-{stamp}.zip"
        suffix = 1
        while destination.exists():
            destination = DEFAULT_BACKUP_DIR / f"hydrosentry-full-{stamp}-{suffix}.zip"
            suffix += 1
    else:
        destination = Path(destination_path)
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing bundle: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        workdir = Path(work)
        snapshot = workdir / "database.sqlite3"
        _write_online_backup(database, snapshot)
        _integrity_check(snapshot)
        manifest = {
            "format": "HYDROSENTRY_BACKUP",
            "version": BUNDLE_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database": {"path": "database.sqlite3", "sha256": _sha256(snapshot)},
            "uploads": [],
        }
        files = [(snapshot, "database.sqlite3")]
        for photo in sorted(uploads.rglob("*")):
            if photo.is_symlink():
                raise ValueError(f"Symbolic links are not allowed in uploads: {photo}")
            if photo.is_file():
                relative = photo.relative_to(uploads).as_posix()
                if not relative or relative.startswith("/") or ".." in PurePosixPath(relative).parts:
                    raise ValueError(f"Unsafe upload path: {relative}")
                archive_name = f"uploads/{relative}"
                files.append((photo, archive_name))
                manifest["uploads"].append({"path": relative, "sha256": _sha256(photo)})
        manifest_file = workdir / "manifest.json"
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
        os.close(fd)
        temp_bundle = Path(temp_name)
        try:
            with zipfile.ZipFile(temp_bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(manifest_file, "manifest.json")
                for source, archive_name in files:
                    archive.write(source, archive_name)
            verify_bundle(temp_bundle)
            os.link(temp_bundle, destination)
        finally:
            temp_bundle.unlink(missing_ok=True)
    return destination.resolve()


def _read_verified_bundle(bundle_path: str | Path, staging: Path) -> tuple[Path, list[tuple[Path, str]]]:
    bundle = Path(bundle_path)
    if not bundle.is_file():
        raise FileNotFoundError(f"Backup bundle not found: {bundle}")
    try:
        with zipfile.ZipFile(bundle, "r") as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or "manifest.json" not in names:
                raise ValueError("Backup bundle contains duplicate entries or no manifest.")
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("format") != "HYDROSENTRY_BACKUP" or manifest.get("version") != BUNDLE_VERSION:
                raise ValueError("Unsupported HYDROSENTRY backup format or version.")
            expected = {"manifest.json", "database.sqlite3"}
            db_info = manifest.get("database", {})
            if db_info.get("path") != "database.sqlite3":
                raise ValueError("Invalid database path in backup manifest.")
            database = staging / "database.sqlite3"
            database.write_bytes(archive.read("database.sqlite3"))
            _integrity_check(database)
            if _sha256(database) != db_info.get("sha256"):
                raise ValueError("Database checksum does not match the backup manifest.")
            photos: list[tuple[Path, str]] = []
            seen: set[str] = set()
            for item in manifest.get("uploads", []):
                relative = item.get("path", "")
                pure = PurePosixPath(relative)
                if not relative or pure.is_absolute() or ".." in pure.parts or relative in seen:
                    raise ValueError(f"Unsafe or duplicate upload path in manifest: {relative}")
                seen.add(relative)
                archive_name = f"uploads/{relative}"
                expected.add(archive_name)
                photo = staging / "photos" / Path(*pure.parts)
                photo.parent.mkdir(parents=True, exist_ok=True)
                photo.write_bytes(archive.read(archive_name))
                if _sha256(photo) != item.get("sha256"):
                    raise ValueError(f"Photo checksum does not match: {relative}")
                photos.append((photo, relative))
            if set(names) != expected:
                raise ValueError("Backup archive contains unexpected or missing files.")
            return database, photos
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("Backup bundle is incomplete or invalid.") from exc


def verify_bundle(bundle_path: str | Path) -> dict:
    with tempfile.TemporaryDirectory() as work:
        database, photos = _read_verified_bundle(bundle_path, Path(work))
        return {"database": "verified", "photos": len(photos), "integrity": "ok"}


def restore_bundle(
    bundle_path: str | Path,
    database_path: str | Path = DEFAULT_DATABASE,
    uploads_path: str | Path = DEFAULT_UPLOADS,
) -> dict:
    """Restore DB and photos; existing photos are preserved, conflicts abort."""
    database_destination = Path(database_path)
    uploads_destination = Path(uploads_path)
    database_destination.parent.mkdir(parents=True, exist_ok=True)
    uploads_destination.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=database_destination.parent) as work:
        staging = Path(work)
        staged_db, photos = _read_verified_bundle(bundle_path, staging)

        # Detect conflicts before writing anything. Same-name, different-content
        # files are never overwritten; same-content files are already restored.
        pending = []
        for staged_photo, relative in photos:
            target = uploads_destination / Path(*PurePosixPath(relative).parts)
            if target.exists():
                if not target.is_file() or _sha256(target) != _sha256(staged_photo):
                    raise FileExistsError(f"Upload restore conflict; existing file left untouched: {target}")
            else:
                pending.append((staged_photo, target))

        created = []
        try:
            for staged_photo, target in pending:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, name = tempfile.mkstemp(prefix=f".{target.name}.restore.", dir=target.parent)
                os.close(fd)
                temporary = Path(name)
                try:
                    shutil.copy2(staged_photo, temporary)
                    os.replace(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)
                created.append(target)

            restored_db, pre_restore_db = restore_database(staged_db, database_destination)
        except Exception:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise

    return {
        "database": str(restored_db),
        "pre_restore_database": str(pre_restore_db) if pre_restore_db else None,
        "photos_restored": len(photos),
        "photos_added": len(created),
        "uploads_directory": str(uploads_destination.resolve()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="HYDROSENTRY SQLite and photo backup maintenance")
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("--db", type=Path, default=DEFAULT_DATABASE)
    backup.add_argument("--output", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("--input", type=Path, required=True)
    restore = commands.add_parser("restore")
    restore.add_argument("--input", type=Path, required=True)
    restore.add_argument("--db", type=Path, default=DEFAULT_DATABASE)
    bundle = commands.add_parser("backup-bundle", help="Back up database and report photos together")
    bundle.add_argument("--db", type=Path, default=DEFAULT_DATABASE)
    bundle.add_argument("--uploads", type=Path, default=DEFAULT_UPLOADS)
    bundle.add_argument("--output", type=Path)
    bundle_verify = commands.add_parser("verify-bundle")
    bundle_verify.add_argument("--input", type=Path, required=True)
    bundle_restore = commands.add_parser("restore-bundle")
    bundle_restore.add_argument("--input", type=Path, required=True)
    bundle_restore.add_argument("--db", type=Path, default=DEFAULT_DATABASE)
    bundle_restore.add_argument("--uploads", type=Path, default=DEFAULT_UPLOADS)
    args = parser.parse_args()

    if args.command == "backup":
        print(f"Backup created and verified: {backup_database(args.db, args.output)}")
    elif args.command == "verify":
        print(f"SQLite integrity check passed: {verify_database(args.input)}")
    elif args.command == "restore":
        print("WARNING: Stop the HYDROSENTRY API before restoring.")
        restored, previous = restore_database(args.input, args.db)
        print(f"Database restored and verified: {restored}")
        if previous:
            print(f"Previous database preserved at: {previous}")
    elif args.command == "backup-bundle":
        print("WARNING: Stop the HYDROSENTRY API for a consistent DB + photo snapshot.")
        print(f"Backup bundle created and verified: {backup_bundle(args.db, args.uploads, args.output)}")
    elif args.command == "verify-bundle":
        print(f"Backup bundle verification: {verify_bundle(args.input)}")
    else:
        print("WARNING: Stop the HYDROSENTRY API before restoring database and photos.")
        print(f"Restore result: {restore_bundle(args.input, args.db, args.uploads)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
