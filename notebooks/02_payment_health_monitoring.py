# %% [markdown]
# # 2. Payment health: KPI tree, root cause and monitoring
#
# **Question.** In June 2025 the payment success rate dropped. What drove it, would our monitors have caught it
# on day one, and how noisy are those monitors the rest of the time?
#
# **Data.** `fct_daily_payments` (synthetic, built by dbt) and the alerts written by `monitoring/monitors.py`.

# %%
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import duckdb
import yaml
import matplotlib.pyplot as plt

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(ROOT))
from metrics.query import query_metric

con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True})
BLUE, ORANGE, GREY = "#257de0", "#f47230", "#9aa0a6"

# %% [markdown]
# ## 2.1 The KPI tree
# Every metric is defined once in `metrics/kpi_tree.yml`. The tree says which numbers drive which,
# so a change at the top can be traced to the branch that moved.

# %%
tree = yaml.safe_load((ROOT / "metrics/kpi_tree.yml").read_text())["metrics"]

def show(node, depth=0):
    print("    " * depth + f"- {tree[node]['label']} ({node})")
    for child, spec in tree.items():
        if spec.get("parent") == node:
            show(child, depth + 1)

for root in [k for k, v in tree.items() if v.get("parent") is None]:
    show(root)

# %% [markdown]
# ## 2.2 What happened in June?
# Daily success rate overall, then split by partner route.

# %%
daily = query_metric("payment_success_rate", "2025-05-01", "2025-07-15", ["day", "partner_route"], con=con)
overall = query_metric("payment_success_rate", "2025-05-01", "2025-07-15", ["day"], con=con)
fig, ax = plt.subplots(figsize=(8, 3.2))
ax.plot(overall.day, overall.value * 100, color=GREY, lw=2, label="all routes")
for r, c in [("route_a", BLUE), ("route_b", ORANGE)]:
    s = daily[daily.partner_route == r]
    ax.plot(s.day, s.value * 100, color=c, lw=1.4, label=r)
ax.set_ylabel("Success rate (%)"); ax.legend(frameon=False, fontsize=8)
ax.set_title("Success rate fell on route_b only, 10-14 June 2025", loc="left", fontsize=11)
fig.tight_layout(); fig.savefig(ROOT / "reports/figures/success_rate_june.png")

# %% [markdown]
# ## 2.3 Rate or mix?
# A drop in the overall rate can come from a segment getting worse (**rate effect**) or from more traffic
# moving to a weaker segment (**mix effect**). Compare the outage week with the four weeks before.

# %%
def seg(start, end):
    return con.execute("""
        select partner_route, sum(transfers) n, sum(failed_transfers) f
        from fct_daily_payments where day between ? and ? group by 1""", [start, end]).df().set_index("partner_route")

base, out = seg("2025-05-13", "2025-06-09"), seg("2025-06-10", "2025-06-14")
for d in (base, out):
    d["share"] = d.n / d.n.sum(); d["rate"] = d.f / d.n
rate_effect = (out.share * (out.rate - base.rate)).sum()
mix_effect = ((out.share - base.share) * base.rate).sum()
total = out.f.sum() / out.n.sum() - base.f.sum() / base.n.sum()
pd.DataFrame({"failure rate change (pts)": [total * 100, rate_effect * 100, mix_effect * 100]},
             index=["total", "rate effect", "mix effect"]).round(2)

# %% [markdown]
# Nearly all of the change is a **rate effect on route_b**, not a shift in traffic. Failure reasons on route_b
# during the outage were `partner_rejected` and `timeout`, which points to the partner, not to customers.

# %%
con.execute("""
    select failure_reason, count(*) n
    from fct_transfers
    where partner_route = 'route_b' and is_failed and created_date between '2025-06-10' and '2025-06-14'
    group by 1 order by 2 desc""").df()

# %% [markdown]
# ## 2.4 Would the monitor have caught it, and how noisy is it?
# The `payment_failure_spike` monitor is a **p-chart**: for each route and payment method, a day alerts when
# its failure rate is above the trailing 28-day rate plus 3 binomial standard errors. The limit widens on
# low-volume days, so small segments don't alert on noise.

# %%
from monitoring.monitors import run
alerts = run()
spikes = alerts[alerts.monitor == "payment_failure_spike"].copy()
spikes["in_outage"] = spikes.day.astype(str).between("2025-06-10", "2025-06-14")
first_alert = spikes[spikes.in_outage].day.min()
false_alarms = spikes[~spikes.in_outage]
weeks = (pd.Timestamp("2025-12-31") - pd.Timestamp("2024-02-01")).days / 7
print(f"First outage alert: {first_alert} (outage began 2025-06-10)")
print(f"Alerts outside the outage: {len(false_alarms)} over {weeks:.0f} weeks "
      f"= one every {weeks / len(false_alarms):.1f} weeks across 6 segments")
spikes[spikes.in_outage][["day", "segment", "value", "threshold"]]

# %%
g = con.execute("""
    select day, sum(transfers) n, sum(failed_transfers) f from fct_daily_payments
    where partner_route = 'route_b' and payment_method = 'bank_transfer' group by 1 order by 1""").df()
g["day"] = pd.to_datetime(g.day)
g["rate"] = g.f / g.n
p = g.f.shift(1).rolling(28, min_periods=14).sum() / g.n.shift(1).rolling(28, min_periods=14).sum()
g["ucl"] = p + 3 * np.sqrt(p * (1 - p) / g.n)
s = g[(g.day >= "2025-04-01") & (g.day <= "2025-08-31")]
fig, ax = plt.subplots(figsize=(8, 3.2))
ax.plot(s.day, s.rate * 100, color=ORANGE, lw=1.2, label="daily failure rate")
ax.plot(s.day, s.ucl * 100, color="#666", lw=1, ls="--", label="upper control limit")
hit = s[s.rate > s.ucl]
ax.scatter(hit.day, hit.rate * 100, color=ORANGE, s=30, zorder=3, edgecolor="white", label="alert")
ax.set_ylabel("Failure rate (%)"); ax.legend(frameon=False, fontsize=8)
ax.set_title("p-chart: route_b, bank transfers", loc="left", fontsize=11)
fig.tight_layout(); fig.savefig(ROOT / "reports/figures/p_chart_route_b.png")

# %% [markdown]
# ## Recommendation
#
# - **Root cause:** the June drop was a partner problem on route_b (rate effect, partner-side failure reasons),
#   not a change in customer mix. The fix is commercial and technical with the partner, plus failover.
# - **Detection:** the p-chart alerts on the **first day** of the outage. Running it hourly instead of daily
#   would cut detection to hours. At about one false alarm every 5–6 weeks across six segments it is quiet enough that people will act on it.
# - **Next control:** automatic re-routing to route_a when the route_b alert fires on two consecutive hours,
#   with this monitor as the trigger and a human approving the switch.
#
# - **Fix a weakness:** the baseline includes the outage days themselves, so the limit rose from 3.4% to 7.2% over the
#   five days. Excluding days that already alerted from the baseline stops a long incident from hiding itself.
#
# *Limits:* synthetic data with one clean outage; real failures are messier (partial outages, corridor-specific).
