"""
Generate a SYNTHETIC dataset for a cross-border money transfer platform, 2024-01-01 to 2025-12-31.
Every table is prefixed `synthetic_` so nobody mistakes it for real data.

Story baked into the data (so the analyses have something real to find):
* Steady growth with weekly and yearly seasonality (December and summer peaks).
* Operations workload: KYC verification, financial-crime alerts and payment-issue tickets,
  handled by agents whose staffing lags demand, so service levels drop in peak weeks.
* 10-14 June 2025: partner bank "route_b" has an outage and its failure rate jumps.
* 1 Sep - 15 Oct 2025: an A/B test of "instant bank verification" at signup
  (small lift in first-transfer conversion, no change in fraud-review rate).

Run: python data_gen/generate.py   (writes Parquet files to data/raw/)
"""
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb

SEED = 2024
START, END = pd.Timestamp("2024-01-01"), pd.Timestamp("2025-12-31")
OUTAGE = (pd.Timestamp("2025-06-10"), pd.Timestamp("2025-06-14"))
EXPERIMENT = (pd.Timestamp("2025-09-01"), pd.Timestamp("2025-10-15"))
OUT = Path(__file__).resolve().parents[1] / "data" / "raw"
rng = np.random.default_rng(SEED)

DAYS = pd.date_range(START, END, freq="D")
T = np.arange(len(DAYS))
WEEKLY = np.array([1.05, 1.0, 1.0, 1.02, 1.15, 0.85, 0.75])           # Mon..Sun
YEARLY = 1 + 0.12 * np.cos(2 * np.pi * (DAYS.dayofyear.values - 350) / 365) \
           + 0.06 * np.cos(2 * np.pi * (DAYS.dayofyear.values - 200) / 182)
TREND = np.exp(np.log(2.1) * T / len(DAYS))                            # ~2.1x growth over two years

COUNTRIES = ["FR", "DE", "ES", "IT", "NL", "GB", "IE", "PL"]
CHANNELS = {"organic": 0, "referral": 60, "paid_search": 140, "paid_social": 190, "partnerships": 110}  # CAC in EUR
CHANNEL_ACTIVITY = {"organic": 1.2, "referral": 1.35, "paid_search": 1.0, "paid_social": .55, "partnerships": .85}
CORRIDORS = {  # corridor: (weight, median hours to arrive, typical amount EUR)
    "EUR-GBP": (.22, 2, 600), "GBP-EUR": (.18, 2, 550), "EUR-INR": (.14, 20, 450), "EUR-USD": (.14, 6, 900),
    "USD-EUR": (.08, 8, 1100), "GBP-INR": (.10, 22, 400), "EUR-BRL": (.07, 30, 350), "EUR-PLN": (.07, 3, 300),
}


def customers():
    daily = rng.poisson(60 * TREND * WEEKLY[DAYS.dayofweek.values] * YEARLY)
    n = daily.sum()
    signup = np.repeat(DAYS.values, daily) + (rng.uniform(0, 86400, n) * 1e9).astype("timedelta64[ns]")
    chan = rng.choice(list(CHANNELS), n, p=[.35, .15, .2, .2, .1])
    cac = np.array([CHANNELS[c] for c in chan]) * rng.uniform(.7, 1.3, n)
    df = pd.DataFrame(dict(
        customer_id=[f"C{i:07d}" for i in range(1, n + 1)],
        signed_up_at=signup,
        country=rng.choice(COUNTRIES, n, p=[.2, .18, .1, .1, .1, .2, .05, .07]),
        segment=rng.choice(["personal", "business"], n, p=[.88, .12]),
        acquisition_channel=chan,
        acquisition_cost_eur=cac.round(2),
    ))
    # A/B test: new customers in the window are randomised 50/50
    in_test = (df.signed_up_at >= EXPERIMENT[0]) & (df.signed_up_at < EXPERIMENT[1] + pd.Timedelta(days=1))
    df["experiment_variant"] = np.where(in_test, rng.choice(["control", "instant_verification"], n), None)
    return df


