# Market risk: shared package under assembly

This directory is the **canonical path** for the three contributors' work.
The current `main` contains Duy's XGBoost candidate and notebook run resolver.
It does not yet contain the shared Gold input/panel, Logistic candidate, or
integration runner. The full ML pipeline is available only after those reviewed
contributions are merged; do not claim that a fresh clone can train yet.

Ownership for the remaining files:

- Dư: `input.py`, `panel.py`, `watchlist.py`, `baseline.py`,
  `export_partner_input.sql`, `protocol.json`.
- My: `logistic_model.py`, `logistic_regression_analysis.ipynb`.
- Duy: `xgboost_model.py`, `artifacts.py`, `xgboost_analysis.ipynb`, then
  `models.py`, `train.py`, `market_risk_end_to_end_analysis.ipynb` and integration.

The three modules use the same `(commodity_code, partner_m49_code, origin_year)`
forecast grain and a published Gold batch. Training/validation/test are split
by origin year, and labels after the scoring origin cannot enter model fitting.
The available historical validation has five positive events, below the frozen
selection minimum of ten; no ML champion or operational alert is approved.

The XGBoost candidate can be tested now with:

```bash
python -m unittest discover -s tests/ml -t . -v
```

The XGBoost notebook is historical evidence and needs a versioned run produced
by the full package. Once available, set `MARKET_RISK_RUN_DIR` to that run
directory if more than one run exists. No raw export, trained output, or
credential is committed to Git.
