import numpy as np
import pandas as pd
import pytest
from gammasimulation.statistics import paired_comparisons, benjamini_hochberg


def make_features(n=3, sessions=2):
    return pd.DataFrame([
        dict(subject=f'S{i}', session=f'{j}', condition='rest', state='MW',
             channel='O1', feature='gamma', phase=phase, value=value)
        for i in range(n) for j in range(sessions)
        for phase, value in [('pre', 10 + j), ('post', 11 + j + i)]
    ])


def test_sessions_do_not_inflate_subject_count():
    pairs, subjects, tests = paired_comparisons(make_features())
    assert len(pairs) == 6 and len(subjects) == 3
    assert tests.iloc[0].n_subjects == 3
    assert tests.iloc[0].mean_delta == 2
    assert tests.iloc[0].cohen_dz == 2
    assert tests.iloc[0].ci95_low < 2 < tests.iloc[0].ci95_high


def test_single_subject_never_gets_p_value():
    _, _, tests = paired_comparisons(make_features(1, 10))
    assert tests.iloc[0].n_subjects == 1
    assert np.isnan(tests.iloc[0].p_t)
    assert np.isnan(tests.iloc[0].p_wilcoxon)


def test_duplicates_and_missing_phases_rejected():
    x = make_features()
    with pytest.raises(ValueError, match='Duplicate'):
        paired_comparisons(pd.concat([x, x.iloc[:1]]))
    with pytest.raises(ValueError, match='both phases'):
        paired_comparisons(x.iloc[1:])


def test_missing_features_exclude_whole_session_pair():
    x = make_features()
    x.loc[0, 'value'] = np.nan
    pairs, subjects, tests = paired_comparisons(x)
    assert tests.iloc[0].n_sessions_excluded == 1
    assert subjects.loc[subjects.subject == 'S0', 'n_sessions'].iloc[0] == 1


def test_bh_known_values():
    assert np.allclose(benjamini_hochberg([0.01, 0.04, 0.03, np.nan])[:3],
                       [0.03, 0.04, 0.04])
    assert np.isnan(benjamini_hochberg([np.nan])[0])
