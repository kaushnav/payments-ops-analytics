"""
PySpark version of models/marts/fct_daily_payments.sql, run on the raw Parquet files.

Why it exists: the same transformation written in Spark, for data too large for one machine,
and a parity test (tests/test_spark_parity.py) proving it gives exactly the same numbers as dbt.

    python spark/daily_payments_spark.py
"""
from pathlib import Path
from pyspark.sql import SparkSession, Window, functions as F

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"


def build(spark):
    raw = spark.read.parquet(str(RAW / "synthetic_transfers.parquet"))
    # deduplicate webhook replays: keep the first event per transfer_id (same rule as stg_transfers)
    w = Window.partitionBy("transfer_id").orderBy("created_at")
    t = (raw.withColumn("rn", F.row_number().over(w)).filter("rn = 1").drop("rn")
            .withColumn("valid_completion", F.col("completed_at") >= F.col("created_at"))
            .withColumn("delivery_hours", F.when(F.col("valid_completion"),
                        (F.unix_timestamp("completed_at") - F.unix_timestamp("created_at")) / 3600.0))
            .withColumn("day", F.to_date("created_at")))
    return (t.groupBy("day", "corridor", "partner_route", "payment_method")
             .agg(F.count("*").alias("transfers"),
                  F.sum(F.when(F.col("status") == "completed", 1).otherwise(0)).alias("completed_transfers"),
                  F.sum(F.when(F.col("status") == "failed", 1).otherwise(0)).alias("failed_transfers"),
                  F.sum(F.col("flagged_for_review").cast("int")).alias("flagged_transfers"),
                  F.sum("amount_eur").alias("volume_eur"),
                  F.sum(F.when(F.col("status") == "completed", F.col("fee_eur")).otherwise(0)).alias("revenue_eur"),
                  F.count("delivery_hours").alias("delivered_transfers")))


def session():
    return (SparkSession.builder.master("local[2]").appName("daily_payments")
            .config("spark.sql.session.timeZone", "UTC").config("spark.ui.enabled", "false").getOrCreate())


if __name__ == "__main__":
    spark = session()
    spark.sparkContext.setLogLevel("ERROR")
    df = build(spark)
    df.orderBy("day").show(5)
    print("rows:", df.count())
    spark.stop()
