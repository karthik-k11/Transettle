from pathlib import Path
from subprocess import CompletedProcess

from transettle.db import maintenance


def test_postgres_client_credentials_are_not_command_arguments():
    args, env = maintenance._client_connection(
        "postgresql+psycopg://transettle:example-password@localhost:5432/transettle"
    )

    assert "--host" in args
    assert "localhost" in args
    assert "example-password" not in args
    assert env["PGPASSWORD"] == "example-password"


def test_backup_creates_archive_and_checks_its_contents(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        maintenance.shutil,
        "which",
        lambda name: f"C:\\PostgreSQL\\bin\\{name}.exe",
    )

    def run(command, **kwargs):
        calls.append(command)
        if command[0].endswith("pg_dump.exe"):
            archive = Path(command[command.index("--file") + 1])
            archive.write_bytes(b"custom-format backup")
        return CompletedProcess(command, 0)

    monkeypatch.setattr(maintenance.subprocess, "run", run)
    result = maintenance.backup_database(
        database_url="postgresql+psycopg://user:pass@localhost:5432/transettle",
        output_directory=tmp_path,
    )

    assert result.is_file()
    assert result.read_bytes() == b"custom-format backup"
    assert calls[0][0].endswith("pg_dump.exe")
    assert calls[1][0].endswith("pg_restore.exe")
    assert calls[1][1] == "--list"
    assert list(tmp_path.iterdir()) == [result]
