"""
End-to-end agent evaluation: ask Claude each question in agent/evals.yml (with the tools available)
and check the number in its <answer> tag against the independent SQL answer.

    python agent/run_llm_eval.py         # needs ANTHROPIC_API_KEY; writes reports/agent_eval.md
"""
from pathlib import Path
import re
import sys
import duckdb
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.ask import ask, load_env, MODEL

TOL = 0.005  # 0.5% relative


def parse(text):
    m = re.search(r"<answer>\s*([-\d.,eE%]+)\s*</answer>", text)
    if not m:
        return None
    s = m.group(1).replace(",", "")
    return float(s.rstrip("%")) / 100 if s.endswith("%") else float(s)


def main():
    load_env()
    cases = yaml.safe_load((ROOT / "agent" / "evals.yml").read_text())["cases"]
    con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
    rows, ok = [], 0
    for c in cases:
        expected = con.execute(c.get("llm_expected_sql", c["expected_sql"])).fetchone()[0]
        r = ask(c["question"])
        got = parse(r["answer"])
        passed = got is not None and abs(got - expected) <= TOL * max(abs(expected), 1e-9)
        ok += passed
        rows.append(f"| {c['id']} | {c['question']} | {expected:,.4f} | {'' if got is None else f'{got:,.4f}'} | "
                    f"{len(r['trace'])} | {'PASS' if passed else 'FAIL'} |")
        print(c["id"], "PASS" if passed else "FAIL", got, expected)
    md = [f"# Agent evaluation ({MODEL})", "", f"**{ok}/{len(cases)} correct** (within {TOL:.1%} of the independent SQL answer).", "",
          "| ID | Question | Expected | Agent | Tool calls | Result |", "|---|---|---:|---:|---:|---|"] + rows
    (ROOT / "reports" / "agent_eval.md").write_text("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
