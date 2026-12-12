#!/usr/bin/env bash
# Rebuild everything from scratch: data -> dbt -> monitors -> notebooks -> tests.
set -euo pipefail
cd "$(dirname "$0")"
python data_gen/generate.py
dbt build --profiles-dir .
python monitoring/monitors.py > /dev/null
for nb in notebooks/0*.py; do
  jupytext --to ipynb "$nb" -q
  jupyter nbconvert --to notebook --execute --inplace "${nb%.py}.ipynb" --ExecutePreprocessor.timeout=600
done
python -m pytest -q tests_py
