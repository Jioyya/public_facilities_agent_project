"""Reconcile archived citywide selection and network-review point sets."""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'outputs/experiments/quota-citywide-20261126'
OUT = ROOT / 'outputs/chapter6_freeze/selection_reconciliation.csv'

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def points(rows):
    return Counter((round(float(p['lon']), 6), round(float(p['lat']), 6)) for p in rows)

def main():
    records = []
    for arm in ('A0', 'A1', 'A2', 'A3'):
        review = read(RUN / f'merged-review-{arm}.json')
        for facility in ('小学', '基层医疗卫生机构'):
            selection = read(RUN / f'citywide-selection-{arm}-{facility}.json')
            result = next(x for x in review['results'] if x['facility_type'] == facility)
            selected, rejected = selection['selected'], selection['rejected']
            reasons = Counter(x.get('reason', '') for x in rejected)
            a, b = points(selected), points(result['new_points'])
            records.append(dict(方案=arm, 设施=facility, 生效上限=selection['quota'],
                输入=selection['n_candidates_input'], 入选=len(selected), 落选=len(rejected),
                间距冲突=sum(v for k,v in reasons.items() if 'separation' in k),
                零边际=sum(v for k,v in reasons.items() if 'zero_marginal' in k),
                其他原因=sum(v for k,v in reasons.items() if 'separation' not in k and 'zero_marginal' not in k),
                复评点数=result['new_facilities'], 点集一致=int(a == b),
                数量平衡=int(selection['n_candidates_input'] == len(selected) + len(rejected))))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=records[0].keys()); w.writeheader(); w.writerows(records)
    print(f'{len(records)} rows; balanced={sum(x["数量平衡"] for x in records)}; matching={sum(x["点集一致"] for x in records)}')

if __name__ == '__main__':
    main()
