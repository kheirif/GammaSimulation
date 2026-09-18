"""Read-only workbook inventory and explicit, reviewed analysis pairing.

Workbook filenames are evidence, never aliases for an on-disk recording. Inferred
inventory rows and pairing candidates are not approved analysis inputs.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook

RECORD_COLUMNS = [
    "record_id", "filename", "subject", "phase", "condition", "run",
    "description", "notes", "sheet", "row", "column", "review_required",
    "review_reason", "variant", "ica_policy", "state_plan",
]
ISSUE_COLUMNS = ["issue", "filename", "sheet", "row", "detail"]
PAIR_COLUMNS = [
    "subject", "condition", "run", "pre_record_id", "post_record_id",
    "pre_filename", "post_filename", "pre_count", "post_count", "status", "reason",
]
MANIFEST_COLUMNS = [
    "subject", "session", "condition", "state", "phase", "path", "start_s",
    "stop_s", "approved", "ica_policy",
]
PAIR_KEY = ["subject", "session", "condition", "state"]
_FILENAME = re.compile(r"^[^/\\\n]+\.edf$", re.IGNORECASE)
_NAME = re.compile(r"^(?P<subject>.+?)_(?P<phase>pre|post)(?P<tail>.*)\.edf$", re.IGNORECASE)


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _filename_fields(filename: str) -> dict[str, str]:
    match = _NAME.fullmatch(filename)
    if match is None:
        return dict(subject="", phase="unknown", run="", variant="", name_condition="unknown")
    tail = match["tail"]
    name_condition = "control" if "control" in tail.lower() else (
        "stimulation" if "stim" in tail.lower() else "unknown"
    )
    residual = re.sub(r"^(?:stimcontrol|stim)", "", tail, flags=re.IGNORECASE)
    run_match = re.match(r"(\d+(?:_\d+)*)", residual)
    run = run_match[1] if run_match else ""
    variant = residual[len(run):]
    return dict(subject=match["subject"], phase=match["phase"].lower(),
                run=run, variant=variant, name_condition=name_condition)


def _description_condition(description: str) -> str:
    text = description.lower()
    # A control description can mention the upcoming stimulation; control wins.
    if re.search(r"\bcontrol\b", text):
        return "control"
    if re.search(r"eyes?\s+closed", text):
        return "eyes_closed"
    if re.search(r"\bstim(?:ulation)?\b|40\s*hz.*\bav\b", text):
        return "stimulation"
    return "unknown"


def _ica_policy(text: str) -> str:
    text = text.lower()
    if re.search(r"(?:did\s+not|not|never)\s+remove.*gamma|gamma.*(?:retained|preserved)", text):
        return "gamma_components_retained"
    if re.search(r"remov(?:ed|e).*gamma|gamma.*remov(?:ed|al)", text):
        return "gamma_components_removed"
    return "unknown"


def parse_workbook(path: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Inventory literal EDF cells across sheets without saving the workbook.

    Description is the cell immediately right of a filename; other non-empty
    cells on that row are notes. Sheet and one-based row/column are retained.
    Orphan descriptions are reported separately and are never forward-filled.
    All rows require review: filenames cannot establish visits, state boundaries,
    or matched processing. ``state_plan`` is a hint, not an epoch definition.
    """
    records: list[dict] = []
    issues: list[dict] = []

    def issue(kind: str, sheet: str, row: int, detail: str, filename: str = "") -> None:
        issues.append(dict(issue=kind, filename=filename, sheet=sheet, row=row, detail=detail))

    # No keep_vba/save operation is needed or used: the original file is read-only.
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in workbook:
            rows = list(sheet.iter_rows(values_only=True))
            cells = [(ri, ci, _text(value)) for ri, row in enumerate(rows, 1)
                     for ci, value in enumerate(row, 1) if _FILENAME.fullmatch(_text(value))]
            if not cells:
                if any(any(value is not None for value in row) for row in rows):
                    issue("non_record_sheet", sheet.title, 0,
                          "No EDF filenames found; sheet excluded from recording inventory.")
                continue
            filename_rows = {ri for ri, _, _ in cells}
            description_columns = {ci + 1 for _, ci, _ in cells}
            first_record_row = min(filename_rows)
            for ri, ci, filename in cells:
                row = rows[ri - 1]
                description = _text(row[ci]) if ci < len(row) else ""
                notes = " | ".join(_text(value) for j, value in enumerate(row, 1)
                                   if j not in {ci, ci + 1} and _text(value)
                                   and not _FILENAME.fullmatch(_text(value)))
                fields = _filename_fields(filename)
                condition = _description_condition(description)
                reasons = ["Review session identity and exact state boundaries"]
                if fields["phase"] == "unknown":
                    issue("unparsed_filename", sheet.title, ri, "Subject/pre/post phase could not be parsed.", filename)
                    reasons.append("Unrecognized filename pattern")
                name_condition = fields.pop("name_condition")
                if name_condition != "unknown" and condition != "unknown" and name_condition != condition:
                    issue("condition_conflict", sheet.title, ri,
                          f"Filename suggests {name_condition}; same-row description suggests {condition}.", filename)
                    reasons.append("Filename and description conflict")
                    condition = "unknown"
                if condition == "unknown":
                    reasons.append("Condition requires manual resolution")
                policy = _ica_policy(description + " " + notes)
                if policy == "unknown":
                    reasons.append("ICA/gamma-component policy undocumented")
                if fields["variant"] or "_" in fields["run"]:
                    reasons.append("Confirm literal filename variant and run meaning")
                state_plan = "MW_then_FA" if re.search(r"\bMW\b.*\bFA\b|\bMW\b.*\d+minFA\b", description, re.I) else "unknown"
                records.append(dict(record_id=f"{sheet.title}!R{ri}C{ci}", filename=filename,
                                    **fields, condition=condition, description=description,
                                    notes=notes, sheet=sheet.title, row=ri, column=ci,
                                    review_required=True, review_reason="; ".join(reasons),
                                    ica_policy=policy, state_plan=state_plan))
            for ri, row in enumerate(rows, 1):
                if ri in filename_rows or ri < first_record_row:
                    continue
                descriptions = [_text(row[ci - 1]) for ci in description_columns if ci <= len(row)]
                if any(descriptions):
                    issue("orphan_description", sheet.title, ri,
                          "No filename on row; not assigned to a recording: "
                          + " | ".join(_text(v) for v in row if _text(v)))
    finally:
        workbook.close()
    frame = pd.DataFrame(records, columns=RECORD_COLUMNS)
    if not frame.empty:
        for _, row in frame[frame["filename"].str.casefold().duplicated(keep=False)].iterrows():
            issue("duplicate_filename", row["sheet"], int(row["row"]),
                  "Filename occurs more than once; retain all provenance and resolve manually.", row["filename"])
    return frame, pd.DataFrame(issues, columns=ISSUE_COLUMNS)


