# Interview guide: payments-ops-analytics

Study notes so I can explain every part in my own words. For each section: what it does, why, and the questions
an interviewer is likely to ask. Rule from my portfolio brief: **I must be able to explain every line.**
Work through it in this order, rerunning `./run_all.sh` and reading the code alongside.

---

## 1. The data (data_gen/generate.py)
**What:** seeded synthetic data for customers, transfers, operations cases and staffing. Labelled `synthetic_` everywhere.
**Story built in:** growth (~2.1x over two years), weekly and yearly seasonality, staffing planned from 6-week-old
averages (so it lags demand), a partner outage on route_b (10–14 June 2025), an A/B test (Sep–Oct 2025), and data
defects (30 duplicated events, 12 completion times before creation).

**Likely questions**
- *Why synthetic data?* Real payments data is confidential. Synthetic data with a known truth lets me check that
  each method finds what's really there, which you can't do with real data.
- *Isn't it too clean?* Yes, and I say so in each notebook's limits. I added defects on purpose so the tests have
  something to catch.

## 2. dbt models and tests (models/, tests/)
**Layers:** staging cleans one source each (dedupe with `row_number()`, null out impossible timestamps, add flags);
intermediate builds reusable pieces (a date spine so days with zero cases still exist; first transfer per customer);
marts are the business grain everyone queries.
**Tests:** generic (unique, not_null, accepted_values, relationships), a custom generic `unique_combination`,
singular tests (daily totals reconcile to transfers, backlog never negative, every day with work has staffing),
and `warn` tests that count known defects without failing the build.

**Likely questions**
- *Why a date spine in `int_ops_daily_flows`?* Without it, a day with zero cases has no row, so backlog and forecasts
  would silently skip it.
- *How is backlog computed?* Running sum of (created − closed) per team, with a window function ordered by day.
- *Error vs warn?* Error = the data is wrong and nobody should use it. Warn = a known upstream defect that staging
  already handles, but we still want to count it and see if it grows.
- *Views vs tables?* Staging and intermediate are views (always fresh, cheap); marts are tables (fast for dashboards).

## 3. KPI tree and query layer (metrics/)
**What:** every metric defined once in YAML with a `parent`. `query.py` turns a metric name, dates, group-bys and
filters into SQL. It only accepts known metrics and dimensions, and passes values as parameters.

**Likely questions**
- *Why a KPI tree?* When SLA drops, the tree tells you where to look: utilisation, then workload (volume or
  handling time) or capacity (hours or occupancy).
- *Why not let the agent write SQL?* Free-form SQL can be wrong (two definitions of "success rate") or unsafe.
  Restricting it to defined metrics makes every answer consistent with the dashboards.
- *Ratio of sums vs average of ratios?* Metrics are ratios of sums (e.g. total failed ÷ total transfers), so busy
  days weigh more. Averaging daily rates would overweight quiet days.

## 4. Forecast and capacity (notebook 01)
**Key ideas:** utilisation vs SLA is non-linear (queueing): staff to 0.80. WAPE = Σ|error| ÷ Σ actual.
Rolling-origin backtest: several cut-offs, forecast 28 days from each, average the error. Holt-Winters = level +
damped trend + weekly seasonality, fit on log volume. Capacity = cases × handling time ÷ (occupancy × target utilisation).

**Results to remember:** 28-day WAPE for financial-crime alerts 12.9% (current) → 9.4% (Holt-Winters). Over a 13-week
horizon the forecast did *not* beat the 6-week rolling plan → re-forecast weekly. Gap Jan–Feb 2026: ~2.5 FTE in financial crime.

**Likely questions**
- *Why WAPE, not MAPE?* MAPE explodes on low-volume days; WAPE weights errors by volume.
- *Why log volume?* Seasonality is multiplicative (Fridays are +15%, not +10 cases); logs make it additive.
- *Why Holt-Winters over SARIMA if SARIMA was slightly better?* Within half a point, faster, easier to explain and maintain.
- *What is occupancy?* The share of scheduled time agents actually spend on cases (breaks, meetings, training take the rest). 85% here.

## 5. Payment health and monitoring (notebook 02, monitoring/monitors.py)
**Key ideas:** rate vs mix decomposition (did a segment get worse, or did traffic move to a worse segment?).
p-chart: expected rate p̄ from the trailing 28 days; upper limit p̄ + 3·√(p̄(1−p̄)/n). The limit adapts to each day's volume.

**Results:** +7.3-point failure increase during the outage, all rate effect; alert on day one; ~1 false alarm every 5–6 weeks.

**Likely questions**
- *Why not a fixed threshold like 5%?* It ignores volume: small segments would alert on noise, large ones would hide problems.
- *Weakness?* The baseline includes outage days, so the limit rose from 3.4% to 7.2% during the incident. Fix:
  exclude alerting days from the baseline.

## 6. A/B test (notebook 03)
**Order of work:** pre-registered decision rule → power calculation → SRM check → frequentist test → Bayesian analysis → decision.
**Results:** needed 4,324 users per arm, got 2,485 (57% power). Lift +3.1 pts, p = 0.027. Bayesian: P(better) 98.6%,
expected loss 0.007 pts, guardrail P(worse by >0.5 pts) 5.6%. Decision: ship, and monitor the guardrail for 4 weeks.

**Likely questions**
- *What is SRM and why check it first?* Sample ratio mismatch: if a 50/50 split isn't 50/50, assignment or logging is
  broken and the result can't be trusted.
- *Explain expected loss.* The average amount of activation we'd lose if we ship and the variant is actually worse.
  It combines how likely it is to be worse with how much worse.
- *Underpowered but significant: trust it?* The direction, yes; the size, less so: underpowered tests that come out
  significant tend to overestimate the effect (winner's curse). Hence the wide interval and the post-launch monitoring.
- *Why Beta(1,1) priors?* Uniform: no prior belief. With thousands of users the prior barely matters.

## 7. Unit economics (notebook 04)
LTV here = 12-month gross revenue per customer for H1-2024 cohorts; CAC = acquisition cost; payback = first month
cumulative revenue ≥ CAC. Referral LTV/CAC ~8.5, payback month 1; paid social ~1.0, payback ~12 months.
- *Why is this an upper bound?* No cost to serve (support cases, payment processing). Next step: contribution margin.

## 8. PySpark (spark/)
Same logic as `fct_daily_payments`, in Spark: window `row_number()` to dedupe, `groupBy().agg()`. The parity test
compares every row and column with the dbt output.
- *When would you use Spark over SQL in a warehouse?* Data too big for one machine, or processing files in a lake before they reach the warehouse.

## 9. Agent and MCP (agent/)
**What:** 5 read-only tools; an MCP server so any MCP client can use them; a Claude tool-use loop; call logging; an
evaluation set of 20 questions with independent SQL answers; tests that reject injection.
- *What is MCP?* An open protocol for giving AI applications tools and data in a standard way, like a USB port for agents.
- *How do you know the agent is right?* Two layers: the tools are tested against independent SQL (20/20), and
  `run_llm_eval.py` checks the agent's final numbers end-to-end. Question q18 is deliberately tricky ("failed"
  transfers): the agent must choose the right metric and filter.
- *How would you monitor it in production?* The call log: volume, latency, error rate, which metrics are asked most,
  and questions that ended without an answer.

## 10. Things to say about the whole project
- It mirrors real analytics work: trusted data layer → definitions → analysis → decision → monitoring → self-serve tools.
- Every notebook ends in a recommendation and states its limits.
- What I'd do differently with real data: see "What I'd improve next" in the README.
