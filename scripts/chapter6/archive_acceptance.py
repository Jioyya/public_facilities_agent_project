"""Non-destructive acceptance archive. Run from project root; does not rerun experiments."""
from pathlib import Path
from datetime import datetime
from collections import Counter
import ast
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / 'final_outputs'
STAMP = datetime.now().strftime('%Y%m%d_%H%M%S')
OLD = ROOT / ('final_outputs_历史快照_' + STAMP)
REPORT = ROOT.parent / '261206-验收最终版-研究报告-附两份技术方案.docx'
records = []
issues = []

def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def csvout(p, rows, fields=None):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields or list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def save(rel, content):
    p = DEST / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding='utf-8')

def copy(src, rel):
    src = Path(src)
    if not src.exists():
        issues.append(f'来源缺失：{src}')
        return
    if src.is_dir():
        for p in sorted(src.rglob('*')):
            if p.is_file() and not any(x in p.parts for x in ['__pycache__', '.pytest_cache', 'node_modules', '.git']):
                copy(p, Path(rel) / p.relative_to(src))
        return
    dst = DEST / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    a, b = digest(src), digest(dst)
    if a != b:
        raise RuntimeError(f'复制校验失败：{src}')
    records.append({'归档相对路径': dst.relative_to(DEST).as_posix(), '来源': str(src),
                    '大小字节': dst.stat().st_size, 'SHA256': b, '校验': '来源与副本一致'})

