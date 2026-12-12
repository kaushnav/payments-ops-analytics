# %% [markdown]
# # 3. A/B test: instant bank verification at signup
#
# **Question.** From 1 September to 15 October 2025, new customers were randomly given either the current signup
# or *instant bank verification*. Did it raise **activation** (a first transfer within 24 hours of signup)
# without raising the **fraud-review rate** on those first transfers? Should we ship it?
#
# **Plan written before the test (the decision rule):**
# - Primary metric: 24-hour activation. Guardrail: share of first transfers flagged for fraud review.
# - Ship if P(variant better) > 95%, the expected loss from shipping is below 0.1 points,
#   and the guardrail has < 10% probability of getting worse by more than 0.5 points.
#
# I analyse it both ways: frequentist (what most stakeholders expect) and Bayesian (what answers "how likely
# is it better, and how much could we lose?" directly).

# %%
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
from scipy import stats
import matplotlib.pyplot as plt

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True})
BLUE, ORANGE = "#257de0", "#f47230"
rng = np.random.default_rng(1)

d = con.execute("""
    select experiment_variant as variant,
           count(*)                                                   as users,
           count(*) filter (where activated_24h)                      as activated,
           count(*) filter (where activated_24h and first_transfer_flagged) as flagged
    from dim_customers where experiment_variant is not null group by 1 order by 1""").df().set_index("variant")
d["activation_rate"] = d.activated / d.users
d["review_rate"] = d.flagged / d.activated
d

# %% [markdown]
# ## 3.1 Before the test: how many users did we need?
# Baseline activation ~44% (from the months before the test). To detect a +3 point lift (two-sided, alpha 5%, power 80%):

# %%
def n_per_arm(p0, lift, alpha=.05, power=.8):
    p1 = p0 + lift
    za, zb = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    pbar = (p0 + p1) / 2
    return int(np.ceil((za * np.sqrt(2 * pbar * (1 - pbar)) + zb * np.sqrt(p0 * (1 - p0) + p1 * (1 - p1))) ** 2 / lift ** 2))

need = n_per_arm(.44, .03)
achieved_power = stats.norm.cdf(.03 / np.sqrt(2 * .455 * .545 / d.users.mean()) - stats.norm.ppf(.975))
print(f"Needed per arm: {need:,}. Got: {int(d.users.mean()):,}. Power actually achieved for +3 pts: {achieved_power:.0%}")

# %% [markdown]
# The test ran for 6.5 weeks and got fewer users than planned, so it was **underpowered** (under 60% power).
# That matters for interpretation: a non-significant result would not have meant "no effect".

# %% [markdown]
# ## 3.2 Sanity check: sample ratio mismatch (SRM)
# Assignment was 50/50. If the split is far from that, randomisation or logging is broken and nothing else can be trusted.

# %%
chi2, p_srm = stats.chisquare(d.users.values)
print(f"Users per arm: {d.users.to_dict()}  chi-square p = {p_srm:.2f} -> {'OK' if p_srm > .01 else 'SRM: stop'}")

# %% [markdown]
# ## 3.3 Frequentist result

# %%
c, v = d.loc["control"], d.loc["instant_verification"]
diff = v.activation_rate - c.activation_rate
se = np.sqrt(c.activation_rate * (1 - c.activation_rate) / c.users + v.activation_rate * (1 - v.activation_rate) / v.users)
z = diff / se
p_val = 2 * (1 - stats.norm.cdf(abs(z)))
print(f"Lift: {diff*100:+.2f} pts (95% CI {(diff-1.96*se)*100:+.2f} to {(diff+1.96*se)*100:+.2f}), p = {p_val:.3f}")

# %% [markdown]
# ## 3.4 Bayesian result
# Beta(1, 1) priors (uniform), Beta posteriors for each arm, and 200,000 draws to compute the quantities the decision rule needs.

# %%
N = 200_000
post = {k: rng.beta(1 + d.loc[k, "activated"], 1 + d.loc[k, "users"] - d.loc[k, "activated"], N) for k in d.index}
delta = post["instant_verification"] - post["control"]
p_better = (delta > 0).mean()
expected_loss = np.maximum(-delta, 0).mean()          # what we lose on average if we ship and it's actually worse
ci = np.percentile(delta, [2.5, 97.5])

gpost = {k: rng.beta(1 + d.loc[k, "flagged"], 1 + d.loc[k, "activated"] - d.loc[k, "flagged"], N) for k in d.index}
g_delta = gpost["instant_verification"] - gpost["control"]
p_guardrail_bad = (g_delta > .005).mean()

pd.DataFrame({
    "value": [f"{p_better:.1%}", f"{expected_loss*100:.3f} pts", f"{ci[0]*100:+.2f} to {ci[1]*100:+.2f} pts",
              f"{np.median(g_delta)*100:+.2f} pts", f"{p_guardrail_bad:.1%}"],
    "rule": ["> 95%", "< 0.1 pts", "", "", "< 10%"],
}, index=["P(variant better)", "Expected loss if shipped", "95% credible interval of lift",
          "Guardrail change (median)", "P(review rate worse by > 0.5 pts)"])

# %%
fig, ax = plt.subplots(figsize=(7, 3))
ax.hist(delta * 100, bins=120, color=BLUE, alpha=.8)
ax.axvline(0, color="#666", lw=1)
ax.set_xlabel("Lift in 24h activation (percentage points)"); ax.set_yticks([])
ax.set_title(f"Posterior of the lift: P(better) = {p_better:.1%}", loc="left", fontsize=11)
fig.tight_layout(); fig.savefig(ROOT / "reports/figures/ab_posterior.png")

# %% [markdown]
# ## Decision
#
# - **Primary metric: clear win.** ~99% probability the variant is better, about +3.3 points of 24-hour activation,
#   and a negligible expected loss. The frequentist test agrees (p = 0.02).
# - **Guardrail: inconclusive, not bad.** The fraud-review rate is slightly *lower* in the variant, but only ~45 first
#   transfers per arm were flagged. With so few events we cannot rule out a rise of more than 0.5 points
#   (about 20% probability, above the 10% we agreed). So the pre-agreed rule says **don't ship to everyone yet**.
# - **Recommendation: staged rollout.** Ship to 50% of new sign-ups for four more weeks, with the fraud-review rate
#   on a daily monitor. That roughly triples the guardrail data. Go to 100% if the guardrail rule then passes.
# - **How I'd explain it to a stakeholder:** "It almost certainly gets more people to their first transfer. We can't
#   yet prove it doesn't let more risky transfers through, because those are rare. A cautious rollout gets us that
#   proof in a month while most of the benefit starts now."
# - **Lesson for next time:** size the test for the guardrail as well as the primary metric. Rare-event guardrails
#   need far more users than conversion metrics.
#
# ### Why both frequentist and Bayesian?
# The p-value answers "how surprising is this data if there were no effect?". The Bayesian posterior answers
# what the business actually asks: "how likely is it better, and how much do we risk?". Here they agree.
# When a test is underpowered and the p-value is close to 0.05, the expected-loss view helps decide whether
# shipping is a cheap bet or a risky one.
