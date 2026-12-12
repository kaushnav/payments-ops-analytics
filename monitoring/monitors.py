"""
Assurance monitors: daily checks that a human or an agent can trust.

1. payment_failure_spike: p-chart per partner route and payment method. A day alerts when its failure
   rate is above the trailing-28-day rate + 3 standard errors for that day's volume. Using the binomial
   standard error (not a fixed threshold) means small segments don't alert on noise and big ones
   don't hide real problems.
2. ops_overload: a team's utilisation above 0.90 for 3 days in a row. This leads SLA misses by days,
   so it gives time to add cover.
3. data_freshness: the latest day in the marts is older than expected.

    python monitoring/monitors.py                 # run over the full history, write alerts
    python monitoring/monitors.py --day 2025-06-10
"""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse.duckdb"
OUT = ROOT / "data" / "monitoring_alerts.parquet"


def payment_failure_spike(con, z=3.0, window=28, min_transfers=200):
    d = con.execute("""
        select day, partner_route, payment_method,
               sum(transfers) as n, sum(failed_transfers) as failed
        from fct_daily_payments group by all order by 2, 3, 1""").df()
    out = []
    for (route, method), g in d.groupby(["partner_route", "payment_method"]):
        g = g.sort_values("day").reset_index(drop=True)
        base_f = g.failed.shift(1).rolling(window, min_periods=14).sum()
        base_n = g.n.shift(1).rolling(window, min_periods=14).sum()
        p = base_f / base_n
        ucl = p + z * np.sqrt(p * (1 - p) / g.n)
        rate = g.failed / g.n
        hit = (rate > ucl) & (g.n >= min_transfers)
        for i in np.where(hit)[0]:
            out.append(dict(day=g.day[i], monitor="payment_failure_spike", segment=f"{route}/{method}",
                            value=round(rate[i], 4), threshold=round(ucl[i], 4),
                            message=f"Failure rate {rate[i]:.1%} vs expected <= {ucl[i]:.1%} on {int(g.n[i])} transfers"))
    return out


def ops_overload(con, level=0.90, days=3):
    d = con.execute("select day, team, utilisation from fct_ops_daily order by team, day").df()
    out = []
    for team, g in d.groupby("team"):
        g = g.reset_index(drop=True)
        over = (g.utilisation > level).astype(int)
        run = over.groupby((over != over.shift()).cumsum()).cumsum()
        for i in np.where(run == days)[0]:          # alert on the 3rd consecutive day
            out.append(dict(day=g.day[i], monitor="ops_overload", segment=team,
                            value=round(g.utilisation[i], 3), threshold=level,
                            message=f"{team} utilisation above {level:.0%} for {days} days running"))
    return out


def data_freshness(con, max_lag_days=2, as_of=None):
    latest = con.execute("select max(day) from fct_daily_payments").fetchone()[0]
    as_of = pd.Timestamp(as_of or latest).date()
    lag = (as_of - latest).days
    if lag > max_lag_days:
        return [dict(day=as_of, monitor="data_freshness", segment="fct_daily_payments", value=lag,
                     threshold=max_lag_days, message=f"Latest data is {lag} days old")]
    return []


def run(day=None):
    con = duckdb.connect(str(DB), read_only=True)
    alerts = payment_failure_spike(con) + ops_overload(con) + data_freshness(con)
    con.close()
    df = pd.DataFrame(alerts, columns=["day", "monitor", "segment", "value", "threshold", "message"])
    df["day"] = pd.to_datetime(df["day"]).dt.date
    df = df.sort_values(["day", "monitor", "segment"]).reset_index(drop=True)
    df.to_parquet(OUT, index=False)
    if day:
        df = df[df.day == pd.Timestamp(day).date()]
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    a = ap.parse_args()
    res = run(a.day)
    print(res.to_string(index=False) if len(res) else "No alerts.")
    if not a.day:
        print("\nAlerts per monitor:\n", res.groupby("monitor").size().to_string())
