# %% [markdown]
# # 4. Unit economics by acquisition channel
#
# **Question.** Which acquisition channels pay back, and how fast? Where should the next euro of marketing go?
#
# **Definitions.**
# - *Revenue* = fees on completed transfers (`fct_transfers.revenue_eur`).
# - *CAC* = acquisition cost per customer (`dim_customers.acquisition_cost_eur`; organic = 0).
# - *12-month revenue* = revenue in a customer's first 12 months, for customers who signed up Jan–Jun 2024
#   (the only cohorts with 12 full months of history).
# - *Payback month* = first month in which cumulative revenue per customer exceeds CAC.
#
# This is gross revenue, before cost to serve (support, payment processing), so it is an upper bound on value.

# %%
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
import matplotlib.pyplot as plt

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True})

m = con.execute("""
    with cohort as (
        select customer_id, acquisition_channel, acquisition_cost_eur, signed_up_at
        from dim_customers where signed_up_at < '2024-07-01'
    )
    select c.acquisition_channel as channel,
           date_diff('month', c.signed_up_at, t.created_at) as month_n,
           sum(t.revenue_eur) as revenue
    from cohort c join fct_transfers t using (customer_id)
    where t.created_at < c.signed_up_at + interval 12 month
    group by all""").df()
size = con.execute("""
    select acquisition_channel as channel, count(*) customers, avg(acquisition_cost_eur) cac
    from dim_customers where signed_up_at < '2024-07-01' group by 1""").df().set_index("channel")

curve = m.pivot_table(index="month_n", columns="channel", values="revenue", aggfunc="sum").fillna(0).cumsum()
curve = curve / size.customers                      # cumulative revenue per customer
summary = size.copy()
summary["revenue_12m"] = curve.iloc[-1]
summary["ltv_to_cac"] = summary.revenue_12m / summary.cac.replace(0, np.nan)
summary["payback_month"] = [next((int(i) + 1 for i, v in curve[ch].items() if v >= summary.cac[ch]), None)
                            if summary.cac[ch] > 0 else 0 for ch in summary.index]
summary.sort_values("ltv_to_cac", ascending=False).round(2)

# %%
fig, ax = plt.subplots(figsize=(7, 3.4))
colors = {"organic": "#9aa0a6", "referral": "#257de0", "partnerships": "#2ca58d", "paid_search": "#f47230", "paid_social": "#8e44ad"}
for ch in curve:
    ax.plot(curve.index + 1, curve[ch], color=colors[ch], lw=2, label=ch)
    if summary.cac[ch] > 0:
        ax.axhline(summary.cac[ch], color=colors[ch], lw=.8, ls=":")
ax.set_xlabel("Months since signup"); ax.set_ylabel("Cumulative revenue per customer (EUR)")
ax.set_title("Revenue per customer vs acquisition cost (dotted)", loc="left", fontsize=11)
ax.legend(frameon=False, fontsize=8, ncol=3)
fig.tight_layout(); fig.savefig(ROOT / "reports/figures/payback_curves.png")

# %% [markdown]
# ## Recommendation
#
# - **Referral is the standout:** lowest CAC, most active customers, paid back in the first month (LTV/CAC ~8.5 on
#   12-month gross revenue). It is the first place to add budget, for example a larger referral reward.
# - **Paid search and partnerships** pay back in about 3 months: healthy, keep funding.
# - **Paid social barely pays back** (about 12 months, LTV/CAC ~1.0) because those customers transfer about half as
#   often. On gross revenue it breaks even; after cost to serve it likely loses money. Cut it back or retarget it,
#   and set a **payback ceiling of ~6 months** per channel as a guardrail for marketing spend.
# - **Next step:** subtract cost to serve (support cases per customer from `fct_cases`, payment costs) to get
#   contribution margin, and check whether the channel ranking survives. A channel that brings customers
#   who generate more support cases can look good on revenue and bad on margin.
#
# *Limits:* synthetic data; revenue per customer is assumed to be similar across channels, which real data rarely shows.
