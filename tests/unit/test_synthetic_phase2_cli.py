from pathlib import Path

from transettle.synthetic.cli import _timezone_aware_iso, build_parser, main


def test_seed_start_and_end_are_required():
    parser = build_parser()

    try:
        parser.parse_args(["generate"])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("expected argparse to reject missing required values")


def test_timezone_parser_requires_timezone():
    assert _timezone_aware_iso("2026-12-17T00:00:00Z").tzinfo is not None

    try:
        _timezone_aware_iso("2026-12-17T00:00:00")
    except Exception:
        pass
    else:
        raise AssertionError("expected naive timestamp rejection")


def test_generate_cli_publishes_run(tmp_path: Path):
    result = main(
        [
            "generate",
            "--seed",
            "2026",
            "--start",
            "2026-12-17T00:00:00Z",
            "--end",
            "2026-12-18T00:00:00Z",
            "--count",
            "3",
            "--output",
            str(tmp_path),
        ]
    )

    assert result == 0
    run_dirs = [path for path in tmp_path.iterdir() if path.is_dir()]
    assert len(run_dirs) == 1
    assert (run_dirs[0] / "manifest.json").is_file()


def test_existing_run_requires_force(tmp_path: Path):
    arguments = [
        "generate",
        "--seed",
        "2026",
        "--start",
        "2026-12-17T00:00:00Z",
        "--end",
        "2026-12-18T00:00:00Z",
        "--count",
        "3",
        "--output",
        str(tmp_path),
    ]

    assert main(arguments) == 0
    assert main(arguments) == 2
    assert main([*arguments, "--force"]) == 0
