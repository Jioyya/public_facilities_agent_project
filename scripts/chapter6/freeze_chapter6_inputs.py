"""Inventory chapter 6 inputs without changing historical runs."""
import collections
import hashlib
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs' / 'chapter6_freeze'
RUNS = [(f'{label}{phase}', f'outputs/experiments/quota-citywide-20261126/Pass{phase}', facility)
        for phase in ('A', 'B')
        for label, facility in (('小学', '小学'), ('医疗', '基层医疗卫生机构'))]

def read_jsonl(path):
    with path.open(encoding='utf-8-sig') as f:
        return [json.loads(line) for line in f if line.strip()]

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {'extracted_at': datetime.now().astimezone().isoformat(), 'runs': {}}
    for name, directory, facility in RUNS:
        base = ROOT / directory
        manifest = json.loads((base / 'manifest.json').read_text(encoding='utf-8-sig'))
        files = {}
        for filename in ('manifest.json', 'status.jsonl', 'results.jsonl', 'audit.jsonl'):
            path = base / filename
            if not path.exists():
                files[filename] = {'available': False}
                continue
            files[filename] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size, 'mtime': datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat()}
        statuses = [x for x in read_jsonl(base / 'status.jsonl') if x.get('facility_type') == facility]
        results = [x for x in read_jsonl(base / 'results.jsonl') if x.get('facility_type') == facility]
        status_counts = collections.Counter(x['street_name'] for x in statuses)
        finals = [x for x in results if x.get('final_selection') is True]
        final_counts = collections.Counter(x['street_name'] for x in finals)
        planned = set(manifest.get('street_names', []))
        report['runs'][name] = {'path': directory, 'facility': facility, 'run_id': manifest.get('run_id'),
            'manifest_planned_combos_all_types': manifest.get('planned_combos'), 'planned_streets': len(planned),
            'status_records': len(statuses), 'status_unique_streets': len(status_counts),
            'duplicate_status_streets': {k:v for k,v in status_counts.items() if v > 1},
            'planned_without_status': sorted(planned - set(status_counts)),
            'completed_records': sum(x.get('completed') is True for x in statuses),
            'diagnosis_status': dict(collections.Counter(x.get('stage_status', {}).get('diagnosis', 'missing') for x in statuses)),
            'result_status_by_arm': {arm: dict(collections.Counter(x.get('status', 'missing') for x in results if x.get('arm') == arm)) for arm in sorted(set(x.get('arm', '') for x in results))},
            'final_records': len(finals), 'final_unique_streets': len(final_counts),
            'duplicate_final_streets': {k:v for k,v in final_counts.items() if v > 1},
            'final_rounds': dict(collections.Counter(x.get('round_id', 'missing') for x in finals)),
            'parameters': {k: manifest.get(k) for k in ('seed','accessibility_mode','nsga2_population','nsga2_generations','started_at','finished_at')}, 'files': files}
    (OUT / 'input_inventory.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, run in report['runs'].items():
        print(name, 'planned', run['planned_streets'], 'status', run['status_unique_streets'], 'completed', run['completed_records'], 'final', run['final_unique_streets'], 'rounds', run['final_rounds'], 'arms', run['result_status_by_arm'])

if __name__ == '__main__':
    main()
