"""Export paired round and arm comparisons from the archived formal records."""
import csv
import json
from pathlib import Path
from statistics import median
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'outputs/experiments/quota-citywide-20261126'
OUT = ROOT / 'outputs/chapter6_freeze'

def rows(phase):
    with (RUN / phase / 'results.jsonl').open(encoding='utf-8-sig') as f:
        return [json.loads(line) for line in f if line.strip()]

def pointset(row):
    selected = row.get('selected')
    if selected is None:
        selected = json.loads(row.get('selected_json') or '[]')
    return {(round(float(x['lon']), 5), round(float(x['lat']), 5)) for x in selected}

def main():
    a, b = rows('PassA'), rows('PassB')
    pairs, changes = [], []
    for facility in ('小学', '基层医疗卫生机构'):
        a0 = {r['street_name']: r for r in a if r['facility_type'] == facility and r.get('round_id') == 'R0' and r.get('status') == 'ok' and r.get('method') != 'scale_sufficient_no_build'}
        final = {r['street_name']: r for r in a if r['facility_type'] == facility and r.get('final_selection') and r.get('status') == 'ok' and r.get('method') != 'scale_sufficient_no_build'}
        b2 = {r['street_name']: r for r in b if r['facility_type'] == facility and r['arm'] == 'A2' and r.get('status') == 'ok'}
        for label, left, right in [('R0-A2', b2, a0), ('终选-A2', b2, final), ('终选-R0', a0, final)]:
            for metric, old, new in [('覆盖率', 'after_coverage' if label.endswith('A2') else 'coverage', 'coverage'), ('基尼', 'after_gini' if label.endswith('A2') else 'accessibility_gini', 'accessibility_gini'), ('出行分钟', 'after_travel' if label.endswith('A2') else 'travel_min', 'travel_min')]:
                vals = [right[k][new]-left[k][old] for k in sorted(left.keys() & right.keys()) if left[k].get(old) is not None and right[k].get(new) is not None]
                nonzero = [v for v in vals if abs(v) > 1e-9]
                p = wilcoxon(nonzero, alternative='two-sided').pvalue if nonzero else None
                pairs.append([facility, label, metric, len(vals), len(nonzero), median(vals) if vals else '', p if p is not None else '未检验'])
            for street in sorted(left.keys() & right.keys()):
                x, y = pointset(left[street]), pointset(right[street])
                changes.append([facility,label,street,len(x),len(y),len(x&y),len(y-x),len(x-y),len(y)-len(x),int(x==y)])
        rr = {rid:{r['street_name']:r for r in a if r['facility_type']==facility and r.get('round_id')==rid and r.get('status')=='ok' and r.get('method')!='scale_sufficient_no_build'} for rid in ('R0','R1','R2')}
        for leftid,rightid in [('R0','R1'),('R1','R2')]:
            left,right=rr[leftid],rr[rightid]
            for street in sorted(left.keys() & right.keys()):
                x,y=pointset(left[street]),pointset(right[street])
                changes.append([facility,rightid+'-'+leftid,street,len(x),len(y),len(x&y),len(y-x),len(x-y),len(y)-len(x),int(x==y)])
    OUT.mkdir(parents=True, exist_ok=True)
    for name,header,data in [('paired_recheck.csv',['设施','比较','指标','有效对数','非零差数','中位差','双侧Wilcoxon p'],pairs),('point_transitions.csv',['设施','比较','街道','前点数','后点数','保留','新纳入','移除','净变化','坐标五位一致'],changes)]:
        with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f);w.writerow(header);w.writerows(data)
    print('paired summaries',len(pairs),'street transitions',len(changes))

if __name__ == '__main__': main()
