"""Construct historical features and coverage-aware two-year outcomes."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def load_protocol(path=None):
    protocol = json.loads(Path(path or HERE / "protocol.json").read_text(encoding="utf-8"))
    if set(protocol["source_map"]) != {"COFFEE", "PEPPER", "RUBBER"}:
        raise ValueError("Unsupported source map")
    if max(protocol["splits"]["train"]) + protocol["horizon_years"] > min(
            protocol["splits"]["validation"]):
        raise ValueError("Training target exceeds validation information boundary")
    return protocol


def ratio_change(current, previous):
    return (current / previous - 1) if previous is not None and previous > 0 else np.nan


def coefficient_of_variation(values):
    return float(np.std(values, ddof=0) / np.mean(values)) if len(values) == 3 and np.mean(values) > 0 else np.nan


def build_panel(frame, protocol):
    data = frame.copy()
    data["calendar_year"] = data["calendar_year"].astype(int)
    for field in ("trade_value_usd", "trade_quantity_tonnes"):
        data[field] = data[field].astype(float)
    data["unit_value_usd_tonne"] = data.trade_value_usd / data.trade_quantity_tonnes
    data["commodity_year_value"] = data.groupby(["commodity_code", "calendar_year"])["trade_value_usd"].transform("sum")
    data["value_share"] = data.trade_value_usd / data.commodity_year_value
    data = data.sort_values(["commodity_code", "calendar_year", "trade_value_usd", "partner_m49_code"],
                            ascending=[True, True, False, True]).reset_index(drop=True)
    group = data.groupby(["commodity_code", "calendar_year"], sort=False)
    data["partner_rank"] = group.cumcount() + 1
    data["partner_count"] = group["partner_m49_code"].transform("size")
    data["cr1"] = group["value_share"].transform("max")
    data["cr5"] = data.assign(_top5=data.value_share.where(data.partner_rank <= 5, 0)).groupby(
        ["commodity_code", "calendar_year"])["_top5"].transform("sum")
    data["hhi"] = data.assign(_share_sq=data.value_share ** 2).groupby(
        ["commodity_code", "calendar_year"])["_share_sq"].transform("sum")
    counts = data.groupby(["commodity_code", "calendar_year"]).size()
    medians = counts.groupby(level=0).median().to_dict()
    coverage = {(c, y): n >= protocol["coverage_min_ratio"] * medians[c]
                for (c, y), n in counts.items()}
    last_year = int(data.calendar_year.max())
    by_key = {(r.commodity_code, str(r.partner_m49_code), r.calendar_year): r
              for r in data.itertuples(index=False)}
    records = []
    for row in data.itertuples(index=False):
        item = row._asdict()
        c, partner, year = row.commodity_code, str(row.partner_m49_code), row.calendar_year
        prior = [by_key.get((c, partner, year - lag)) for lag in (1, 2, 3)]
        for lag in (1, 2):
            old = prior[lag - 1]
            for source, target in (("trade_value_usd", "value_change"),
                                   ("trade_quantity_tonnes", "quantity_change"),
                                   ("unit_value_usd_tonne", "unit_value_change"),
                                   ("value_share", "share_change")):
                item[f"{target}_{lag}y"] = ratio_change(getattr(row, source), getattr(old, source) if old else None)
        last_three = [row, prior[0], prior[1]]
        item["share_cv_3y"] = coefficient_of_variation([r.value_share for r in last_three] if all(last_three) else [])
        item["unit_value_cv_3y"] = coefficient_of_variation([r.unit_value_usd_tonne for r in last_three] if all(last_three) else [])
        count = 1
        while by_key.get((c, partner, year - count)) is not None:
            count += 1
        item["consecutive_years_present"] = count
        item["origin_year"] = year
        item["target_year"] = year + protocol["horizon_years"]
        item["target_in_range"] = item["target_year"] <= last_year
        item["coverage_qualified"] = bool(coverage.get((c, item["target_year"]), False))
        if row.value_share < protocol["minimum_origin_share"]:
            item["exclusion_reason"] = "ORIGIN_SHARE_BELOW_1_PERCENT"
        elif count < 4:
            item["exclusion_reason"] = "FEWER_THAN_THREE_PRECEDING_YEARS"
        else:
            item["exclusion_reason"] = ""
        if item["exclusion_reason"]:
            item["label_status"], item["market_share_loss"] = "NOT_APPLICABLE", np.nan
        elif not item["target_in_range"]:
            item["label_status"], item["market_share_loss"] = "OUT_OF_RANGE", np.nan
        elif not item["coverage_qualified"]:
            item["label_status"], item["market_share_loss"] = "UNOBSERVED", np.nan
        else:
            target = by_key.get((c, partner, item["target_year"]))
            target_share = target.value_share if target else 0.0
            target_value = target.trade_value_usd if target else 0.0
            item["label_status"] = "OBSERVED"
            item["market_share_loss"] = int(target_share <= 0.5 * row.value_share
                                             and target_value <= 0.7 * row.trade_value_usd)
        records.append(item)
    return pd.DataFrame(records).sort_values(["commodity_code", "partner_m49_code", "origin_year"]).reset_index(drop=True)


def split_panel(panel, protocol):
    if max(protocol["splits"]["train"]) + protocol["horizon_years"] > min(
            protocol["splits"]["validation"]):
        raise ValueError("Training target exceeds validation information boundary")
    all_years = [year for years in protocol["splits"].values() for year in years]
    if len(all_years) != len(set(all_years)):
        raise ValueError("Train/validation/test origin years overlap")
    selected = panel[(panel.exclusion_reason == "") & (panel.label_status == "OBSERVED")]
    splits = {name: selected[selected.origin_year.isin(years)].copy()
              for name, years in protocol["splits"].items()}
    for name, subset in splits.items():
        if subset.empty or subset.market_share_loss.nunique() != 2:
            raise ValueError(f"{name} has no rows or only one class")
        if not subset.target_year.eq(subset.origin_year + protocol["horizon_years"]).all():
            raise ValueError("Target horizon mismatch")
        if set(protocol["feature_names"]) - set(subset.columns):
            raise ValueError("Missing required model features")
    if max(splits["train"].target_year) > min(splits["validation"].origin_year):
        raise ValueError("Training outcomes postdate validation origin")
    if max(splits["train"].target_year) > min(splits["test"].origin_year):
        raise ValueError("Training outcomes postdate test origin")
    return splits


TERMINAL_STAGES = (
    "excluded_nonpositive_value_or_quantity", "excluded_origin_share_below_minimum",
    "excluded_insufficient_history", "excluded_target_out_of_range",
    "unobserved_target_coverage", "purge_gap_rows", "train_rows",
    "validation_rows", "test_rows", "observed_other_rows",
)

STAGE_DEFINITIONS = {
    "raw_source_rows": "All scoped direct-partner Gold source rows before the positive-measure filter.",
    "excluded_nonpositive_value_or_quantity": "Scoped source rows with trade value or quantity at or below zero.",
    "input_rows_retained": "Scoped rows with both trade value and quantity positive, one per forecast grain.",
    "excluded_origin_share_below_minimum": "Retained rows whose partner value share is below the frozen origin threshold.",
    "excluded_insufficient_history": "Retained rows above the share threshold lacking three preceding consecutive years.",
    "eligible_origin_rows": "Retained rows meeting both origin share and history conditions.",
    "excluded_target_out_of_range": "Eligible origins whose two-year target exceeds the latest observed source year.",
    "unobserved_target_coverage": "Eligible in-range origins whose target commodity-year misses the coverage rule.",
    "observed_labeled_rows": "Eligible in-range origins with qualified target coverage and a binary label.",
    "purge_gap_rows": "Observed labeled origins in the time gap excluded from fitting, selection and test.",
    "train_rows": "Observed labeled origins in the frozen training years.",
    "validation_rows": "Observed labeled origins in the frozen validation years.",
    "test_rows": "Observed labeled origins in the frozen final test years.",
    "observed_other_rows": "Observed labeled origins outside the frozen split and purge years.",
    "positive_rows": "Rows with MARKET_SHARE_LOSS=1 in the named split.",
    "negative_rows": "Rows with MARKET_SHARE_LOSS=0 in the named split.",
}


def build_population_audit(panel, raw_frame, protocol):
    """Assign every scoped source grain exactly one terminal accounting stage."""
    grain = ["commodity_code", "partner_m49_code", "origin_year"]
    raw = raw_frame.copy().rename(columns={"calendar_year": "origin_year"})
    raw["partner_m49_code"] = raw.partner_m49_code.astype(str)
    raw["origin_year"] = raw.origin_year.astype(int)
    if raw.duplicated(grain).any() or panel.duplicated(grain).any():
        raise ValueError("Duplicate forecast grain in population audit")
    retained = raw.trade_value_usd.astype(float).gt(0) & raw.trade_quantity_tonnes.astype(float).gt(0)
    audit = raw[grain + ["trade_partner_key"]].copy()
    audit["input_retained"] = retained.to_numpy()
    details = panel[grain + ["target_year", "target_in_range", "exclusion_reason",
                             "label_status", "market_share_loss"]]
    audit = audit.merge(details, on=grain, how="left", validate="one_to_one")
    if audit.loc[audit.input_retained, "target_year"].isna().any() or (
            audit.loc[~audit.input_retained, "target_year"].notna().any()):
        raise ValueError("Raw/retained source grains do not reconcile")
    split_years = {year: name for name, years in protocol["splits"].items() for year in years}
    if len(split_years) != sum(len(years) for years in protocol["splits"].values()):
        raise ValueError("Split years overlap")
    def stage(row):
        if not row.input_retained:
            return "excluded_nonpositive_value_or_quantity"
        if row.exclusion_reason == "ORIGIN_SHARE_BELOW_1_PERCENT":
            return "excluded_origin_share_below_minimum"
        if row.exclusion_reason == "FEWER_THAN_THREE_PRECEDING_YEARS":
            return "excluded_insufficient_history"
        if not row.target_in_range:
            return "excluded_target_out_of_range"
        if row.label_status == "UNOBSERVED":
            return "unobserved_target_coverage"
        if row.label_status != "OBSERVED":
            raise ValueError("Eligible origin lacks a valid target state")
        name = split_years.get(row.origin_year)
        if name:
            return f"{name}_rows"
        if max(protocol["splits"]["train"]) < row.origin_year < min(protocol["splits"]["validation"]):
            return "purge_gap_rows"
        return "observed_other_rows"
    audit["terminal_stage"] = [stage(row) for row in audit.itertuples(index=False)]
    if audit.terminal_stage.isna().any() or not audit.terminal_stage.isin(TERMINAL_STAGES).all():
        raise ValueError("Missing terminal accounting stage")
    return audit.sort_values(grain).reset_index(drop=True)


def summarize_population(audit, protocol):
    """Reconcile nested eligibility counts and disjoint terminal counts."""
    def counts(frame):
        stage = frame.terminal_stage.value_counts()
        result = {name: int(stage.get(name, 0)) for name in TERMINAL_STAGES}
        result["raw_source_rows"] = len(frame)
        result["input_rows_retained"] = int(frame.input_retained.sum())
        result["eligible_origin_rows"] = sum(result[name] for name in (
            "excluded_target_out_of_range", "unobserved_target_coverage", "purge_gap_rows",
            "train_rows", "validation_rows", "test_rows", "observed_other_rows"))
        result["observed_labeled_rows"] = sum(result[name] for name in (
            "purge_gap_rows", "train_rows", "validation_rows", "test_rows", "observed_other_rows"))
        for name in ("train", "validation", "test"):
            subset = frame[frame.terminal_stage == f"{name}_rows"]
            result[f"{name}_positive_rows"] = int(subset.market_share_loss.eq(1).sum())
            result[f"{name}_negative_rows"] = int(subset.market_share_loss.eq(0).sum())
            if result[f"{name}_positive_rows"] + result[f"{name}_negative_rows"] != len(subset):
                raise ValueError(f"Nonbinary {name} labels")
        if sum(result[name] for name in TERMINAL_STAGES) != len(frame):
            raise ValueError("Terminal stages do not sum to raw rows")
        if result["input_rows_retained"] + result["excluded_nonpositive_value_or_quantity"] != len(frame):
            raise ValueError("Raw input reconciliation failed")
        if (result["excluded_origin_share_below_minimum"] + result["excluded_insufficient_history"] +
                result["eligible_origin_rows"] != result["input_rows_retained"]):
            raise ValueError("Origin eligibility reconciliation failed")
        if (result["observed_labeled_rows"] + result["unobserved_target_coverage"] +
                result["excluded_target_out_of_range"] != result["eligible_origin_rows"]):
            raise ValueError("Target-state reconciliation failed")
        return result
    overall = counts(audit)
    by_commodity = {commodity: counts(audit[audit.commodity_code == commodity])
                    for commodity in protocol["source_map"]}
    for name in overall:
        if sum(result[name] for result in by_commodity.values()) != overall[name]:
            raise ValueError(f"Commodity accounting does not reconcile: {name}")
    return {"overall": overall, "by_commodity": by_commodity,
            "terminal_stage_names": list(TERMINAL_STAGES),
            "stage_definitions": STAGE_DEFINITIONS}
