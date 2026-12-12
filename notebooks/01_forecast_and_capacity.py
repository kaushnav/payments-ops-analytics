# %% [markdown]
# # 1. Case-volume forecast and capacity plan
#
# **Question.** Operations teams (KYC verification, financial-crime alerts, payment issues) staff
# from a lagged average of past workload. Service levels drop in growth and peak periods.
# Can a forecast plan capacity better, and how many hours do we need for January–February 2026?
#
# **Data.** `fct_ops_daily` (synthetic, built by dbt): cases created, workload hours, scheduled hours, SLA.
#
# **Approach.**
# 1. Show why utilisation is the lever: the relationship between utilisation and SLA.
# 2. Compare forecasting methods on a hold-out period (Oct–Dec 2025) and a rolling backtest.
# 3. Turn the best forecast into scheduled hours at a target utilisation, and compare with the current method.

# %%
from pathlib import Path
import sys
import warnings
import numpy as np
import pandas as pd
import duckdb
import matplotlib.pyplot as plt
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX

warnings.filterwarnings("ignore")
ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(ROOT))
con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True})
BLUE, ORANGE, GREY = "#257de0", "#f47230", "#9aa0a6"

ops = con.execute("select * from fct_ops_daily order by team, day").df()
ops["day"] = pd.to_datetime(ops["day"])
ops.groupby("team")[["cases_created", "workload_hours", "scheduled_hours"]].mean().round(1)

# %% [markdown]
# ## 1.1 Why utilisation matters
# Weekly SLA attainment against weekly utilisation, all teams. Each dot is one team-week.

# %%
wk = (ops.assign(week=ops.day.dt.to_period("W").dt.start_time)
         .groupby(["team", "week"])[["workload_hours", "productive_hours", "closed_within_sla", "cases_closed"]].sum())
wk["utilisation"] = wk.workload_hours / wk.productive_hours
wk["sla"] = wk.closed_within_sla / wk.cases_closed
wk = wk.reset_index()
bins = pd.cut(wk.utilisation, [0, .75, .8, .85, .9, .95, 2])
by_band = wk.groupby(bins, observed=True).agg(team_weeks=("sla", "size"), median_sla=("sla", "median")).round(3)

fig, ax = plt.subplots(figsize=(7, 3.6))
for team, c in zip(["kyc", "fincrime", "payment_ops"], [BLUE, ORANGE, GREY]):
    s = wk[wk.team == team]
    ax.scatter(s.utilisation, s.sla * 100, s=14, color=c, alpha=.7, label=team)
ax.axvline(.85, color="#666", ls="--", lw=1)
ax.set_xlabel("Weekly utilisation"); ax.set_ylabel("SLA attainment (%)")
ax.set_title("SLA falls quickly once utilisation passes ~0.85", loc="left", fontsize=11)
ax.legend(frameon=False, fontsize=8)
fig.tight_layout(); fig.savefig(ROOT / "reports/figures/utilisation_vs_sla.png")
by_band

# %% [markdown]
# **Reading it.** Below about 0.85 utilisation, SLA stays high; above it, queues build and SLA falls fast.
# This is standard queueing behaviour: waiting time grows non-linearly as a team approaches full load.
# So the plan should target **0.80**, leaving headroom for day-to-day noise.

# %% [markdown]
# ## 1.2 Forecasting daily cases
# Candidates, each forecasting daily cases created per team:
# - **Current method**: mean of the 8 weeks that ended 6 weeks ago, times a weekday factor (how staffing is planned today).
# - **Seasonal naive**: same weekday last week.
# - **Holt-Winters**: exponential smoothing with damped trend and weekly seasonality, on log volume.
# - **SARIMA** (1,1,1)(1,0,1,7) on log volume.
#
# Error metric: **WAPE** (sum of absolute errors / sum of actuals). It is robust to low-volume days,
# unlike MAPE, and reads as "% of volume we got wrong".

