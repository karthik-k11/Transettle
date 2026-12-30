import argparse
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from transettle.core.config import get_settings

_LIBPQ_OPTIONS = {
    "application_name": "PGAPPNAME",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "sslmode": "PGSSLMODE",
    "sslrootcert": "PGSSLROOTCERT",
}


def _client_connection(
    database_url: str,
) -> tuple[list[str], dict[str, str]]:
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("Database maintenance commands require PostgreSQL.")

    env = os.environ.copy()
    if url.password is not None:
        env["PGPASSWORD"] = url.password

    unsupported = set(url.query) - _LIBPQ_OPTIONS.keys()
    if unsupported:
        names = ", ".join(sorted(unsupported))
        raise ValueError(f"Unsupported PostgreSQL URL options: {names}")
    for key, env_name in _LIBPQ_OPTIONS.items():
        value = url.query.get(key)
        if value is not None:
            env[env_name] = str(value)

    arguments: list[str] = []
    if url.host:
        arguments.extend(["--host", url.host])
    if url.port:
        arguments.extend(["--port", str(url.port)])
    if url.username:
        arguments.extend(["--username", url.username])
    if url.database:
        arguments.extend(["--dbname", url.database])
    return arguments, env


def backup_database(
    *,
    database_url: str,
    output_directory: Path,
) -> Path:
    pg_dump = shutil.which("pg_dump")
    pg_restore = shutil.which("pg_restore")
    if pg_dump is None or pg_restore is None:
        raise FileNotFoundError(
            "PostgreSQL client tools pg_dump and pg_restore must be on PATH."
        )

    connection_args, env = _client_connection(database_url)
    output_directory.mkdir(parents=True, exist_ok=True)
    filename = datetime.now(UTC).strftime("transettle-%Y%m%dT%H%M%S%fZ.dump")
    destination = output_directory / filename
    temporary = output_directory / f".{filename}.partial"
    try:
        subprocess.run(
            [
                pg_dump,
                "--format=custom",
                "--no-owner",
                "--file",
                str(temporary),
                *connection_args,
            ],
            check=True,
            env=env,
        )
        subprocess.run(
            [pg_restore, "--list", str(temporary)],
            check=True,
            env=env,
            stdout=subprocess.DEVNULL,
        )
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def restore_database(
    *,
    database_url: str,
    backup_path: Path,
) -> None:
    pg_restore = shutil.which("pg_restore")
    if pg_restore is None:
        raise FileNotFoundError("PostgreSQL client tool pg_restore must be on PATH.")
    if not backup_path.is_file():
        raise FileNotFoundError(f"Backup file does not exist: {backup_path}")

    subprocess.run(
        [pg_restore, "--list", str(backup_path)],
        check=True,
        env=os.environ.copy(),
        stdout=subprocess.DEVNULL,
    )
    connection_args, env = _client_connection(database_url)
    target_engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with target_engine.connect() as connection:
            tables = inspect(connection).get_table_names(schema="public")
        if tables:
            raise ValueError(
                "Restore target must be an empty database; found public tables: "
                + ", ".join(sorted(tables))
            )
    finally:
        target_engine.dispose()

    subprocess.run(
        [
            pg_restore,
            "--no-owner",
            "--exit-on-error",
            *connection_args,
            str(backup_path),
        ],
        check=True,
        env=env,
    )


def backup_main() -> None:
    parser = argparse.ArgumentParser(
        description="Create and verify a custom-format PostgreSQL backup."
    )
    parser.add_argument(
        "--output-directory",
        type=Path,
        default=Path("backups"),
    )
    args = parser.parse_args()
    path = backup_database(
        database_url=get_settings().database_url,
        output_directory=args.output_directory,
    )
    print(f"Verified backup created: {path}")


def restore_main() -> None:
    parser = argparse.ArgumentParser(
        description="Restore a backup into an existing empty PostgreSQL database."
    )
    parser.add_argument("backup", type=Path)
    args = parser.parse_args()
    database_url = os.environ.get("RESTORE_DATABASE_URL")
    if not database_url:
        parser.error("Set RESTORE_DATABASE_URL to an empty target database URL.")
    restore_database(database_url=database_url, backup_path=args.backup)
    print("Database restore completed.")
