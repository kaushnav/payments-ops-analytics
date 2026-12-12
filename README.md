# Payments & operations analytics

**Can we see problems before customers do, staff operations to demand, and prove a product change is worth shipping?**
An end-to-end analytics project for a cross-border money transfer platform: dbt models with tests, a KPI tree,
forecasting and capacity planning, statistical monitoring, a Bayesian A/B test, unit economics, a PySpark job,
a Streamlit app, and an AI agent that answers questions through a tested MCP server.

> **All data is synthetic** (`data_gen/generate.py`, seeded): 64k customers, 1.6M transfers, 81k operations cases,
> January 2024 to December 2025. Every raw table is prefixed `synthetic_`. The data has a known story built in
> (growth, seasonality, a partner outage, an A/B test, data defects) so each analysis has something real to find.

![Streamlit control room](reports/figures/streamlit_app.png)

## Results

| Question | Answer | Where |
|---|---|---|
| Can we plan operations capacity better? | A weekly-refreshed Holt-Winters forecast cuts 28-day forecast error for the largest team from **12.9% to 9.4% WAPE** vs the current lagged-average plan. For Jan–Feb 2026 the financial-crime team needs **~2.5 more FTE** than the current method schedules. | [01 notebook](notebooks/01_forecast_and_capacity.ipynb) |
| What utilisation should we staff to? | Median weekly SLA is ~98% up to 0.85 utilisation and falls to ~82% above 0.95, so **staff to 0.80**. | [01 notebook](notebooks/01_forecast_and_capacity.ipynb) |
| Why did payment success drop in June 2025? | A **partner outage on route_b**: the whole +7.3-point failure increase is a rate effect, none of it is traffic mix. | [02 notebook](notebooks/02_payment_health_monitoring.ipynb) |
| Would we have caught it? | Yes, **on day one**: a p-chart monitor per route and method, with about one false alarm every 5–6 weeks across six segments. | [02 notebook](notebooks/02_payment_health_monitoring.ipynb), [monitors.py](monitoring/monitors.py) |
| Should we ship instant bank verification? | **Yes, with a guardrail watch.** 98.6% probability it raises 24-hour activation (+3.1 pts, p = 0.03), negligible expected loss, fraud-review guardrail within limits, though based on few events. | [03 notebook](notebooks/03_ab_test_bayesian.ipynb) |
| Which acquisition channels pay back? | Referral pays back in month 1 (LTV/CAC ~8.5); paid social takes ~12 months (LTV/CAC ~1.0). **Move budget from paid social to referral.** | [04 notebook](notebooks/04_unit_economics.ipynb) |
| Can an AI agent answer from governed metrics? | Yes: 5 read-only MCP tools, no free-form SQL, every call logged. **20/20** tool answers match independent SQL; SQL-injection attempts are rejected. | [agent/](agent/), [tests](tests_py/test_agent_tools.py) |

## Architecture

```mermaid
flowchart LR
    G[data_gen/generate.py<br/>synthetic raw Parquet] --> S[dbt staging<br/>dedupe, clean, flag defects]
    S --> I[dbt intermediate<br/>date spine, first transfers]
    I --> M[dbt marts<br/>fct_transfers, fct_daily_payments,<br/>fct_ops_daily, fct_cases, dim_customers]
    M --> Q[metrics/query.py<br/>KPI tree, parameterised]
    Q --> N[Notebooks<br/>forecast, monitoring, A/B, unit economics]
    Q --> A[Streamlit app]
    Q --> T[agent/tools.py]
    T --> MCP[MCP server] & C[Claude tool loop]
    M --> MON[monitors.py<br/>p-chart, overload, freshness]
    MON --> T
    G --> SP[PySpark job] -.parity test.-> M
```

- **dbt (DuckDB locally):** staging → intermediate → marts (11 models), 27 tests: unique, not null, accepted values,
  relationships, a custom `unique_combination` test, reconciliation tests, and two `warn` tests that count
  known raw defects (duplicate events, clock skew) without blocking the build. The same models run on
  Snowflake or BigQuery by adding a profile.
- **KPI tree** (`metrics/kpi_tree.yml`): every metric defined once with its parent. SLA ← utilisation ←
  workload (cases × handling time) and capacity (hours × occupancy). The app, notebooks, monitors and agent all
  query through `metrics/query.py`, which only accepts known metrics and dimensions and binds values as parameters.
- **PySpark:** `spark/daily_payments_spark.py` rebuilds `fct_daily_payments` from raw files; a test proves it
  matches dbt exactly.
- **Agent:** `agent/tools.py` (5 read-only tools), served over MCP (`agent/mcp_server.py`) or used directly by
  Claude (`agent/ask.py`). Every call is logged to `data/agent_log.duckdb` (time, tool, inputs, rows, latency, error).
  `agent/evals.yml` holds 20 business questions with an independent SQL answer each.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # PySpark also needs Java 17+
./run_all.sh                             # data, dbt build, monitors, notebooks, tests (~1 min)
streamlit run app/streamlit_app.py       # the control room
python metrics/query.py --list           # every metric and its definition
python metrics/query.py payment_failure_rate --group-by partner_route --start 2025-06-10 --end 2025-06-14
```

AI agent (needs an Anthropic API key in `.env`, see `.env.example`):

```bash
python agent/ask.py "Which partner route had the higher failure rate in June 2025?"
python agent/run_llm_eval.py              # asks all 20 eval questions, writes reports/agent_eval.md
claude mcp add payments-ops -- python agent/mcp_server.py   # use the tools from Claude Code
```

## Repository

```
data_gen/        synthetic data generator (seeded)
models/          dbt: staging, intermediate, marts (+ schema tests)
tests/           dbt singular and generic tests
metrics/         KPI tree (YAML) and the parameterised query layer
notebooks/       01 forecast & capacity · 02 payment health · 03 A/B test · 04 unit economics
monitoring/      assurance monitors
spark/           PySpark version of a mart
agent/           tools, MCP server, Claude tool loop, evaluation set
app/             Streamlit control room
tests_py/        pytest: agent tools and safety, Spark parity, app smoke test
reports/         figures, capacity plan, agent evaluation
```

## What I'd improve next
- Run on Snowflake or BigQuery with an orchestrator (Airflow or Dagster) instead of a shell script.
- Exclude days that already alerted from the monitor baseline, and run it hourly.
- Model handling time by case type and agent tenure, and add holiday effects to the forecast.
- Add cost to serve to unit economics to get contribution margin per channel.
- Grow the agent evaluation set with ambiguous and multi-step questions, and track its accuracy in CI.

---
Built by **Kaushnav Roy** with Claude Code as a pair programmer. Study notes: [INTERVIEW_GUIDE.md](INTERVIEW_GUIDE.md).
