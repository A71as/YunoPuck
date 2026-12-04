"""T3.5: the dbt SQL is lint-clean and the project parses with no warehouse and no credentials (what CI runs)."""
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent / "dbt" / "yunopuck"


def test_dbt_sql_passes_sqlfluff(monkeypatch):
    from sqlfluff.core import FluffConfig, Linter

    monkeypatch.chdir(PROJECT)  # the .sqlfluff config resolves macros relative to the project
    config = FluffConfig.from_path(str(PROJECT))
    result = Linter(config=config).lint_paths(("models", "tests", "macros"))
    records = result.as_records()
    problems = [
        f"{r['filepath']}:{v['start_line_no']} {v['code']} {v['description']}"
        for r in records
        for v in r["violations"]
    ]
    assert len(records) >= 13, "sqlfluff found too few SQL files; check the paths"
    assert not problems, "sqlfluff violations:\n" + "\n".join(problems)


def test_dbt_parse_needs_no_warehouse(tmp_path, monkeypatch):
    from dbt.cli.main import dbtRunner

    missing = tmp_path / "no_such_dir" / "warehouse.duckdb"
    monkeypatch.setenv("YUNOPUCK_WAREHOUSE", str(missing))
    result = dbtRunner().invoke([
        "parse", "--project-dir", str(PROJECT), "--profiles-dir", str(PROJECT),
        "--target-path", str(tmp_path / "target"), "--log-path", str(tmp_path / "logs"), "--quiet",
    ])
    assert result.success, result.exception
    assert not missing.parent.exists(), "dbt parse must not create a warehouse"
    assert (tmp_path / "target" / "manifest.json").exists()
