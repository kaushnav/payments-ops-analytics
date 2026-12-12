"""The PySpark job must produce exactly the same daily aggregates as the dbt model."""
from pathlib import Path
import sys
import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
pyspark = pytest.importorskip("pyspark")
from spark.daily_payments_spark import build, session

KEYS = ["day", "corridor", "partner_route", "payment_method"]
COLS = ["transfers", "completed_transfers", "failed_transfers", "flagged_transfers", "delivered_transfers",
        "volume_eur", "revenue_eur"]


def test_spark_matches_dbt():
    spark = session()
    s = build(spark).toPandas()
    spark.stop()
    con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
    d = con.execute(f"select {', '.join(KEYS + COLS)} from fct_daily_payments").df()
    con.close()
    for df in (s, d):
        df["day"] = pd.to_datetime(df["day"]).dt.date
    m = d.merge(s, on=KEYS, suffixes=("_dbt", "_spark"), how="outer", indicator=True)
    assert (m["_merge"] == "both").all(), "row sets differ"
    for c in COLS:
        assert (m[f"{c}_dbt"] - m[f"{c}_spark"]).abs().max() < 1e-6, c