def transfers(cust):
    lam = 1500 * TREND * WEEKLY[DAYS.dayofweek.values] * YEARLY
    daily = rng.poisson(lam)
    n = daily.sum()
    day = np.repeat(DAYS.values, daily)
    created = day + (rng.normal(13, 4, n).clip(0, 23.99) * 3600e9).astype("timedelta64[ns]")
    # pick a customer who had already signed up (customers are sorted by signup time),
    # weighted by how active customers from their acquisition channel tend to be
    signed = cust.signed_up_at.values
    n_avail = np.maximum(np.searchsorted(signed, created), 1)
    w = cust.acquisition_channel.map(CHANNEL_ACTIVITY).values * rng.lognormal(0, .6, len(cust))
    cumw = np.cumsum(w)
    idx = np.minimum(np.searchsorted(cumw, rng.random(n) * cumw[n_avail - 1]), n_avail - 1)
    cust_id = cust.customer_id.values[idx]
    seg = cust.segment.values[idx]

    names = list(CORRIDORS)
    corridor = rng.choice(names, n, p=[CORRIDORS[c][0] for c in names])
    median_h = np.array([CORRIDORS[c][1] for c in corridor])
    typical = np.array([CORRIDORS[c][2] for c in corridor]) * np.where(seg == "business", 6, 1)
    amount = (typical * rng.lognormal(0, .8, n)).round(2)
    fee = (amount * rng.uniform(.004, .007, n) + .5).round(2)
    method = rng.choice(["bank_transfer", "card", "balance"], n, p=[.55, .3, .15])
    route = np.where(rng.random(n) < .45, "route_b", "route_a")

    fail_p = np.where(method == "card", .025, .015) + np.where(route == "route_b", .004, 0)
    outage = (route == "route_b") & (day >= OUTAGE[0].to_datetime64()) & (day <= OUTAGE[1].to_datetime64())
    fail_p = np.where(outage, .18, fail_p)
    u = rng.random(n)
    status = np.select([u < fail_p, u < fail_p + .015, u < fail_p + .015 + .004],
                       ["failed", "cancelled", "refunded"], "completed")
    reason_pool = np.array(["insufficient_funds", "partner_rejected", "compliance_hold", "invalid_details", "timeout"])
    reason = np.where(status == "failed",
                      np.where(outage, rng.choice(["partner_rejected", "timeout"], n),
                               rng.choice(reason_pool, n, p=[.35, .15, .1, .3, .1])), None)
    hours = median_h * rng.lognormal(0, .7, n) * np.where(outage, 3, 1)
    completed_at = np.where(status == "completed", created + (hours * 3600e9).astype("timedelta64[ns]"),
                            np.datetime64("NaT", "ns"))
    flagged = rng.random(n) < (.03 + .02 * (amount > 5000))
    return pd.DataFrame(dict(
        transfer_id=[f"T{i:08d}" for i in range(1, n + 1)], customer_id=cust_id, created_at=created,
        corridor=corridor, payment_method=method, partner_route=route, amount_eur=amount, fee_eur=fee,
        status=status, failure_reason=reason, completed_at=completed_at, flagged_for_review=flagged,
    ))


def first_transfers_for_experiment(cust, start_id):
    """Guarantee the A/B test has a clean first-transfer outcome within 24h of signup."""
    t = cust[cust.experiment_variant.notna()].copy()
    p = np.where(t.experiment_variant == "control", .41, .445)
    conv = rng.random(len(t)) < p
    t = t[conv]
    n = len(t)
    created = t.signed_up_at.values + (rng.uniform(.2, 23.5, n) * 3600e9).astype("timedelta64[ns]")
    amount = (500 * rng.lognormal(0, .8, n)).round(2)
    flagged = rng.random(n) < .031          # same fraud-review rate in both arms
    return pd.DataFrame(dict(
        transfer_id=[f"T{i:08d}" for i in range(start_id, start_id + n)], customer_id=t.customer_id.values,
        created_at=created, corridor="EUR-GBP", payment_method="bank_transfer", partner_route="route_a",
        amount_eur=amount, fee_eur=(amount * .005 + .5).round(2), status="completed", failure_reason=None,
        completed_at=created + np.timedelta64(2, "h"), flagged_for_review=flagged,
    ))


def build_cases(cust, tr):
    kyc = cust.sample(frac=.3, random_state=SEED)
    fin = tr[tr.flagged_for_review]
    pay = tr[tr.status == "failed"].sample(frac=.4, random_state=SEED)
    parts = [
        pd.DataFrame(dict(case_type="kyc_verification", team="kyc", customer_id=kyc.customer_id.values,
                          transfer_id=None, created_at=kyc.signed_up_at.values, aht=9.0)),
        pd.DataFrame(dict(case_type="fincrime_alert", team="fincrime", customer_id=fin.customer_id.values,
                          transfer_id=fin.transfer_id.values, created_at=fin.created_at.values, aht=22.0)),
        pd.DataFrame(dict(case_type="payment_issue", team="payment_ops", customer_id=pay.customer_id.values,
                          transfer_id=pay.transfer_id.values, created_at=pay.created_at.values, aht=14.0)),
    ]
    c = pd.concat(parts, ignore_index=True).sort_values("created_at", ignore_index=True)
    c["handling_minutes"] = (c.aht * rng.lognormal(0, .45, len(c))).round(1)
    c["d"] = c.created_at.dt.normalize()
    return c


