"""Strict, explicitly specified electrode-region summaries for paired EEG analysis.

This is an analysis helper, not proof of prospective registration. A primary
ROI specification must be locked by the study owner *before* outcome inspection.
Missing/invalid ROI channels cannot silently change the electrode region.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .statistics import paired_comparisons


REQUIRED_SPEC = {"condition", "state", "feature", "channels", "locked_before_analysis"}
RECORD_KEYS = ["subject", "session", "condition", "state", "phase"]
FEATURE_KEYS = [*RECORD_KEYS, "channel", "feature", "value"]


def read_roi_spec(path: str | Path) -> dict:
    """Read an owner-reviewed ROI specification; do not infer an ROI from data."""
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        raise ValueError("ROI specification must be a JSON object")
    if set(spec) != REQUIRED_SPEC:
        raise ValueError(f"ROI specification needs exactly {sorted(REQUIRED_SPEC)}")
    for name in ("condition", "state", "feature"):
        if not isinstance(spec[name], str) or not spec[name].strip():
            raise ValueError(f"ROI {name} must be a nonempty exact value")
        if spec[name].strip().lower() in {"unknown", "tbd", "none"}:
            raise ValueError(f"ROI {name} requires protocol review")
    channels = spec["channels"]
    if (not isinstance(channels, list) or len(channels) < 2 or
        not all(isinstance(c, str) and c.strip() == c and c for c in channels) or
        len(set(channels)) != len(channels)):
        raise ValueError("ROI channels must be at least two unique exact channel names")
    if not isinstance(spec["locked_before_analysis"], bool):
        raise ValueError("locked_before_analysis must be an explicit boolean")
    if not spec["feature"].endswith("_log10_power_uv2"):
        raise ValueError("Current ROI comparisons require a log10 absolute power feature")
    return spec


def roi_recording_features(features: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Average fixed ROI log10-power channels per recording, without cherry-picking.

    A missing channel fails closed. A present but nonfinite channel makes the
    entire recording ROI NaN, so the downstream paired test drops its pair.
    """
    if missing := set(FEATURE_KEYS) - set(features.columns):
        raise ValueError(f"Recording feature table missing {sorted(missing)}")
    scope = features.loc[
        features.condition.eq(spec["condition"]) & features.state.eq(spec["state"])
    ]
    if scope.empty:
        raise ValueError("No recordings match the specified ROI condition and state")
    sample_keys = scope[RECORD_KEYS].drop_duplicates()
    frame = scope.loc[
        scope.feature.eq(spec["feature"]) & scope.channel.isin(spec["channels"])
    ]
    if frame.duplicated([*RECORD_KEYS, "channel"]).any():
        raise ValueError("Duplicate ROI channel features for one recording")
    expected = set(spec["channels"])
    records = []
    for key in sample_keys.itertuples(index=False, name=None):
        sample = frame
        for column, value in zip(RECORD_KEYS, key):
            sample = sample.loc[sample[column].eq(value)]
        observed = set(sample.channel)
        if observed != expected:
            raise ValueError(
                f"ROI channels absent for {key}: {sorted(expected - observed)}; "
                "do not silently change the ROI"
            )
        values = pd.to_numeric(sample.value, errors="coerce").to_numpy(dtype=float)
        value = float(np.mean(values)) if np.isfinite(values).all() else np.nan
        records.append(dict(zip(RECORD_KEYS, key)) | {
            "channel": "locked_roi", "feature": spec["feature"], "value": value,
            "n_roi_channels": len(expected), "roi_channels": ",".join(spec["channels"]),
        })
    return pd.DataFrame(records)


def analyze_roi(features: pd.DataFrame, spec: dict):
    """Return ROI recording features, paired subjects, and one ROI contrast."""
    records = roi_recording_features(features, spec)
    session_pairs, subject_pairs, tests = paired_comparisons(records)
    if len(tests) != 1:
        raise ValueError("Primary ROI specification must define exactly one comparison")
    tests["analysis_design"] = (
        "owner_attested_locked_primary" if spec["locked_before_analysis"]
        else "draft_roi_exploratory"
    )
    # A difference of log10 band powers gives a geometric fold change.
    tests["geometric_power_ratio_post_over_pre"] = np.power(
        10.0, tests["mean_delta"].to_numpy(dtype=float)
    )
    tests["roi_channels"] = ",".join(spec["channels"])
    return records, session_pairs, subject_pairs, tests
