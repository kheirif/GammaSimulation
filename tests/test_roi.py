"""The ROI never treats electrode/epoch/run counts as independent participants."""
import numpy as np
import pandas as pd
import pytest

from gammasimulation.roi import analyze_roi, read_roi_spec, roi_recording_features


def observations(n_subjects=3, sessions=2):
    rows = []
    for subject in range(n_subjects):
        for session in range(sessions):
            for phase in ("pre", "post"):
                for channel in ("P3", "P4"):
                    rows.append({
                        "subject": f"S{subject}", "session": f"run{session}",
                        "condition": "eyes_closed", "state": "MW",
                        "phase": phase, "channel": channel,
                        "feature": "gamma_40_log10_power_uv2",
                        "value": 1.0 + (0.1 * (subject + 1) if phase == "post" else 0.0)
                                 + (0.02 if channel == "P4" else 0.0),
                    })
    return pd.DataFrame(rows)


@pytest.fixture
def spec():
    return {
        "condition": "eyes_closed",
        "state": "MW",
        "feature": "gamma_40_log10_power_uv2",
        "channels": ["P3", "P4"],
        "locked_before_analysis": False,
    }


def test_roi_preserves_independent_subject_count_and_ratio(spec):
    recordings, sessions, subjects, result = analyze_roi(observations(), spec)
    assert len(recordings) == 12
    assert len(sessions) == 6
    assert len(subjects) == 3
    assert result.iloc[0].n_subjects == 3
    assert result.iloc[0].mean_delta == pytest.approx(0.2)
    assert result.iloc[0].geometric_power_ratio_post_over_pre == pytest.approx(10 ** 0.2)
    assert result.iloc[0].analysis_design == "draft_roi_exploratory"


def test_roi_single_subject_has_no_population_p_value(spec):
    _, _, _, results = analyze_roi(observations(n_subjects=1, sessions=6), spec)
    assert results.iloc[0].n_subjects == 1
    assert np.isnan(results.iloc[0].p_t)


def test_roi_fails_closed_when_electrode_missing(spec):
    x = observations()
    x = x.drop(x[(x.subject == "S0") & (x.phase == "pre") & (x.channel == "P4")].index[:1])
    with pytest.raises(ValueError, match="ROI channels absent"):
        roi_recording_features(x, spec)


def test_nonfinite_channel_excludes_whole_visit_pair(spec):
    x = observations()
    x.loc[0, "value"] = np.nan
    _, sessions, subjects, tests = analyze_roi(x, spec)
    assert sessions.complete.sum() == 5
    assert tests.iloc[0].n_sessions_excluded == 1
    assert subjects.loc[subjects.subject == "S0", "n_sessions"].iloc[0] == 1


def test_roi_spec_validation(tmp_path, spec):
    path = tmp_path / "roi.json"
    import json
    path.write_text(json.dumps(spec))
    assert read_roi_spec(path)["locked_before_analysis"] is False
    path.write_text(json.dumps({**spec, "channels": ["P3", "P3"]}))
    with pytest.raises(ValueError, match="unique"):
        read_roi_spec(path)
    path.write_text(json.dumps({**spec, "locked_before_analysis": "yes"}))
    with pytest.raises(ValueError, match="boolean"):
        read_roi_spec(path)
