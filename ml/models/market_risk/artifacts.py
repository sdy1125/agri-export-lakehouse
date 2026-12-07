"""Resolve an explicit or unambiguous versioned run for research notebooks."""

import os
from pathlib import Path


HERE = Path(__file__).resolve().parent


def resolve_run(directory=None):
    """Use an explicit run, or the only complete local run; never guess latest."""
    requested = directory or os.environ.get("MARKET_RISK_RUN_DIR")
    if requested:
        path = Path(requested).expanduser().resolve()
        if not (path / "metrics.json").is_file():
            raise FileNotFoundError(f"No metrics.json in market-risk run: {path}")
        return path
    candidates = sorted((HERE / "outputs" / "runs").glob("*/*/metrics.json"))
    if len(candidates) != 1:
        raise RuntimeError(
            f"Expected one complete local run, found {len(candidates)}. "
            "Set MARKET_RISK_RUN_DIR to the intended versioned run directory.")
    return candidates[0].parent
