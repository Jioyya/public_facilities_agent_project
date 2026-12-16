"""Run copied analysis sources in a results-only staging workspace."""
from pathlib import Path
import argparse
import ast
import json
import os
import re
import shutil
import sys
import time

BASE=Path(__file__).resolve().parents[1]
PROJECT=BASE.parent
REFERENCE='quota-citywide-20261126'

class Relocate(ast.NodeTransformer):
    def __init__(self, workspace, run_id):
        self.workspace=workspace
        self.run_id=run_id
    def visit_Constant(self,node):
        if isinstance(node.value,str):
            value=node.value
            # Absolute legacy paths, and fixed formal-batch relative paths.
            for root in [str(PROJECT),str(PROJECT).replace('\\','/')]:
                if value.startswith(root):value=str(self.workspace)+value[len(root):]
            value=value.replace('outputs/experiments/'+REFERENCE,'outputs/experiments/'+self.run_id)
            if value!=node.value:return ast.copy_location(ast.Constant(value=value),node)
        return node
    def visit_Assign(self,node):
        node=self.generic_visit(node)
        if any(isinstance(t,ast.Name) and t.id=='ROOT' for t in node.targets):
            node.value=ast.Call(func=ast.Name(id='Path',ctx=ast.Load()),args=[ast.Constant(str(self.workspace))],keywords=[])
        return node

def copy_tree(src,dst):
    for p in src.rglob('*'):
        if p.is_file():
            q=dst/p.relative_to(src);q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)

def prepare(workspace,run_id):
    # Source snapshots remain immutable; raw records always originate in experiments/outputs.
    source=PROJECT/'experiments/outputs'/run_id
    for phase in ['PassA','PassB']:
        if not (source/phase/'manifest.json').is_file():raise FileNotFoundError(source/phase/'manifest.json')
    for phase in ['PassA','PassB']:copy_tree(source/phase,workspace/'outputs/experiments'/run_id/phase)
    if run_id==REFERENCE:
        for item in json.loads((BASE/'data/图表来源清单.json').read_text(encoding='utf8')):
            old=item['source']
            if not old.startswith('outputs/'):continue
            # These are explicitly archived, report-era ancillary data, not re-estimated inputs.
            q=workspace/old;q.parent.mkdir(parents=True,exist_ok=True)
            if not q.exists():shutil.copy2(BASE/item['file'],q)
    for path in ['outputs/chapter6_freeze','outputs/chapter6_quota/primary','outputs/chapter6_quota/medical']:
        (workspace/path).mkdir(parents=True,exist_ok=True)

def publication_relative_path(rel,run_id):
    """Publish into existing content categories, independently of task names."""
    parts=rel.parts
    if parts[:2]==('experiments',run_id):
        parts=parts[2:]
        if parts and parts[0]=='figures':parts=parts[1:]
        return Path('batch_figures',*parts)
    return Path(*parts)


def content_publication_path(group,run_id,rel):
    """Apply the live content naming/merge map without changing staging names."""
    import csv
    routed=publication_relative_path(rel,run_id)
    mapping=BASE/'data/图表内容命名与合并清单.csv'
    if mapping.is_file():
        key=(Path(group)/REFERENCE/routed).as_posix()
        with mapping.open(encoding='utf-8-sig',newline='') as stream:
            for row in csv.DictReader(stream):
                if row['原发布路径']==key:
                    parts=Path(row['规范发布路径']).parts
                    return Path(group)/run_id/Path(*parts[2:])
    if routed.parts[:2]==('chapter6_freeze','figures'):
        routed=Path('chapter6_freeze',*routed.parts[2:])
    # Newly exported case/diagnosis files must not regress to numbered names.
    names={'fig_6-1':'map_city_supply_and_demand','fig_6-2':'map_city_task_status',
           'fig_6-3':'map_city_four_dimension_diagnosis_process',
           'fig_6-4':'map_city_A3_layout_and_coverage_change',
           'fig_6-4b':'map_city_layout_A0_A3_comparison',
           'fig_6-5':'chart_street_paired_metric_changes',
           'fig_6-6':'chart_feedback_round_changes','fig_6-7':'map_case_layout_comparison',
           'fig_6-8':'diagram_rule_execution','fig_6-9':'diagram_agent_feedback',
           'table_6-1':'table_batch_design','table_6-2a':'table_experiment_groups',
           'table_6-2b':'table_terminal_round_counts','table_6-3':'table_metric_definitions',
           'table_6-4':'table_rule_bindings','table_6-5':'table_dimension_diagnosis_evidence',
           'table_6-6':'table_street_task_status','table_6-7':'table_district_diagnosis_summary',
           'table_6-8':'table_citywide_review','table_6-9':'table_paired_metric_summary',
           'table_6-10':'table_round_point_transitions','table_6-11':'table_case_round_metrics',
           'table_6-12':'table_case_new_point_evidence','table_6-13':'table_planning_actions',
           'table_6-14':'table_rule_execution','table_6-15':'table_agent_roles',
           'table_6-16':'table_case_negotiation_trace'}
    if routed.stem in names:routed=routed.with_name(names[routed.stem]+routed.suffix)
    if routed.name.startswith('map_city_') and routed.parent.name in ['medical','primary']:
        routed=routed.parent/'子图'/routed.name
    return Path(group)/run_id/routed


def publication_destination(path,source):
    """Reuse identical files and preserve differing archived versions."""
    import hashlib
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()==digest:return path
    alternate=path.with_name(path.stem+'_重新生成'+path.suffix)
    if not alternate.exists() or hashlib.sha256(alternate.read_bytes()).hexdigest()==digest:return alternate
    return path.with_name(path.stem+'_重新生成_'+digest+path.suffix)


