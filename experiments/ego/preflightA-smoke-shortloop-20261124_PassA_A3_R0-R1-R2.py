"""preflightA-smoke-shortloop-20261124 / PassA / A3_R0-R1-R2。直接运行执行，--dry-run仅预览。"""
from pathlib import Path
import sys,json
BASE=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(BASE))
from _batch_runner import launch
BATCH=json.loads('{"batch": "preflightA-smoke-shortloop-20261124", "phase": "A", "historical": true, "manifest": {"run_id": "preflightA-smoke-shortloop-20261124", "phase": "A", "types": ["幼儿园"], "streets": 1, "planned_combos": 1, "seed": 42, "accessibility_mode": "network", "negotiation_rounds": 3, "llm_required": true, "llm_provider": "GLM", "llm_model": "glm-5.3-flash", "agent_max_turns": 8, "agent_max_tool_calls": 12, "smoke_parameters": true, "nsga2_population": 8, "nsga2_generations": 2, "network_pbf_exists": true, "started_at": "2026-11-24T16:24:50+0800", "finished_at": "2026-11-24T16:28:45+0800"}, "source_manifest": "outputs\\\\experiments\\\\archive_20261124\\\\preflightA-smoke-shortloop-20261124\\\\PassA\\\\manifest.json"}')
if __name__=='__main__':launch(BATCH)
