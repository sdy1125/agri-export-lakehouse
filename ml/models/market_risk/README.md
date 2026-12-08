# Historical export market structure experiment

This package reads one published Gold partner-matrix release through Trino.
It never writes to Bronze, Silver, Gold, Airflow, Metabase production, or the
Gold publication pointer. The legacy Robusta price notebook remains archived
under `ml/archive/robusta_price/`.

Run from the repository root using the project ML runtime:

```bash
ml/.venv/bin/python -m ml.models.market_risk.input --batch-id gold-28ec4fc853722de64cb3fbee
ml/.venv/bin/python -m ml.models.market_risk.train --batch-id gold-28ec4fc853722de64cb3fbee
```

The exporter verifies the Gold pointer before and after both read-only queries.
`partner_trade.csv` is the immutable positive-measure input. The separate
`source_audit.csv` retains the scoped source rows before the positive-measure
filter, so excluded rows can be counted without pretending they were model
labels. Both files have SHA-256 manifests under
`ml/data/export_market_risk/<batch>/`. A model-only protocol revision creates
a new output run without rewriting the original input or its manifest.

Each execution writes to `outputs/runs/<batch>/<protocol-hash>-<code-hash>/`.
Rerunning the same version verifies hashes and returns the existing output.
Different code or protocol hashes produce a different run directory. Earlier
artifacts are retained under `outputs/legacy/`.

Current artifacts:

- `population_audit.csv`: one scoped source row per
  `(commodity_code, partner_m49_code, origin_year)`, with exactly one terminal
  stage. `metrics.json` gives total and per-commodity reconciliation.
- `market_monitoring_universe.csv`: all 54 complete structural-feature
  commodity-partner relationships in the latest observed origin year (2023).
  It does not use labels, model scores or target-year values.
- `market_watchlist.csv`: the fixed Top 5 within each commodity from that
  universe, sorted by structural score descending, exposure value descending,
  then partner M49 ascending. The current batch has 15 rows.
- `stress_test.csv`: 20%, 40% and 60% hypothetical exposure on the selected
  watchlist (45 current rows), independent of ML scores.
- `exploratory_predictions.csv`: unapproved historical scores for the rule,
  Logistic Regression and XGBoost; no alert decision or ML risk register.
- `metrics.json`, `model_governance.json`, `feature_manifest.json`: support,
  hashes, split protocol, quality gate, scorecards, rolling diagnostics,
  uncertainty status and disclosures.

The executed `market_risk_end_to_end_analysis.ipynb` is the main analytical
notebook. It reads the pinned immutable input and model artifacts, checks their
hashes and governance state, and embeds eight figures: the Gold-to-analysis
flow, population and split support, CR1/CR5/HHI plus partner coverage trends,
candidate PR-AUC, test Precision–Recall, origin-feature distributions by
observed outcome, structural watch score versus observed partner share, and
20/40/60% hypothetical exposure. A 15-row watchlist table gives partner names
and reasons beside the structural scatter. The ML branch and the independent
structural-monitor branch stay separate because this batch does not pass model
selection. Run it from the repository root with the project ML environment.
The opening diagram is a simple Gold → Trino → Python analysis → results flow.
It omits implementation details of feature engineering and time splits. The
dashed Metabase box reflects the notebook's original plan; three research
dashboards are now deployed separately through the provisioner described in
`DASHBOARD.md`. Batch counts and quality decisions appear in later sections.

Two further executed notebooks present the two ML candidate families separately:

- `logistic_regression_analysis.ipynb`: Logistic Regression, both fixed C values.
- `xgboost_analysis.ipynb`: XGBoost, both fixed tree depths.

Each notebook reads the pinned historical run in `outputs/runs/`, verifies
the prediction checksum and governance state, and displays four charts:
validation versus test PR-AUC, historical test Precision–Recall curves,
test-score distributions by observed label, and precision for the highest
10 rows versus the highest 10% of rows. The plots are embedded in the
notebooks and require no new model fitting or Gold writes. From the repository
root, open them with `ml/.venv/bin/jupyter lab` and select the project ML
Python environment. Their run path is pinned for reproducibility; a later
versioned run needs an explicit path change before rerunning the notebooks.
All test plots remain exploratory diagnostics, not model selection evidence.

The current data end in 2023. Validation has five positive events, below the
frozen minimum of ten. The candidate selection status is therefore
`DATA_INSUFFICIENT_FOR_MODEL_SELECTION`, `selected_model` is `null`, and
operational approval is `DO_NOT_DEPLOY`. PR-AUC measures ranking independently
of a decision threshold. Threshold metrics are separate; no classifier
threshold or alert is produced while the gate fails. Brier is calculated from
continuous classifier probabilities only. The baseline score is a heuristic,
not a probability. A rolling-origin fold never uses training labels whose
target year lies after its scoring origin and is diagnostic only.

Ranking diagnostics distinguish the highest **10 rows** from the highest
**10% of rows**. For the 110-row test these denominators are 10 and 11.
Score ties use commodity, partner M49, origin year and candidate ID in that
order. Neither diagnostic is used for model selection or alerts while the
support gate fails.

The structural watch score is the unchanged equal mean of normalized
dependency, deterioration and volatility components within each commodity
and origin year. Exposure is context and a tie-break only. This heuristic is
not a probability, an ML output or a forecast. The dashboard should use
`priority_rank_within_commodity`; `priority_rank_global_normalized` is
technical context and cannot establish cross-commodity risk comparability.

`UNOBSERVED` means insufficient target-year source coverage among eligible
in-range origins. It is neither a negative label nor a declaration of safety.
The watchlist and stress scenarios describe historical structure, not a current
forecast, a causal result, or proof another market can replace a partner.