def publish(workspace,run_id,task,before):
    output=[]
    for p in sorted((workspace/'outputs').rglob('*')):
        if not p.is_file() or before.get(str(p))==(p.stat().st_size,p.stat().st_mtime_ns):continue
        rel=p.relative_to(workspace/'outputs')
        if p.name in ['results.jsonl','status.jsonl','manifest.json','audit.jsonl','results.csv']:continue
        group='fig' if p.suffix.lower() in ['.png','.svg','.tif','.tiff','.jpg'] else 'tab' if p.suffix.lower() in ['.csv','.tsv','.xlsx'] else None
        if group:
            q=publication_destination(BASE/content_publication_path(group,run_id,rel),p)
            q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
            output.append(str(q.relative_to(BASE)))
    return output

def main(task_name=None):
    tasks=json.loads((BASE/'data/脚本任务说明.json').read_text(encoding='utf8'))
    parser=argparse.ArgumentParser(description=__doc__)
    if task_name is None:parser.add_argument('--task',choices=sorted(tasks),required=True)
    parser.add_argument('--run-id',default=REFERENCE)
    parser.add_argument('--case',default=None)
    parser.add_argument('--facility',choices=['小学','基层医疗卫生机构'],default='小学')
    parser.add_argument('--basemap',choices=['none','tianditu'],default='none')
    parser.add_argument('--refresh-diagnosis',action='store_true')
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args();task_name=task_name or args.task;task=tasks[task_name]
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',args.run_id):parser.error('run-id格式不合法')
    if task.get('reference_only') and args.run_id!=REFERENCE:parser.error('该旧脚本含固定正式批次数值，仅能用于原正式批次；详见README。')
    workspace=BASE/'data/_work'/args.run_id
    workspace.resolve().relative_to(BASE.resolve())
    plan={'任务':task_name,'源脚本':task['source'],'原始批次来源':task['batch_inputs'],
          '原始记录目录':str(PROJECT/'experiments/outputs'/args.run_id),
          '附加输入':task['inputs'],'输出内容':task['outputs'],'数据库要求':task.get('database',False),
          '工作区':str(workspace),'发布位置':f'fig或tab/{args.run_id}/按内容归入batch_figures、chapter6_freeze、chapter6_quota等目录',
          '说明':'原正式批次可使用已归档配套数据；新编号不复用旧诊断、旧复评或旧统计。'}
    print(json.dumps(plan,ensure_ascii=False,indent=2))
    if args.dry_run:return
    prepare(workspace,args.run_id)
    before={str(p):(p.stat().st_size,p.stat().st_mtime_ns) for p in (workspace/'outputs').rglob('*') if p.is_file()}
    raw=workspace/'outputs/experiments'/args.run_id
    case=args.case or ('关东街道' if args.facility=='小学' else '粮道街街道')
    commands=[]
    if task['kind']=='select':
        ph=task['phase'];commands=[['select_citywide.py',str(raw),'--phase-dir','Pass'+ph,'--arms','A3' if ph=='A' else 'A0,A1,A2']]
    elif task['kind']=='review':
        commands=[['review_merged_panel.py',str(raw),'--arm',a,'--selection-mode'] for a in ['A0','A1','A2','A3']]
    elif task['kind']=='export':
        facility=task['facility'];folder='primary' if facility=='小学' else 'medical'
        # Exporter reads review_A*.json from its output folder.
        out=workspace/'outputs/chapter6_quota'/folder
        for arm in ['A0','A1','A2','A3']:
            src=raw/f'merged-review-{arm}.json'
            if not src.is_file():raise FileNotFoundError(f'需先执行市级筛选和统一复评：{src}')
            shutil.copy2(src,out/f'review_{arm}.json')
        export_case=args.case or ('关东街道' if folder=='primary' else '粮道街街道')
        commands=[['export_chapter6.py','--pass-a',str(raw/'PassA'),'--pass-b',str(raw/'PassB'),'--facility-type',facility,'--output',str(out),'--case',export_case]]
        if args.refresh_diagnosis:commands[0].append('--refresh-diagnosis')
    elif task['kind']=='runid':commands=[[task['source'],'--run-id',args.run_id]]
    elif task['kind']=='trajectory':commands=[[task['source'],'--run-id',args.run_id,'--street',case,'--facility_type',args.facility,'--basemap',args.basemap]]
    else:commands=[[task['source']]]
    sys.dont_write_bytecode=True
    os.environ['SYNPLAN_OUTPUT_DIR']=str(workspace/'outputs')
    sys.path.insert(0,str(PROJECT));sys.path.insert(0,str(BASE/'draw/_source'))
    oldcwd=Path.cwd();os.chdir(workspace)
    try:
        for command in commands:
            source=BASE/'draw/_source'/command[0]
            code=source.read_text(encoding='utf-8-sig')
            tree=Relocate(workspace,args.run_id).visit(ast.parse(code,filename=str(source)));ast.fix_missing_locations(tree)
            sys.argv=[str(source),*command[1:]]
            try:exec(compile(tree,str(source),'exec'),{'__name__':'__main__','__file__':str(source)})
            except SystemExit as exc:
                if exc.code not in (None,0):raise
    finally:
        os.chdir(oldcwd)
        # Keep source snapshots unchanged, but do not retain their generated PDF copies.
        for pdf in workspace.rglob('*'):
            if pdf.is_file() and pdf.suffix.lower()=='.pdf':
                pdf.resolve().relative_to(workspace.resolve())
                pdf.unlink()
    files=publish(workspace,args.run_id,task_name,before)
    log={'task':task_name,'run_id':args.run_id,'source':task['source'],'published':files,'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'workspace':str(workspace)}
    (workspace/f'执行记录_{task_name}.json').write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding='utf8')
    print('完成，发布图表文件数：',len(files))

if __name__=='__main__':main()
