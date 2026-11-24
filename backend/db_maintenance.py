"""Safe SQLite backup, verification, and restore helpers for HYDROSENTRY.

Examples (run from the backend directory):
  python db_maintenance.py backup
  python db_maintenance.py verify --input backups/example.db
  python db_maintenance.py restore --input backups/example.db

Stop the API process before restoring the live database.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import tempfile


BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE = BACKEND_DIR / "floodlens.db"
DEFAULT_BACKUP_DIR = BACKEND_DIR / "backups"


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
    """Return the resolved path only when SQLite integrity_check passes."""
    path = Path(database_path)
    _integrity_check(path)
    return path.resolve()


def _write_online_backup(source_path: Path, temporary_path: Path) -> None:
    # Use a normal connection so SQLite can manage WAL shared-memory files
    # when the live database is using WAL mode. The backup API only reads source data.
    with sqlite3.connect(source_path, timeout=20) as source:
        with sqlite3.connect(temporary_path, timeout=20) as destination:
            source.backup(destination)


def backup_database(
    source_path: str | Path = DEFAULT_DATABASE,
    destination_path: str | Path | None = None,
) -> Path:
    """Create and verify a consistent online SQLite backup without overwriting."""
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

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)

    try:
        _write_online_backup(source, temporary)
        _integrity_check(temporary)
        # Hard-link creation is atomic and fails if another process created the
        # destination after the initial existence check. Both paths are on the
        # same filesystem because the temporary file is in destination.parent.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

    return destination.resolve()


def restore_database(
    backup_path: str | Path,
    destination_path: str | Path = DEFAULT_DATABASE,
) -> tuple[Path, Path | None]:
    """Restore a verified backup; first preserve the current DB if it exists.

    The caller must stop the application before replacing its database file.
    Returns (restored_database_path, pre_restore_backup_path).
    """
    backup = Path(backup_path)
    destination = Path(destination_path)

    verify_database(backup)
    if _same_file_path(backup, destination):
        raise ValueError("Restore source and destination must be different files.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    pre_restore: Path | None = None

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

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.restore.", suffix=".tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)

    try:
        _write_online_backup(backup, temporary)
        _integrity_check(temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

    return destination.resolve(), pre_restore.resolve() if pre_restore else None


def main() -> int:
    parser = argparse.ArgumentParser(description="HYDROSENTRY SQLite maintenance")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup_parser = subparsers.add_parser("backup", help="Create a verified SQLite backup")
    backup_parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE)
    backup_parser.add_argument("--output", type=Path)

    verify_parser = subparsers.add_parser("verify", help="Check a SQLite database backup")
    verify_parser.add_argument("--input", type=Path, required=True)

    restore_parser = subparsers.add_parser("restore", help="Restore a verified SQLite backup")
    restore_parser.add_argument("--input", type=Path, required=True)
    restore_parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE)

    args = parser.parse_args()

    if args.command == "backup":
        result = backup_database(args.db, args.output)
        print(f"Backup created and verified: {result}")
    elif args.command == "verify":
        result = verify_database(args.input)
        print(f"SQLite integrity check passed: {result}")
    else:
        print("WARNING: Stop the HYDROSENTRY API before restoring its database.")
        result, pre_restore = restore_database(args.input, args.db)
        print(f"Database restored and verified: {result}")
        if pre_restore:
            print(f"Previous database preserved at: {pre_restore}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