def main():
    if not REPORT.is_file():
        raise FileNotFoundError(REPORT)
    # Verify both absolute paths remain immediately below the explicitly named project root.
    assert DEST.resolve().parent == ROOT and OLD.resolve().parent == ROOT
    if OLD.exists():
        raise FileExistsError(OLD)
    if DEST.exists():
        DEST.rename(OLD)
    DEST.mkdir()
    copy(REPORT, '07_验收报告/' + REPORT.name)
    batch = ROOT / 'outputs/experiments/quota-citywide-20261126'
    for p in sorted(batch.iterdir()):
        target = '99_历史参考_非最终口径/PassA_v1_superseded' if p.name == 'PassA_v1_superseded' else '01_正式批次/quota-citywide-20261126/' + p.name
        copy(p, target)
    for src, rel in [
        ('outputs/diagnosis', '02_输入与数据库/diagnosis'),
        ('outputs/chapter6_freeze', '03_统计与核验/chapter6_freeze'),
        ('outputs/chapter6_quota', '03_统计与核验/chapter6_quota'),
        ('scripts', '06_代码快照/project/scripts'),
        ('synplan', '06_代码快照/project/synplan'),
        ('README.md', '06_代码快照/project/README.md'),
        ('webapp/backend/requirements.txt', '06_代码快照/project/webapp/backend/requirements.txt'),
    ]:
        copy(ROOT / src, rel)

    # Raw GIS data stay in place; record exact current paths and sizes instead of duplicating 20 GB.
    datafiles = [{'源文件': str(p), '大小字节': p.stat().st_size,
                  '修改时间': datetime.fromtimestamp(p.stat().st_mtime).isoformat(),
                  '备份状态': '仅登记，未复制；使用原项目data目录'}
                 for p in sorted((ROOT / 'data').rglob('*')) if p.is_file()]
    csvout(DEST / '02_输入与数据库/外部空间数据清单.csv', datafiles)
    dump = ROOT / '交付包_20261105/数据库复原'
    for name in ['hx_full_clean.sql', 'hx_data_schema.sql']:
        copy(dump / name, '02_输入与数据库/历史数据库备份_20261105/' + name)
    issues.append('数据库SQL为2026-11-05历史交付备份，不是11月26日实验时点的已验证数据库快照；本次未连接数据库或重新导出。')
    issues.append('空间原始数据约20GB仅登记清单，未重复复制；本归档不能脱离原项目data目录直接视为完整运行环境。')

    # Use the report's actual embedded image bytes and table contents, not an outdated builder.
    doc = Document(REPORT)
    figrows, tabrows, textrows = [], [], []
    pending_images = []
    in_ch6 = False
    table_pending = None
    for idx, el in enumerate(doc.element.body):
        if el.tag.endswith('}p'):
            p = Paragraph(el, doc)
            t = p.text.strip()
            if p.style.name == 'Heading 1':
                in_ch6 = t == '武汉市公共服务设施应用验证'
                pending_images = []
            if not in_ch6:
                continue
            textrows.append({'body_index': idx, 'style': p.style.name, 'text': t})
            for blip in el.xpath('.//a:blip'):
                rid = blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                if rid:
                    pending_images.append((idx, rid))
            fm = re.match(r'^图\s*6\s*[-－—]\s*(\d+)', t) if p.style.name == 'Caption' else None
            tm = re.match(r'^表\s*6\s*[-－—]\s*(\d+)', t) if p.style.name == 'Caption' else None
            if fm:
                number = int(fm.group(1))
                for n, (image_idx, rid) in enumerate(pending_images, 1):
                    part = doc.part.related_parts[rid]
                    ext = Path(str(part.partname)).suffix
                    rel = f'04_报告原图/图6-{number:02d}_{n}{ext}'
                    dst = DEST / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(part.blob)
                    records.append({'归档相对路径': rel, '来源': f'{REPORT}::word/document.xml body[{image_idx}]::{part.partname}',
                                    '大小字节': len(part.blob), 'SHA256': digest(dst), '校验': '报告内嵌原图直接提取'})
                    figrows.append({'图号': f'图6-{number}', '图题': t, '归档图片': rel,
                                    '原始媒体': str(part.partname), '报告位置': idx,
                                    '备注': '保留报告实际图片；不代表具有原始制图数据或可编辑地图'})
                if not pending_images:
                    issues.append(f'未定位内嵌图片：{t}')
                pending_images = []
            if tm:
                table_pending = (int(tm.group(1)), t, idx)
        elif el.tag.endswith('}tbl') and in_ch6 and table_pending:
            num, title, pos = table_pending
            tb = Table(el, doc)
            rel = f'05_报告表格/表6-{num:02d}.csv'
            dst = DEST / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open('w', encoding='utf-8-sig', newline='') as f:
                csv.writer(f).writerows([[c.text for c in row.cells] for row in tb.rows])
            tabrows.append({'表号': f'表6-{num}', '表题': title, '归档表格': rel, '报告位置': pos,
                            '备注': '报告原表文本导出；合并单元格按网格展开'})
            table_pending = None
    csvout(DEST / '00_来源与版本/第六章图件对应清单.csv', figrows)
    csvout(DEST / '00_来源与版本/第六章表格对应清单.csv', tabrows)
    save('00_来源与版本/第六章正文定位.json', json.dumps(textrows, ensure_ascii=False, indent=2))
    if len(set(r['图号'] for r in figrows)) != 22 or len(tabrows) != 19:
        issues.append(f'图表数量需复核：提取图号{len(set(r["图号"] for r in figrows))}，表格{len(tabrows)}；预期22图、19表。')
    issues.append('典型案例四联图外部源目录已不在当前project中；图6-17至图6-22已从最终报告提取保全，地图工程、逐点CSV及底图配置尚待找回。')

    # Independent, read-only checks of saved results; do not invoke experiment scripts.
    checks = []
    rows = [json.loads(s) for s in (batch / 'PassB/results.jsonl').read_text(encoding='utf-8').splitlines() if s.strip()]
    for fac, expected in [('小学', (32, 13, 127)), ('基层医疗卫生机构', (138, 23, 11))]:
        for arm in ['A0', 'A1', 'A2']:
            counts = Counter(r['status'] for r in rows if r['facility_type'] == fac and r['arm'] == arm)
            actual = tuple(counts[k] for k in ['ok', 'empty', 'pool_out_no_new'])
            checks.append({'核验项': f'{fac}/{arm} 有效、空方案、本期不建', '预期': str(expected), '实际': str(actual), '通过': actual == expected})
    for phase in ['PassA', 'PassB']:
        rows2 = [json.loads(s) for s in (batch / phase / 'status.jsonl').read_text(encoding='utf-8').splitlines() if s.strip()]
        keys = {(r['street_name'], r['facility_type']) for r in rows2}
        checks.append({'核验项': phase + '状态唯一任务数/完成数', '预期': '344/344',
                       '实际': f'{len(keys)}/{sum(r.get("completed") is True for r in rows2)}',
                       '通过': len(keys) == len(rows2) == 344 and all(r.get('completed') is True for r in rows2)})
    for arm in ['A0', 'A1', 'A2', 'A3']:
        results = json.loads((batch / f'merged-review-{arm}.json').read_text(encoding='utf-8'))['results']
        for r in results:
            expected = 65 if r['facility_type'] == '小学' else dict(A0=355, A1=347, A2=355, A3=357)[arm]
            checks.append({'核验项': f'{arm}/{r["facility_type"]}市级复评点数', '预期': str(expected),
                           '实际': str(r['new_facilities']), '通过': r['new_facilities'] == expected})
    compile_checks = []
    for p in sorted((ROOT / 'scripts').rglob('*.py')):
        try:
            ast.parse(p.read_text(encoding='utf-8-sig'), filename=str(p))
            result = '通过'
        except SyntaxError as e:
            result = f'未通过：{e}'
        compile_checks.append({'脚本': str(p.relative_to(ROOT)), '语法检查': result})
    csvout(DEST / '00_来源与版本/实验关键数量核验.csv', checks)
    csvout(DEST / '00_来源与版本/脚本语法检查.csv', compile_checks)
    for c in checks:
        if not c['通过']:
            issues.append('关键数量核验未通过：' + c['核验项'])
    for c in compile_checks:
        if c['语法检查'] != '通过':
            issues.append(c['脚本'] + c['语法检查'])
    issues.append('scripts/README.md的目录表尚未同步当前runners名称，且列出的report_builders和ppt_briefing目前不存在；runners/build_final_ablation_design.py仍引用ppt_briefing脚本。已按现状归档，不承诺这些入口可直接运行。')
    issues.append('当前代码为2026-12-14整理后快照，并非已证实的2026-11-26运行时版本；语法检查通过不等于环境、数据库与完整实验可复现。')
    issues.append('旧backup_chapter6_final_outputs.ps1仍使用重组前scripts平铺路径，不应作为本次归档入口；请使用scripts/chapter6/archive_acceptance.py。')
    issues.append('小学品质展示与原批诊断口径不同：最终报告图6-8展示均衡缺口，原批品质严重记录保留；本次仅归档，没有修改诊断或重跑求解。')
    try:
        cmd = ['git', '-c', f'safe.directory={ROOT.as_posix()}', '-C', str(ROOT)]
        for args, name in [(['rev-parse', 'HEAD'], 'Git_HEAD.txt'), (['status', '--short', '--untracked-files=normal'], 'Git_工作区状态.txt')]:
            run = subprocess.run(cmd + args, capture_output=True, encoding='utf-8', errors='replace')
            save('00_来源与版本/' + name, run.stdout + run.stderr)
    except OSError as e:
        issues.append(f'Git信息未采集：{e}')
    csvout(DEST / '00_来源与版本/来源与副本逐项校验.csv', records)
    save('00_来源与版本/待核实事项.txt', '\n'.join(f'{i}. {s}' for i, s in enumerate(issues, 1)) + '\n')
    save('06_代码快照/恢复与使用说明.txt', '''代码目录保持project/scripts与project/synplan相对层级，chapter6内部import未拆分。
当前快照用于保全，不要直接在归档副本内启动写库或跑批。
复现前复制到独立工作目录，按原项目补齐data、outputs、缓存、运行依赖及数据库；配置通过本机环境单独提供。
本归档不复制.env、密钥或连接信息文件。历史SQL仅代表2026-11-05交付版本，必须核对后才能作为恢复来源。
原始结果位于01_正式批次，统计底表位于03_统计与核验；恢复时放回原outputs相对路径。
requirements.txt来自webapp/backend，不能视为全部科研计算依赖清单。本次没有安装依赖或运行实验。
''')
    save('README_目录说明.md', f'''# 验收实验与代码归档（2026-12-14）

以《{REPORT.name}》第六章及附件为验收依据。原报告、outputs、data、synplan及既有脚本未改写；本次新增归档工具。原final_outputs完整保存在同级`{OLD.name}`，旧核验工作稿及历史批次留在该快照，不作为最终稿。

| 目录 | 内容与使用口径 |
| --- | --- |
| 00_来源与版本 | 图表对应、来源校验、关键数量核验、脚本检查、Git状态和待核实事项 |
| 01_正式批次 | quota-citywide-20261126，PassB为A0—A2，PassA为A3及R0—R2；含市级整理与复评 |
| 02_输入与数据库 | 诊断输入、外部空间数据清单、11月5日历史SQL备份 |
| 03_统计与核验 | chapter6_freeze与chapter6_quota，保留当前源目录层级 |
| 04_报告原图 | 从验收报告直接提取的第六章22幅图，避免旧制图版本覆盖终稿 |
| 05_报告表格 | 从验收报告导出的第六章19张表，合并单元格按网格展开 |
| 06_代码快照 | 整理后的scripts及synplan整体快照，保持导入和项目根定位关系 |
| 07_验收报告 | 包含两份技术方案的完整验收最终版，不使用旧章节工作稿替代 |
| 99_历史参考_非最终口径 | 作废PassA版本，仅追溯，禁止混入正式统计 |

## 关键边界

本次只进行归档、报告原图原表提取、保存结果数量复核与脚本语法检查，没有重跑实验或修改规则、算法、诊断、点位和指标。代码是当前整理后的版本，不冒充实验运行时的历史代码。外部空间数据未重复复制，数据库仅有历史SQL；尚不构成可脱离原项目独立复现的完整环境。典型案例外部地图源文件缺失，已保全报告中的最终图片。

## 清单与检查

`00_来源与版本/来源与副本逐项校验.csv`记录实际复制来源与SHA256；`SHA256校验清单.csv`覆盖归档所有文件（清单本身除外）。实验核验仅检验清单列出的任务数与市级点数，不等于重新计算全部报告统计。

重新归档入口为`project/scripts/chapter6/archive_acceptance.py`，从project运行；每次均先保留原归档的独立历史快照。旧PowerShell归档脚本沿用旧路径，不应再直接使用。
''')
    allrows = [{'归档相对路径': p.relative_to(DEST).as_posix(), '大小字节': p.stat().st_size, 'SHA256': digest(p)}
               for p in sorted(DEST.rglob('*')) if p.is_file()]
    csvout(DEST / '00_来源与版本/SHA256校验清单.csv', allrows)
    print(json.dumps({'archive': str(DEST), 'old_snapshot': str(OLD), 'copied_checked': len(records),
                      'files_in_manifest': len(allrows), 'report_figures': len(set(r['图号'] for r in figrows)),
                      'report_tables': len(tabrows), 'numeric_checks_pass': sum(c['通过'] for c in checks),
                      'numeric_checks_total': len(checks), 'python_scripts': len(compile_checks),
                      'issues': len(issues)}, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
