"""Tests for the agent's tools: correctness against independent SQL, and safety."""
from pathlib import Path
import sys
import duckdb
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent import tools

CASES = yaml.safe_load((ROOT / "agent" / "evals.yml").read_text())["cases"]


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
    yield c
    c.close()


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_tool_matches_independent_sql(case, con):
    out = getattr(tools, case["call"]["tool"])(**case["call"]["args"])
    got = out["rows"][0]["value"]
    expected = con.execute(case["expected_sql"]).fetchone()[0]
    assert got == pytest.approx(expected, rel=1e-6), case["question"]


@pytest.mark.parametrize("bad", [
    dict(metric="transfers; drop table fct_transfers", start_date="2025-01-01", end_date="2025-01-31"),
    dict(metric="transfers", start_date="2025-01-01", end_date="2025-01-31", group_by=["1; select 1"]),
    dict(metric="transfers", start_date="2025-01-01", end_date="2025-01-31", filters={"status": "failed"}),
    dict(metric="transfers", start_date="2025-01-01' or '1'='1", end_date="2025-01-31"),
])
def test_rejects_unsafe_input(bad):
    with pytest.raises(ValueError):
        tools.get_metric(**bad)


def test_filter_values_are_parameterised():
    out = tools.get_metric("transfers", "2025-01-01", "2025-01-31", filters={"corridor": "EUR-GBP' or '1'='1"})
    assert out["rows"][0]["value"] in (0, None)


def test_calls_are_logged():
    tools.list_metrics()
    c = duckdb.connect(str(tools.LOG_DB), read_only=True)
    n = c.execute("select count(*) from agent_calls where tool = 'list_metrics'").fetchone()[0]
    c.close()
    assert n >= 1