def candidate_pairs(records: pd.DataFrame) -> pd.DataFrame:
    """Return conservative pairing hints; no output row is analysis-approved.

    Groups use subject/condition/run inferred from source labels. Ambiguous
    multiplicities, processing mismatches, and unknown conditions stay blocked.
    Literal suffix variants are retained, never collapsed or used as aliases.
    """
    if records.empty:
        return pd.DataFrame(columns=PAIR_COLUMNS)
    required = {"subject", "condition", "run", "phase", "record_id", "filename", "ica_policy", "variant"}
    if missing := required - set(records.columns):
        raise ValueError(f"Inventory missing columns: {sorted(missing)}")
    result = []
    for key, group in records.groupby(["subject", "condition", "run"], dropna=False, sort=True):
        pre, post = group[group.phase == "pre"], group[group.phase == "post"]
        status, reason = "manual_review", "Requires explicit reviewed manifest with session and state boundaries"
        if len(pre) != 1 or len(post) != 1:
            status, reason = "blocked_multiplicity", "Exactly one pre and one post candidate required; resolve missing/duplicate/variant recordings"
        elif not key[0] or key[1] == "unknown":
            status, reason = "blocked_metadata", "Subject or condition unresolved"
        elif pre.iloc[0].ica_policy == "unknown" or post.iloc[0].ica_policy == "unknown":
            status, reason = "blocked_ica_policy", "Document ICA/gamma-component handling for both recordings"
        elif pre.iloc[0].ica_policy != post.iloc[0].ica_policy:
            status, reason = "blocked_ica_policy", "Pre/post ICA/gamma-component handling differs"
        elif pre.iloc[0].variant != post.iloc[0].variant or "_" in str(key[2]):
            status, reason = "blocked_variant", "Confirm filename variant and run equivalence without renaming source files"
        result.append(dict(zip(["subject", "condition", "run"], key)) | {
            "pre_record_id": " | ".join(pre.record_id), "post_record_id": " | ".join(post.record_id),
            "pre_filename": " | ".join(pre.filename), "post_filename": " | ".join(post.filename),
            "pre_count": len(pre), "post_count": len(post), "status": status, "reason": reason,
        })
    return pd.DataFrame(result, columns=PAIR_COLUMNS)


