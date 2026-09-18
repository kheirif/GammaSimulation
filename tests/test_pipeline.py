import json
import pandas as pd
import pytest
from gammasimulation.demo import create_demo
from gammasimulation.pipeline import prepare_output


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
