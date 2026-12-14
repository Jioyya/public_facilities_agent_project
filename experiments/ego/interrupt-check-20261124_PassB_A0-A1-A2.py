"""interrupt-check-20261124 / PassB / A0-A1-A2。直接运行执行，--dry-run仅预览。"""
from pathlib import Path
import sys,json
BASE=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(BASE))
from _batch_runner import launch
BATCH=json.loads('{"batch": "interrupt-check-20261124", "phase": "B", "historical": true, "manifest": {"run_id": "interrupt-check-20261124", "phase": "B", "types": ["幼儿园", "小学", "初中", "高中", "基层医疗卫生机构"], "streets": 1, "planned_combos": 5, "seed": 42, "accessibility_mode": "network", "negotiation_rounds": 0, "llm_required": false, "llm_provider": null, "llm_model": null, "agent_max_turns": null, "agent_max_tool_calls": null, "smoke_parameters": true, "nsga2_population": 8, "nsga2_generations": 2, "network_pbf_exists": true, "started_at": "2026-11-24T17:42:58+0800", "finished_at": "2026-11-24T17:43:41+0800"}, "source_manifest": "outputs\\\\experiments\\\\archive_20261124\\\\interrupt-check-20261124\\\\PassB\\\\manifest.json"}')
if __name__=='__main__':launch(BATCH)
