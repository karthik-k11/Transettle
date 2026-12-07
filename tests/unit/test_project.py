
def test_transettle_package_imports():
    import transettle

    assert transettle is not None


def test_project_name():
    from pathlib import Path

    project_file = Path(__file__).resolve().parents[2] / "pyproject.toml"

    assert project_file.exists()
    assert 'name = "transettle"' in project_file.read_text(encoding="utf-8")