# %%
def wape(actual, pred):
    return np.abs(actual - pred).sum() / actual.sum()


def current_method(hist, horizon_index):
    """Mean of weeks 6-14 before each target day, times weekday factor (planning lag of 6 weeks)."""
    full = hist.reindex(hist.index.union(horizon_index))
    dow = hist.groupby(hist.index.dayofweek).mean() / hist.mean()
    lagged = full.rolling(56, min_periods=7).mean().shift(42)
    # only history known at plan time: values 42+ days before the target
    return (lagged.loc[horizon_index] * dow.reindex(horizon_index.dayofweek).values).values


def forecast(series, horizon, method):
    idx = pd.date_range(series.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    y = np.log1p(series)
    if method == "seasonal_naive":
        return np.tile(series.values[-7:], horizon // 7 + 1)[:horizon]
    if method == "current_method":
        return current_method(series, idx)
    if method == "holt_winters":
        m = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add", seasonal_periods=7).fit()
        return np.expm1(m.forecast(horizon).values)
    if method == "sarima":
        m = SARIMAX(y, order=(1, 1, 1), seasonal_order=(1, 0, 1, 7)).fit(disp=False)
        return np.expm1(m.forecast(horizon).values)


METHODS = ["current_method", "seasonal_naive", "holt_winters", "sarima"]
series = {t: g.set_index("day").cases_created.asfreq("D") for t, g in ops.groupby("team")}

# Rolling-origin backtest: 6 folds, each forecasting the next 28 days from a different cut-off.
cutoffs = pd.date_range("2025-06-01", "2025-11-01", freq="MS")
rows = []
for team, s in series.items():
    for cut in cutoffs:
        train, test = s[s.index < cut], s[(s.index >= cut) & (s.index < cut + pd.Timedelta(days=28))]
        for meth in METHODS:
            rows.append((team, cut.date(), meth, wape(test.values, forecast(train, len(test), meth))))
bt = pd.DataFrame(rows, columns=["team", "cutoff", "method", "wape"])
summary = bt.pivot_table(index="method", columns="team", values="wape", aggfunc="mean")
summary["all_teams"] = summary.mean(axis=1)
summary.sort_values("all_teams").style.format("{:.1%}")

# %% [markdown]
# ## 1.3 Hold-out check: October–December 2025
# Train Holt-Winters on data up to 30 September and forecast the whole quarter (up to 13 weeks ahead).
# The current method is a rolling plan made 6 weeks ahead, so it is scored the way it is used: each day's
# plan uses only data from 6+ weeks earlier. That gives it an advantage, which makes the comparison conservative.

# %%
cut = pd.Timestamp("2025-10-01")
fig, axes = plt.subplots(3, 1, figsize=(8, 7), sharex=True)
hold = []
for ax, (team, s) in zip(axes, series.items()):
    train, test = s[s.index < cut], s[s.index >= cut]
    hw = forecast(train, len(test), "holt_winters")
    cm = current_method(s, test.index)          # rolling 6-weeks-ahead plan, uses only data 42+ days old
    hold.append((team, wape(test.values, hw), wape(test.values, cm)))
    ax.plot(s[s.index >= "2025-08-01"], color=GREY, lw=1, label="actual")
    ax.plot(test.index, hw, color=BLUE, lw=1.6, label="Holt-Winters")
    ax.plot(test.index, cm, color=ORANGE, lw=1.6, label="current method")
    ax.set_title(team, loc="left", fontsize=10)
axes[0].legend(frameon=False, fontsize=8, ncol=3)
fig.tight_layout(); fig.savefig(ROOT / "reports/figures/forecast_holdout.png")
pd.DataFrame(hold, columns=["team", "wape_holt_winters", "wape_current_method"]).set_index("team").style.format("{:.1%}")

# %% [markdown]
# **Reading it.** A single forecast made up to 13 weeks ahead does *not* beat the 6-week rolling plan here
# (for financial-crime alerts, 17.8% vs 16.5% WAPE): error grows with the horizon, and a long forecast misses
# turning points in the trend. Compare that with the 28-day backtest in 1.2, where the forecast wins clearly.
# The lesson is about **how** to use the forecast: **re-forecast weekly** so each plan is only a few weeks ahead.
# That is what the capacity plan below assumes.

# %% [markdown]
# ## 1.4 Capacity plan for January–February 2026
# Scheduled hours needed = forecast cases × average handling time ÷ (85% occupancy × 80% target utilisation).
# Handling time is the trailing 8-week average per team. The current method's plan is shown for comparison.

# %%
H = 59  # 1 Jan - 28 Feb 2026
plan_rows = []
for team, s in series.items():
    g = ops[ops.team == team].set_index("day")
    aht_h = g.workload_hours[-56:].sum() / g.cases_created[-56:].sum()
    idx = pd.date_range("2026-01-01", periods=H, freq="D")
    m = ExponentialSmoothing(np.log1p(s), trend="add", damped_trend=True, seasonal="add", seasonal_periods=7).fit()
    fc = np.expm1(m.forecast(H).values)
    resid_sd = np.std(np.log1p(s.values[-120:]) - np.log1p(m.fittedvalues.values[-120:]))
    fc_p90 = fc * np.exp(1.28 * resid_sd)              # 90th percentile day, for peak cover
    need = fc * aht_h / (.85 * .80)
    cm = current_method(s, idx) * aht_h / (.85 * .80)
    plan_rows.append(pd.DataFrame(dict(day=idx, team=team, forecast_cases=fc, forecast_cases_p90=fc_p90,
                                       hours_needed=need, hours_current_method=cm)))
plan = pd.concat(plan_rows)
plan["week"] = plan.day.dt.to_period("W").dt.start_time
weekly_plan = plan.groupby(["team", "week"])[["forecast_cases", "hours_needed", "hours_current_method"]].sum()
weekly_plan["gap_hours"] = weekly_plan.hours_needed - weekly_plan.hours_current_method
weekly_plan["gap_fte"] = weekly_plan.gap_hours / (5 * 7.5)       # 37.5h working week
plan.to_csv(ROOT / "reports/capacity_plan_2026q1.csv", index=False)
weekly_plan.round(1).head(12)

# %%
totals = weekly_plan.groupby("team")[["hours_needed", "hours_current_method", "gap_hours"]].sum()
totals["gap_fte_avg"] = totals.gap_hours / (len(weekly_plan) / 3) / 37.5
totals.round(1)

# %% [markdown]
# ## Recommendation
#
# - **Plan from a short-horizon forecast that is refreshed weekly, not from lagged averages.** Over 28-day horizons
#   (1.2), Holt-Winters and SARIMA beat the current method for financial-crime alerts, the biggest team
#   (12.9% → about 9.3% WAPE), slightly for KYC, and tie for payment operations, whose low daily volumes are mostly noise.
#   Over a 13-week horizon (1.3) the advantage disappears, so the forecast only pays off if it is re-run weekly.
#   I use Holt-Winters: within half a point of SARIMA, and easier to explain and maintain.
# - **Staff to 80% utilisation.** Weeks above ~85% are where SLA breaks (1.1).
# - **For January–February 2026**, the financial-crime team needs about **2.5 more FTE** than the current method
#   would schedule (about 840 hours over the period); KYC and payment operations are within 0.1 FTE.
#   Fill the gap with overtime or temporary cover first, and re-forecast weekly.
# - **Track forecast accuracy (WAPE) as a KPI**, so the plan is trusted and the model is retrained when it drifts.
#
# *Limits:* synthetic data; handling time assumed stable; arrivals don't react to SLA. With real data I'd add
# holiday effects and model handling time by case type and agent tenure.
