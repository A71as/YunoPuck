"""T6.1: the data dictionary is generated from dbt YAML descriptions + the warehouse's real columns."""
from pathlib import Path

import duckdb
import pytest

REPO_DBT = Path(__file__).resolve().parent.parent / "dbt" / "yunopuck"


@pytest.fixture
def dbt_dir(tmp_path):
    (tmp_path / "models" / "marts").mkdir(parents=True)
    (tmp_path / "seeds").mkdir()
    (tmp_path / "models" / "marts" / "marts.yml").write_text("""
version: 2
models:
  - name: fct_games
    description: One row per game.
    columns:
      - name: game_id
        description: NHL game id.
        tests: [unique]
      - name: winner
""", encoding="utf-8")
    (tmp_path / "models" / "sources.yml").write_text("""
version: 2
sources:
  - name: raw
    schema: raw
    tables:
      - name: play_by_play
        description: Raw payloads.
        columns:
          - name: payload
            description: The JSON as received.
""", encoding="utf-8")
    (tmp_path / "seeds" / "seeds.yml").write_text("""
version: 2
seeds:
  - name: teams
    description: Team registry.
    columns:
      - name: abbrev
        description: Three-letter code.
""", encoding="utf-8")
    return tmp_path


@pytest.fixture
def con():
    c = duckdb.connect()
    c.execute("create schema raw; create schema marts")
    c.execute("create table raw.play_by_play (game_id bigint, payload json)")
    c.execute("create table marts.fct_games (game_id bigint, winner varchar)")
    c.execute("create table marts.teams (abbrev varchar)")
    return c


def test_descriptions_come_from_models_sources_and_seeds(dbt_dir):
    from yunopuck.docs import load_descriptions
    d = load_descriptions(dbt_dir)

    assert d["fct_games"]["description"] == "One row per game."
    assert d["fct_games"]["columns"] == {"game_id": "NHL game id.", "winner": ""}
    assert d["play_by_play"]["columns"]["payload"] == "The JSON as received."
    assert d["teams"]["columns"]["abbrev"] == "Three-letter code."


def test_undocumented_lists_columns_without_a_description(dbt_dir, con):
    from yunopuck.docs import load_descriptions, undocumented
    assert undocumented(con, load_descriptions(dbt_dir)) == [
        "marts.fct_games.winner", "raw.play_by_play.game_id"]


def test_undocumented_reports_a_table_missing_from_yaml(dbt_dir, con):
    from yunopuck.docs import load_descriptions, undocumented
    con.execute("create table marts.mystery (x int)")
    assert "marts.mystery.x" in undocumented(con, load_descriptions(dbt_dir))


def test_render_has_every_table_column_type_and_description(dbt_dir, con):
    from yunopuck.docs import load_descriptions, render
    md = render(con, load_descriptions(dbt_dir))

    assert "## raw" in md and "## marts" in md
    assert "### marts.fct_games" in md and "One row per game." in md
    assert "| `game_id` | BIGINT | NHL game id. |" in md
    assert "| `winner` | VARCHAR | *undocumented* |" in md
    assert md.index("## raw") < md.index("## marts")   # pipeline order: raw, staging, marts


def test_repo_yaml_documents_every_column_it_declares():
    """Every column listed in the project's dbt YAML has a description (the dictionary has no blanks)."""
    from yunopuck.docs import load_descriptions
    blank = [f"{t}.{c}" for t, d in load_descriptions(REPO_DBT).items() for c, text in d["columns"].items() if not text]
    assert blank == []
