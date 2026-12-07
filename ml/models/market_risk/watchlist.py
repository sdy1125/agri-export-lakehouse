"""Observed structural monitoring, independent of target labels and ML scores."""

import json

import numpy as np
import pandas as pd


GRAIN = ["commodity_code", "partner_m49_code", "origin_year"]
UNIVERSE_SCOPE = "ALL_ELIGIBLE_LATEST_OBSERVED_ROWS"
WATCH_SCOPE = "TOP_5_PER_COMMODITY"
WATCH_POLICY = "STRUCTURAL_SCORE_DESC__EXPOSURE_VALUE_DESC__PARTNER_M49_ASC"
REASON_RULES = (
    ("DETERIORATION", "deterioration_component", "Recent market-share deterioration",
     "Observed share-change context", "recent_share_decline"),
    ("DEPENDENCY", "dependency_component", "High partner dependency",
     "Observed dependency context", "value_share"),
    ("VOLATILITY", "volatility_component", "High observed market-share volatility",
     "Observed volatility context", "share_cv_3y"),
    ("EXPOSURE", "exposure_value_percentile_within_commodity", "High export exposure",
     "Observed exposure context", "exposure_value_usd"),
    ("CONCENTRATION", "hhi_percentile_within_commodity",
     "High commodity-market concentration", "Observed concentration context", "hhi"),
)


def _scaled(series):
    values = series.astype(float).fillna(0).clip(lower=0)
    ceiling = float(values.max())
    return values / ceiling if ceiling > 0 else values * 0


def _reasons(row, threshold):
    candidates = []
    for order, (name, component, high_text, fallback_text, raw_name) in enumerate(REASON_RULES):
        value = float(row[component])
        candidates.append((value, order, name, component, high_text, fallback_text,
                           raw_name, float(row[raw_name])))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    high = [item for item in candidates if item[0] >= threshold]
    chosen = high[:3] + [item for item in candidates if item[0] < threshold][:max(0, 3 - len(high))]
    output = {}
    for index, (value, _, name, component, high_text, fallback_text,
                raw_name, raw_value) in enumerate(chosen, 1):
        is_high = value >= threshold
        output[f"reason_{index}"] = high_text if is_high else fallback_text
        output[f"reason_{index}_source"] = json.dumps({
            "component": name, "raw_feature": raw_name, "raw_value": raw_value,
            "normalized_score": value,
            "condition": f">= {threshold}" if is_high else "fallback",
        }, sort_keys=True)
    return pd.Series(output)


