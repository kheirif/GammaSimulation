"""Command line tools; write derived files only, never modify an input workbook."""
from __future__ import annotations
import argparse
import json
from pathlib import Path

from .metadata import parse_workbook, candidate_pairs
from .pipeline import prepare_output, provenance, run_manifest, sha256
from .signals import analyze_edf, inspect_edf


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    inventory = sub.add_parser('inventory', help='Read workbook and report unresolved records')
    inventory.add_argument('--workbook', required=True)
    inventory.add_argument('--data-root', help='Check exact filenames recursively in this folder')
    inventory.add_argument('--out', required=True)
    inspect = sub.add_parser('inspect', help='Read nonidentifying EDF header summary')
    inspect.add_argument('edf')
    inspect.add_argument('--out', help='Optional JSON output file')
    qc = sub.add_parser('qc', help='QC one EDF; no task label or pre/post pairing inferred')
    qc.add_argument('edf')
    qc.add_argument('--out', required=True)
    qc.add_argument('--config')
    qc.add_argument('--start', type=float, default=0)
    qc.add_argument('--stop', type=float)
    run = sub.add_parser('run', help='Process an explicitly reviewed paired manifest')
    run.add_argument('--manifest', required=True)
    run.add_argument('--data-root', required=True)
    run.add_argument('--config')
    run.add_argument('--roi-spec', help='JSON specification of one fixed ROI contrast; never inferred from outcomes')
    run.add_argument('--out', required=True)
    demo = sub.add_parser('demo', help='Generate labeled synthetic EDFs and run the pipeline')
    demo.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    try:
        config = json.loads(Path(args.config).read_text()) if getattr(args, 'config', None) else None
        if args.command == 'inventory':
            out = prepare_output(args.out)
            before_hash = sha256(args.workbook)
            records, issues = parse_workbook(args.workbook)
            if sha256(args.workbook) != before_hash:
                raise ValueError("Workbook changed during inspection; discard this inventory and check the source")
            if args.data_root:
                paths = [p for p in Path(args.data_root).rglob('*') if p.is_file() and p.suffix.lower() == '.edf']
                records['exact_file_matches'] = records.filename.map(lambda name: sum(p.name == name for p in paths))
                known = set(records.filename)
                extras = [p.name for p in paths if p.name not in known]
                (out / 'unlisted_files.json').write_text(json.dumps(extras, indent=2))
            records.to_csv(out / 'records.csv', index=False)
            issues.to_csv(out / 'issues.csv', index=False)
            candidate_pairs(records).to_csv(out / 'pairing_candidates.csv', index=False)
            (out / 'provenance.json').write_text(json.dumps(provenance(None, [args.workbook]), indent=2))
            print(f'{len(records)} records; {len(issues)} review issues. No pairs auto-approved. Outputs: {out}')
        elif args.command == 'inspect':
            result = json.dumps(inspect_edf(args.edf), indent=2)
            if args.out:
                p = Path(args.out)
                if p.exists():
                    raise ValueError('Inspection output already exists; choose a new path')
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(result, encoding='utf-8')
            print(result)
        elif args.command == 'qc':
            out = prepare_output(args.out)
            (out / 'provenance.json').write_text(json.dumps(provenance(config, [args.edf]), indent=2))
            analyze_edf(args.edf, out, config=config, start_s=args.start, stop_s=args.stop)
            print(f'QC outputs: {out}; task boundaries and condition remain unassigned.')
        elif args.command == 'run':
            result = run_manifest(args.manifest, args.data_root, args.out, config=config,
                                  roi_spec_path=args.roi_spec)
            print(f'{len(result)} feature contrasts written to {args.out}')
        else:
            from .demo import create_demo
            create_demo(args.out)
            print(f'Synthetic demonstration only: {args.out}')
    except (ValueError, FileNotFoundError) as exc:
        parser.exit(2, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