def load_manifest(path: str | Path, data_root: str | Path) -> pd.DataFrame:
    """Validate an explicit CSV manifest and return only approved analysis rows.

    Pair key: subject/session/condition/state, with exactly one pre and one post.
    ``session`` identifies a reviewed matched pre/post visit/run pair. Start and
    stop seconds are explicit half-open boundaries; equal planned durations and
    matching documented ICA policies are required. Disk paths are resolved
    literally; suffixes are never removed and no nearest-name matching occurs.
    Data-root-relative or explicitly absolute EDF paths are accepted. Unapproved
    draft rows are retained in the user's CSV but excluded from the result.
    """
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    if missing := set(MANIFEST_COLUMNS) - set(frame.columns):
        raise ValueError(f"Manifest missing required columns: {sorted(missing)}")
    frame = frame.apply(lambda column: column.str.strip())
    approval_map = {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}
    approved = frame.approved.str.lower().map(approval_map)
    if approved.isna().any():
        raise ValueError("approved must explicitly be true/false, yes/no, or 1/0 on every row")
    frame = frame.loc[approved].copy()
    if frame.empty:
        raise ValueError("Manifest has no approved rows; complete and review the manifest before analysis")
    for column in MANIFEST_COLUMNS:
        if frame[column].eq("").any():
            raise ValueError(f"Approved rows require explicit {column}")
    frame["phase"] = frame.phase.str.lower()
    if not frame.phase.isin(["pre", "post"]).all():
        raise ValueError("Approved phase must be pre or post")
    for column in ["subject", "session", "condition", "state", "ica_policy"]:
        if frame[column].str.casefold().isin(["unknown", "unreviewed", "tbd", "nan", "none"]).any():
            raise ValueError(f"Approved {column} must be explicitly reviewed, not unknown")
    for column in ["start_s", "stop_s"]:
        frame[column] = pd.to_numeric(frame[column], errors="raise")
        if not np.isfinite(frame[column]).all():
            raise ValueError(f"{column} must be finite")
    if ((frame.start_s < 0) | (frame.stop_s <= frame.start_s)).any():
        raise ValueError("Approved intervals require 0 <= start_s < stop_s")
    root = Path(data_root).expanduser().resolve()
    paths = []
    for value in frame.path:
        resolved = Path(value).expanduser()
        resolved = (root / resolved).resolve() if not resolved.is_absolute() else resolved.resolve()
        if resolved.suffix.lower() != ".edf":
            raise ValueError(f"Expected literal EDF path: {value}")
        if not resolved.is_file():
            raise FileNotFoundError(f"EDF not found (no filename aliases are applied): {resolved}")
        paths.append(str(resolved))
    frame["path"] = paths
    frame["filename"] = [Path(value).name for value in paths]
    if frame.duplicated(PAIR_KEY + ["phase"]).any():
        raise ValueError("Duplicate approved pre/post entry for a subject/session/condition/state pair")
    for key, group in frame.groupby(PAIR_KEY, sort=False):
        if set(group.phase) != {"pre", "post"} or len(group) != 2:
            raise ValueError(f"Incomplete reviewed pre/post pair: {key}")
        if group.ica_policy.str.casefold().nunique() != 1:
            raise ValueError(f"ICA policies differ within pair: {key}")
        durations = group.stop_s - group.start_s
        if not np.allclose(durations, durations.iloc[0], rtol=0, atol=1e-6):
            raise ValueError(f"Pre/post planned window durations differ: {key}")
    # Reusing the same samples under multiple labels would inflate observations.
    for source, group in frame.groupby("path", sort=False):
        intervals = group.sort_values("start_s")
        if len(intervals) > 1 and (intervals.start_s.to_numpy()[1:] < np.maximum.accumulate(intervals.stop_s.to_numpy())[:-1]).any():
            raise ValueError(f"Overlapping approved intervals reuse the same EDF samples: {source}")
    if "record_id" not in frame:
        frame["record_id"] = frame[PAIR_KEY + ["phase"]].agg(":".join, axis=1)
    if frame.record_id.eq("").any() or frame.record_id.duplicated().any():
        raise ValueError("Approved record_id values must be nonempty and unique")
    frame["approved"] = True
    return frame.reset_index(drop=True)
