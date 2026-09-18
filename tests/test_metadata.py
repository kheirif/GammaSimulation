"""Metadata tests use synthetic workbooks and never rewrite study inputs."""

import hashlib

import pandas as pd
import pytest
from openpyxl import Workbook

from gammasimulation.metadata import candidate_pairs, load_manifest, parse_workbook


def write_workbook(path, rows, extra_sheet=False):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Inventory"
    for row in rows:
        sheet.append(row)
    if extra_sheet:
        workbook.create_sheet("Behavior").append(["Pre Treatment", "Post Treatment"])
    workbook.save(path)
    workbook.close()


def test_sparse_layout_orphan_conflict_and_source_unchanged(tmp_path):
    path = tmp_path / "inventory.xlsm"
    write_workbook(path, [
        [None, "Pre series is before treatment"],
        [],
        [None, "FK_pre01c.edf", "eyes closed 3min MW --> 3minFA"],
        [None, "FK_post01c.edf", "eyes closed 3min MW --> 3minFA", "Did not remove Gamma frequency ICA"],
        [None, "FK_postStimControl_c.edf", "40Hz AV stim 3min MW -->3min FA"],
        [None, None, "eyes open 3min MW -->3min FA Control before 40Hz AV stimulation", "Gamma ICA retained"],
    ], extra_sheet=True)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    records, issues = parse_workbook(path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original
    assert len(records) == 3
    assert records.filename.tolist() == ["FK_pre01c.edf", "FK_post01c.edf", "FK_postStimControl_c.edf"]
    assert records.iloc[0][["sheet", "row", "column"]].tolist() == ["Inventory", 3, 2]
    assert records.iloc[0].condition == "eyes_closed"
    assert records.iloc[0].state_plan == "MW_then_FA"
    assert records.iloc[0].ica_policy == "unknown"
    assert records.iloc[1].ica_policy == "gamma_components_retained"
    assert records.iloc[2].condition == "unknown"
    assert records.review_required.all()
    assert set(issues.issue) == {"condition_conflict", "orphan_description", "non_record_sheet"}
    assert issues.loc[issues.issue == "orphan_description", "row"].tolist() == [6]
    assert "eyes open" not in records.iloc[2].description


def test_duplicate_literals_and_variants_remain_distinct(tmp_path):
    path = tmp_path / "inventory.xlsx"
    write_workbook(path, [
        ["FK_pre01c.edf", "eyes closed"],
        ["FK_pre01c.edf", "eyes closed"],
        ["FK_post01c.edf", "eyes closed"],
        ["FK_Prestim01_02.edf", "40Hz AV stim"],
        ["FK_preStim01c1.edf", "40Hz AV stim"],
    ])
    records, issues = parse_workbook(path)
    assert len(records) == 5
    assert (issues.issue == "duplicate_filename").sum() == 2
    assert records.iloc[3].run == "01_02"
    assert records.iloc[4].variant == "c1"
    candidates = candidate_pairs(records)
    closed = candidates[candidates.condition == "eyes_closed"].iloc[0]
    assert closed.status == "blocked_multiplicity"
    assert closed.pre_count == 2
    assert closed.post_filename == "FK_post01c.edf"


def test_ica_and_variants_gate_pair_candidates(tmp_path):
    path = tmp_path / "inventory.xlsx"
    rows = [
        ["FK_pre01c.edf", "eyes closed"],
        ["FK_post01c.edf", "eyes closed", "Did not remove Gamma frequency ICA"],
        ["FK_preStim02c1.edf", "40Hz AV stim", "Did not remove gamma ICs"],
        ["FK_postStim02c.edf", "40Hz AV stim", "Did not remove gamma ICs"],
        ["AB_pre01c.edf", "eyes closed", "Did not remove gamma ICs"],
        ["AB_post01c.edf", "eyes closed", "Did not remove gamma ICs"],
    ]
    write_workbook(path, rows)
    records, _ = parse_workbook(path)
    candidates = candidate_pairs(records)
    assert candidates[(candidates.subject == "FK") & (candidates.condition == "eyes_closed")].iloc[0].status == "blocked_ica_policy"
    assert candidates[candidates.condition == "stimulation"].iloc[0].status == "blocked_variant"
    assert candidates[candidates.subject == "AB"].iloc[0].status == "manual_review"
    assert not candidates.status.eq("approved").any()


@pytest.fixture
def manifest_rows(tmp_path):
    # Empty files suffice: this module validates metadata/path identity, not EDF payloads.
    for name in ["pre.edf", "post.edf"]:
        (tmp_path / name).touch()
    return [dict(subject="001", session="pair01", condition="eyes_closed", state="MW",
                 phase=phase, path=f"{phase}.edf", start_s="5", stop_s="65", approved="true",
                 ica_policy="gamma_components_retained") for phase in ["pre", "post"]]


def write_manifest(tmp_path, rows):
    path = tmp_path / "manifest.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_manifest_explicit_pairs_and_leading_zero_subjects(tmp_path, manifest_rows):
    draft = {key: "" for key in manifest_rows[0]}
    draft["approved"] = "false"
    result = load_manifest(write_manifest(tmp_path, manifest_rows + [draft]), tmp_path)
    assert len(result) == 2
    assert result.subject.tolist() == ["001", "001"]
    assert result.start_s.tolist() == [5, 5]
    assert result.path.tolist() == [str(tmp_path / "pre.edf"), str(tmp_path / "post.edf")]
    assert result.approved.all()
    assert result.record_id.is_unique


def test_manifest_no_implicit_filename_alias(tmp_path, manifest_rows):
    (tmp_path / "FK_post01.edf").touch()
    manifest_rows[1]["path"] = "FK_post01c.edf"
    with pytest.raises(FileNotFoundError, match="no filename aliases"):
        load_manifest(write_manifest(tmp_path, manifest_rows), tmp_path)


@pytest.mark.parametrize("column,value,match", [
    ("state", "unknown", "state"),
    ("start_s", "", "start_s"),
    ("start_s", "-1", "start_s"),
    ("stop_s", "inf", "finite"),
    ("stop_s", "0", "start_s"),
    ("stop_s", "70", "durations differ"),
    ("ica_policy", "unknown", "ica_policy"),
    ("ica_policy", "gamma_components_removed", "ICA policies differ"),
    ("approved", "perhaps", "approved"),
])
def test_manifest_rejects_unresolved_or_incomparable_rows(tmp_path, manifest_rows, column, value, match):
    manifest_rows[1][column] = value
    with pytest.raises(ValueError, match=match):
        load_manifest(write_manifest(tmp_path, manifest_rows), tmp_path)


def test_manifest_rejects_duplicate_pair_and_unmatched_phase(tmp_path, manifest_rows):
    with pytest.raises(ValueError, match="Duplicate approved"):
        load_manifest(write_manifest(tmp_path, manifest_rows + [manifest_rows[0]]), tmp_path)
    with pytest.raises(ValueError, match="Incomplete reviewed"):
        load_manifest(write_manifest(tmp_path, manifest_rows[:1]), tmp_path)


def test_manifest_rejects_reusing_overlapping_samples(tmp_path, manifest_rows):
    overlap = [row | {"state": "FA", "start_s": "60", "stop_s": "120"} for row in manifest_rows]
    with pytest.raises(ValueError, match="Overlapping approved"):
        load_manifest(write_manifest(tmp_path, manifest_rows + overlap), tmp_path)
    adjacent = [row | {"state": "FA", "start_s": "65", "stop_s": "125"} for row in manifest_rows]
    assert len(load_manifest(write_manifest(tmp_path, manifest_rows + adjacent), tmp_path)) == 4


def test_empty_inventory_retains_schema(tmp_path):
    path = tmp_path / "empty.xlsx"
    write_workbook(path, [["No recordings supplied"]])
    records, issues = parse_workbook(path)
    assert records.empty
    assert {"filename", "phase", "condition", "run"} <= set(records)
    assert candidate_pairs(records).empty
    assert issues.iloc[0].issue == "non_record_sheet"