def build_monitoring_universe(panel, protocol, lineage):
    """All complete structural-feature origins in the latest observed year."""
    required_lineage = {"gold_batch_id", "input_sha256", "protocol_sha256"}
    if required_lineage - set(lineage):
        raise ValueError("Missing monitor lineage")
    features = ["trade_value_usd", "trade_quantity_tonnes", "unit_value_usd_tonne",
                "value_share", "partner_rank", "hhi", "share_change_1y",
                "share_change_2y", "share_cv_3y", "unit_value_cv_3y"]
    eligible = panel[panel.exclusion_reason.eq("")].copy()
    eligible = eligible.replace([np.inf, -np.inf], np.nan).dropna(subset=features)
    if eligible.empty:
        raise ValueError("No complete eligible observed origin for structural monitor")
    latest = int(eligible.origin_year.max())
    data = eligible[eligible.origin_year == latest].copy()
    data["commodity_name"] = data.commodity_code.map(protocol["commodity_names"])
    if data.commodity_name.isna().any():
        raise ValueError("Unknown commodity name")
    result = []
    for _, group in data.groupby(["commodity_code", "origin_year"], sort=True):
        group = group.copy()
        group["exposure_value_usd"] = group.trade_value_usd
        group["exposure_share"] = group.value_share
        group["exposure_value_percentile_within_commodity"] = group.exposure_value_usd.rank(pct=True)
        group["hhi_percentile_within_commodity"] = group.hhi.rank(pct=True)
        group["dependency_component"] = (_scaled(group.value_share) +
                                          _scaled(1 / group.partner_rank)) / 2
        group["recent_share_decline"] = (group.share_change_1y.clip(upper=0).abs() +
                                         group.share_change_2y.clip(upper=0).abs()) / 2
        group["deterioration_component"] = _scaled(group.recent_share_decline)
        volatility = (group.share_cv_3y + group.unit_value_cv_3y) / 2
        group["volatility_component"] = _scaled(volatility)
        names = protocol["structural_monitor"]["score_components_equal_weight"]
        group["structural_watch_score"] = group[names].mean(axis=1)
        result.append(group)
    universe = pd.concat(result, ignore_index=True)
    components = ["dependency_component", "deterioration_component",
                  "volatility_component", "structural_watch_score"]
    if not universe[components].apply(lambda col: col.between(0, 1)).all().all():
        raise ValueError("Structural score outside [0,1]")
    if universe.duplicated(GRAIN).any():
        raise ValueError("Duplicate structural monitor grain")
    universe = universe.sort_values(["commodity_code", "structural_watch_score",
                                     "exposure_value_usd", "partner_m49_code"],
                                    ascending=[True, False, False, True]).reset_index(drop=True)
    universe["priority_rank_within_commodity"] = universe.groupby("commodity_code").cumcount() + 1
    global_order = universe.sort_values(["structural_watch_score", "exposure_value_usd",
                                         "commodity_code", "partner_m49_code"],
                                        ascending=[False, False, True, True]).index
    universe["priority_rank_global_normalized"] = pd.Series(range(1, len(universe) + 1),
                                                              index=global_order).sort_index().to_numpy()
    threshold = protocol["structural_monitor"]["reason_threshold"]
    universe = universe.join(universe.apply(lambda row: _reasons(row, threshold), axis=1))
    universe = universe.rename(columns={"unit_value_usd_tonne": "unit_value_usd_per_tonne"})
    columns = ("commodity_code", "commodity_name", "partner_m49_code", "partner_name",
               "origin_year", "trade_value_usd", "trade_quantity_tonnes",
               "unit_value_usd_per_tonne", "value_share", "partner_rank", "cr1", "cr5",
               "hhi", "partner_count", "value_change_1y", "value_change_2y",
               "quantity_change_1y", "quantity_change_2y", "unit_value_change_1y",
               "unit_value_change_2y", "share_change_1y", "share_change_2y",
               "share_cv_3y", "unit_value_cv_3y", "consecutive_years_present",
               "exposure_value_usd", "exposure_share",
               "exposure_value_percentile_within_commodity", "hhi_percentile_within_commodity",
               "dependency_component", "deterioration_component", "volatility_component",
               "structural_watch_score", "priority_rank_within_commodity",
               "priority_rank_global_normalized", "reason_1", "reason_2", "reason_3",
               "reason_1_source", "reason_2_source", "reason_3_source")
    universe = universe[list(columns)].copy()
    for key in required_lineage:
        universe[key] = lineage[key]
    universe["analysis_status"] = "HISTORICAL_STRUCTURAL_MONITOR"
    universe["not_a_forecast"] = True
    universe["not_approved_for_alerting"] = True
    universe["latest_observed_origin_year"] = latest
    universe["selection_scope"] = UNIVERSE_SCOPE
    universe["selection_policy"] = "COMPLETE_MONITORING_UNIVERSE"
    return universe


def build_watchlist(universe, protocol):
    """Fixed top five per commodity from the complete monitoring universe."""
    if protocol["structural_monitor"]["watchlist_top_per_commodity"] != 5:
        raise ValueError("Watchlist policy requires exactly five per commodity")
    if not universe.selection_scope.eq(UNIVERSE_SCOPE).all():
        raise ValueError("Watchlist requires complete monitoring universe")
    watch = universe[universe.priority_rank_within_commodity.le(5)].copy()
    watch["selection_scope"] = WATCH_SCOPE
    watch["selection_policy"] = WATCH_POLICY
    return watch.reset_index(drop=True)


def build_stress(watchlist, protocol):
    """Apply fixed hypothetical reductions to selected observed relationships."""
    if not watchlist.selection_scope.eq(WATCH_SCOPE).all():
        raise ValueError("Stress scenarios require selected watchlist")
    rows = []
    for reduction in protocol["stress_scenarios"]:
        part = watchlist[["commodity_code", "partner_m49_code", "origin_year",
                          "priority_rank_within_commodity", "exposure_value_usd",
                          "trade_value_usd",
                          "gold_batch_id", "input_sha256", "protocol_sha256"]].copy()
        part["reduction_fraction"] = reduction
        part["scenario_exposure_usd"] = part.exposure_value_usd * reduction
        part["scenario_kind"] = "HYPOTHETICAL_EXPOSURE"
        part["not_a_forecast"] = True
        part["not_expected_loss"] = True
        part["scenario_disclaimer"] = "Hypothetical exposure from observed origin value; not a forecast"
        rows.append(part)
    output = pd.concat(rows, ignore_index=True)
    if output.scenario_exposure_usd.lt(0).any() or output.duplicated(
            GRAIN + ["reduction_fraction"]).any():
        raise ValueError("Invalid stress scenario grain or negative exposure")
    return output.sort_values(["commodity_code", "priority_rank_within_commodity",
                               "reduction_fraction"]).reset_index(drop=True)
