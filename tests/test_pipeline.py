import json
import pandas as pd
import pytest
from gammasimulation.demo import create_demo
from gammasimulation.pipeline import prepare_output, run_manifest


def test_synthetic_edf_end_to_end(tmp_path):
    results = create_demo(tmp_path / 'demo')
    gamma = results[results.feature == 'gamma_40_power_uv2']
    assert (gamma.mean_delta > 0).all()
    assert (gamma.n_subjects == 4).all()
    out = tmp_path / 'demo' / 'results'
    assert (out / 'paired_statistics.csv').exists()
    assert (out / 'recordings' / '0000' / 'psd.png').exists()
    assert json.loads((out / 'summary.json').read_text())['status'] == 'complete'
    assert len(pd.read_csv(out / 'manifest_used.csv')) == 8


def test_existing_outputs_are_not_overwritten(tmp_path):
    (tmp_path / 'result.csv').write_text('keep')
    with pytest.raises(ValueError, match='new or empty'):
        prepare_output(tmp_path)
    assert (tmp_path / 'result.csv').read_text() == 'keep'


def test_optional_roi_and_paired_qc_files(tmp_path):
    # Synthetic only: no real participant data are included in Git.
    base = tmp_path / 'study'
    create_demo(base)
    spec = base / 'roi.json'
    spec.write_text(json.dumps({
        "condition": "synthetic_rest", "state": "synthetic",
        "feature": "gamma_40_log10_power_uv2",
        "channels": ["P3", "P4", "O1", "O2"],
        "locked_before_analysis": False,
    }))
    out = base / 'roi_results'
    run_manifest(base / 'synthetic_manifest.csv', base / 'synthetic_data', out,
                 config={'line_frequency_hz': 50}, roi_spec_path=spec)
    roi = pd.read_csv(out / 'roi_statistics.csv')
    quality = pd.read_csv(out / 'pair_quality_summary.csv')
    summary = json.loads((out / 'summary.json').read_text())
    assert len(roi) == 1
    assert roi.iloc[0].n_subjects == 4
    assert roi.iloc[0].geometric_power_ratio_post_over_pre > 1
    assert (out / 'roi_recording_features.csv').exists()
    assert len(quality) == 4
    assert quality.numeric_qc_review_required.all()  # 20-second synthetic runs
    assert summary['human_qc_review_required']
    assert summary['roi_analysis']['status'] == 'draft_roi_exploratory'
    assert any(row['filename'] == 'roi.json'
               for row in json.loads((out / 'provenance.json').read_text())['inputs'])
