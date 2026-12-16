"""Shared launch support for the explicitly named batch scripts."""
from pathlib import Path
from datetime import datetime
import argparse
import json
import os
import re
import runpy
import sys

BASE=Path(__file__).resolve().parent
ROOT=BASE.parent

def launch(batch):
    m=batch['manifest'];phase=batch['phase']
    parser=argparse.ArgumentParser(description=f"{batch['batch']} / Pass{phase} / "+('A3，R0—R2' if phase=='A' else 'A0、A1、A2'))
    parser.add_argument('--run-id',default=batch['batch']+'-replay-'+datetime.now().strftime('%Y%m%d'))
    parser.add_argument('--dry-run',action='store_true',help='仅预览参数和输出路径，不连接数据库或执行实验')
    parser.add_argument('--cap-mode',choices=['fixed8','policy'],help='仅旧manifest缺少数量模式时需要提供')
    parser.add_argument('--streets',help='仅旧manifest缺少街道名单时补充，逗号分隔，数量须一致')
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',args.run_id):
        parser.error('run-id格式错误，最长80个字母、数字、点、短横线或下划线。')
    cap=m.get('n_new_cap_mode') or args.cap_mode
    streets=m.get('street_names') or ([x.strip() for x in args.streets.split(',') if x.strip()] if args.streets else None)
    missing=[]
    if cap is None:missing.append('旧配置未记录数量约束模式，请提供--cap-mode fixed8或policy')
    if not streets:missing.append('旧配置未记录街道名单，请提供--streets准确名单')
    elif len(streets)!=m['streets'] or len(set(streets))!=len(streets):parser.error('街道名单数量与原配置不一致，或存在重复。')
    outbase=BASE/'outputs'/('ego' if batch['historical'] else '')
    target=outbase/args.run_id/('Pass'+phase)
    target.resolve().relative_to((BASE/'outputs').resolve())
    settings={'RANDOM_SEED':m['seed'],'ACCESSIBILITY_MODE':m['accessibility_mode'],
              'NSGA2_POP_SIZE':m['nsga2_population'],'NSGA2_GENERATIONS':m['nsga2_generations'],
              'NEGOTIATION_ROUNDS':m['negotiation_rounds'],'N_NEW_CAP_MODE':cap}
    for a,b in [('llm_provider','LLM_PROVIDER'),('llm_model','LLM_MODEL'),('agent_max_turns','AGENT_MAX_TURNS'),
                ('agent_max_tool_calls','AGENT_MAX_TOOL_CALLS'),('citywide_quota','CITYWIDE_QUOTA')]:
        if m.get(a) is not None:settings[b]=m[a]
    argv=['--phase',phase,'--run-id',args.run_id,'--types',','.join(m['types'])]
    if streets:argv+=['--streets',','.join(streets)]
    if m.get('smoke_parameters'):argv.append('--smoke')
    if phase=='A':
        if m.get('llm_mode')=='llm_streets':argv+=['--llm-streets',','.join(m['llm_streets'])]
        elif m.get('llm_mode')=='deterministic' or (not m.get('llm_mode') and not m.get('llm_required')):argv.append('--llm-off')
    llm_pairs=m.get('llm_streets') or []
    llm_design={'模式':m.get('llm_mode') or ('旧配置要求LLM' if m.get('llm_required') else '关闭'),
                '白名单任务数':len(llm_pairs),'白名单街道数':len({s.split('|',1)[0] for s in llm_pairs}),
                '白名单':llm_pairs,'说明':'任务数按街道×设施计；配置不代表成功请求次数'}
    plan={'原批次':batch['batch'],'新输出编号':args.run_id,'阶段':'Pass'+phase,'输出目录':str(target),
          'LLM实验设计':llm_design,
          '参数':settings,'runner参数':argv,'待补信息':missing,'原始配置来源':batch['source_manifest']}
    print(json.dumps(plan,ensure_ascii=False,indent=2))
    if args.dry_run:return
    if missing:parser.error('；'.join(missing))
    if target.exists():parser.error('该阶段输出已存在，请使用新的--run-id；不会覆盖既有结果。')
    sys.path.insert(0,str(ROOT))
    os.environ['SYNPLAN_OUTPUT_DIR']=str(outbase)
    from synplan import config
    config.OUTPUT_DIR=outbase
    for key,value in settings.items():setattr(config,key,value)
    engine=BASE/'_batch_engine.py'
    sys.argv=[str(engine),*argv]
    # The engine owns its output files. Do not write launch tables, report figures or derived statistics here.
    runpy.run_path(str(engine),run_name='__main__')