def staffing(c):
    """Scheduled agent hours per team per day, planned the 'old way': the average workload of
    weeks 6-14 ago, adjusted for weekday. It under-reacts to growth and seasonal peaks."""
    work = (c.groupby(["team", "d"]).handling_minutes.sum() / 60).unstack(0).reindex(DAYS).fillna(0)
    dow = work.groupby(work.index.dayofweek).mean() / work.mean()
    rows = []
    for team in work:
        w = work[team]
        lagged = w.rolling(56, min_periods=7).mean().shift(42).bfill()
        plan = lagged * dow[team].reindex(w.index.dayofweek).values / (.85 * .80)   # target 80% occupancy
        hours = (plan * rng.uniform(.95, 1.05, len(plan))).round(1)
        rows.append(pd.DataFrame(dict(work_date=w.index.date, team=team, scheduled_hours=hours.values,
                                      agents_scheduled=np.ceil(hours.values / 7.5).astype(int))))
    return pd.concat(rows, ignore_index=True)


def cases(c, staff):
    load = (c.groupby(["d", "team"]).handling_minutes.sum() / 60).rename("work_h").reset_index()
    s = staff.assign(d=pd.to_datetime(staff.work_date))
    load = load.merge(s, on=["d", "team"])
    load["util"] = load.work_h / (load.scheduled_hours * .85)
    # carry-over: an overloaded day pushes work into the following days
    load = load.sort_values(["team", "d"])
    load["backlog_pressure"] = load.groupby("team").util.transform(lambda u: u.rolling(5, min_periods=1).mean())
    c = c.merge(load[["d", "team", "backlog_pressure"]], on=["d", "team"], how="left")
    rho = c.backlog_pressure.clip(upper=.93)
    wait_h = rng.gamma(2, .6, len(c)) * (1 / (1 - rho)) * np.where(c.team == "fincrime", 1.5, 1)
    c["closed_at"] = c.created_at + pd.to_timedelta(wait_h + c.handling_minutes / 60, unit="h")
    c.loc[c.closed_at > END + pd.Timedelta(days=1), "closed_at"] = pd.NaT    # still open at extract time
    c["outcome"] = np.select(
        [c.case_type == "kyc_verification", c.case_type == "fincrime_alert"],
        [rng.choice(["approved", "rejected", "more_info"], len(c), p=[.86, .04, .1]),
         rng.choice(["cleared", "escalated", "blocked"], len(c), p=[.9, .07, .03])],
        rng.choice(["resolved", "refunded"], len(c), p=[.8, .2]))
    c["qa_score"] = np.where(rng.random(len(c)) < .1, rng.normal(88, 7, len(c)).clip(40, 100).round(), np.nan)
    c["case_id"] = [f"K{i:08d}" for i in range(1, len(c) + 1)]
    c["agent_id"] = [f"{t[:3].upper()}{a:03d}" for t, a in zip(c.team, rng.integers(1, 40, len(c)))]
    return c[["case_id", "case_type", "team", "customer_id", "transfer_id", "created_at", "closed_at",
              "handling_minutes", "outcome", "qa_score", "agent_id"]]


def inject_defects(tr):
    """Defects the dbt tests should catch and staging should handle."""
    dup = tr.sample(30, random_state=1)                              # duplicated events
    tr = pd.concat([tr, dup], ignore_index=True)
    bad = tr[tr.status == "completed"].sample(12, random_state=2).index
    tr.loc[bad, "completed_at"] = tr.loc[bad, "created_at"] - pd.Timedelta(hours=1)  # clock skew
    return tr


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cust = customers()
    tr = transfers(cust)
    tr = pd.concat([tr, first_transfers_for_experiment(cust, len(tr) + 1)], ignore_index=True)
    raw_cases = build_cases(cust, tr)
    staff = staffing(raw_cases)
    cs = cases(raw_cases, staff)
    tr = inject_defects(tr)
    con = duckdb.connect()
    for name, df in dict(customers=cust, transfers=tr, ops_cases=cs, ops_staffing=staff).items():
        for col in df.select_dtypes("datetime64[ns]").columns:   # microseconds: readable by Spark as well as DuckDB
            df[col] = df[col].astype("datetime64[us]")
        con.register("df", df)
        con.execute(f"COPY df TO '{OUT / ('synthetic_' + name + '.parquet')}' (FORMAT parquet)")
        con.unregister("df")
        print(f"synthetic_{name:<14} {len(df):>10,} rows")


if __name__ == "__main__":
    main()
