# -*- coding: utf-8 -*-
"""
experiment_audit.py - v5.9-v16 通用实验审计模块
run_5和run_6共享，避免重复实现和循环依赖。
"""
import os
import json
import math
import hashlib
from pathlib import Path

# 项目根目录（trade_off/common/experiment_audit.py → trade_off/ → 项目根）
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_TRADE_OFF_ROOT = Path(__file__).resolve().parent.parent

# 实际数据库表名白名单（不能接收外部字符串）
SNAPSHOT_TABLES = {
    "population": "data_population_raster",
    "population_tiled": "data_pop_raster_tiled",
    "facilities": "data_facilities_health",
    "boundaries": "data_boundaries",
    "landuse_tiled": "data_landuse_raster_tiled",
    "street_diagnostics": "street_diagnostics",
    "benchmark_cases": "benchmark_case_configs",
    "eval_methods": "metric_eval_methods",
}

# 允许的评价方法
ALLOWED_EVAL_METHODS = {"threshold", "ceiling_gap", "rule_weighted", "inverse_scale", "relative_compare"}

# 预期的指标方向（注意：gap类指标是越小越好，即higher_worse）
EXPECTED_DIRECTIONS = {
    "coverage_rate": "higher_better",
    "elderly_coverage_gap": "higher_worse",  # 缺口越小越好
    "accessibility_gini": "higher_worse",
    "avg_travel_time_min": "higher_worse",
}


def env_flag(name, default=False):
    """安全解析布尔环境变量，0/false/no/off为False。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _safe_int(value, default=0):
    """安全整数转换，不抛异常。"""
    try:
        if isinstance(value, bool):
            return int(value)
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default=0.0):
    """安全浮点转换。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def source_fingerprint():
    """关键代码文件的SHA-256指纹，分离execution和reporting。"""
    execution_files = [
        "trade_off/benchmark/runner.py",
        "trade_off/engine/spatial_engine.py",
        "trade_off/engine/spatial_optimizer.py",
        "trade_off/agents/protocol.py",
        "trade_off/agents/core.py",
        "trade_off/agents/prompts.py",
        "trade_off/common/decision.py",
        "trade_off/common/core_types.py",
        "trade_off/common/text_utils.py",
        "trade_off/common/config.py",
        "trade_off/common/experiment_audit.py",
        "trade_off/benchmark/test_cases.py",
    ]
    reporting_files = ["trade_off/benchmark/metrics.py"]
    def _hash_files(file_list):
        fp = {}
        for f in file_list:
            try:
                p = _PROJECT_ROOT / f
                if p.exists():
                    fp[f] = hashlib.sha256(p.read_bytes()).hexdigest()
                else:
                    fp[f] = "MISSING"
            except Exception:
                fp[f] = "error"
        return fp
    return {
        "execution_fingerprint": _hash_files(execution_files),
        "reporting_fingerprint": _hash_files(reporting_files),
    }


def has_missing_sources(fp):
    """检查源码指纹中是否有MISSING或error。"""
    for group in fp.values():
        for v in group.values():
            if v in ("MISSING", "error"):
                return True
    return False


def config_snapshot(**overrides):
    """收集实际生效的配置快照（不包含敏感值）。"""
    try:
        from trade_off.legacy_four_agent.shared.common import config as _cfg
        snap = {
            "nsga2_max_evals": getattr(_cfg, "NSGA2_MAX_EVALS", None),
            "optimization_iterations": getattr(_cfg, "OPTIMIZATION_ITERATIONS", None),
            "min_facility_separation_km": getattr(_cfg, "MIN_FACILITY_SEPARATION_KM", None),
            "default_max_time": getattr(_cfg, "DEFAULT_MAX_TIME", None),
            "accessibility_engine": getattr(_cfg, "ACCESSIBILITY_ENGINE", None),
            "osmnx_network_type": getattr(_cfg, "OSMNX_NETWORK_TYPE", None),
            "max_network_candidate_factor": getattr(_cfg, "MAX_NETWORK_CANDIDATE_FACTOR", None),
            "llm_provider": getattr(_cfg, "LLM_PROVIDER", None),
            "llm_model": getattr(_cfg, "LLM_MODEL", None),
            "llm_temperature": getattr(_cfg, "LLM_TEMPERATURE", None),
            "random_seed": getattr(_cfg, "RANDOM_SEED", None),
            "decay_function": getattr(_cfg, "DECAY_FUNCTION", None),
            "default_mode": getattr(_cfg, "DEFAULT_MODE", None),
            "max_rounds": getattr(_cfg, "MAX_ROUNDS", None),
        }
    except Exception as e:
        snap = {"config_import_error": str(e)}
    snap.update(overrides)
    return snap


def collect_data_snapshot():
    """收集数据库表和文件的数据版本快照。"""
    snap = {}
    # 数据库表快照
    try:
        from trade_off.data.postgis_client import PostGISClient
        _cli = PostGISClient()
        try:
            for _label, _tbl in SNAPSHOT_TABLES.items():
                try:
                    # P1-1: 增加内容摘要，不只是row_count
                    if _label == "population":
                        _rows = _cli.query(
                            f"SELECT count(*) AS row_count, sum(population) AS pop_sum, "
                            f"sum(elderly_pop) AS elderly_sum FROM {_tbl}"
                        )
                    elif _label == "facilities":
                        _rows = _cli.query(
                            f"SELECT count(*) AS row_count, max(last_updated) AS last_updated FROM {_tbl}"
                        )
                    elif _label == "street_diagnostics":
                        _rows = _cli.query(
                            f"SELECT count(*) AS row_count, avg(coverage_rate) AS avg_coverage, "
                            f"avg(avg_travel_time_min) AS avg_travel, "
                            f"avg(elderly_coverage_gap) AS avg_elderly_gap FROM {_tbl}"
                        )
                    elif _label == "benchmark_cases":
                        _rows = _cli.query(
                            f"SELECT count(*) AS row_count, max(updated_at) AS max_updated_at FROM {_tbl}"
                        )
                    else:
                        _rows = _cli.query(f"SELECT count(*) AS row_count FROM {_tbl}")
                    _cnt = int(_rows[0]["row_count"]) if _rows else 0
                    _entry = {"table": _tbl, "row_count": _cnt}
                    # 把Decimal等特殊类型转成float，确保JSON可序列化
                    def _to_json_safe(v):
                        if v is None:
                            return None
                        try:
                            from decimal import Decimal
                            if isinstance(v, Decimal):
                                return float(v)
                        except ImportError:
                            pass
                        return v
                    if _rows and "pop_sum" in _rows[0]:
                        _entry["pop_sum"] = _to_json_safe(_rows[0]["pop_sum"])
                    if _rows and "elderly_sum" in _rows[0]:
                        _entry["elderly_sum"] = _to_json_safe(_rows[0]["elderly_sum"])
                    if _rows and "last_updated" in _rows[0]:
                        _entry["last_updated"] = str(_rows[0]["last_updated"])
                    if _rows and "max_updated_at" in _rows[0]:
                        _entry["max_updated_at"] = str(_rows[0]["max_updated_at"])
                    if _rows and "avg_coverage" in _rows[0]:
                        _entry["avg_coverage"] = _to_json_safe(_rows[0]["avg_coverage"])
                    if _rows and "avg_travel" in _rows[0]:
                        _entry["avg_travel"] = _to_json_safe(_rows[0]["avg_travel"])
                    if _rows and "avg_elderly_gap" in _rows[0]:
                        _entry["avg_elderly_gap"] = _to_json_safe(_rows[0]["avg_elderly_gap"])
                    snap[_label] = _entry
                except Exception as _te:
                    snap[_label] = {"table": _tbl, "row_count": None, "note": f"query_failed: {_te}"}

            # P0：规则绑定状态五分类统计（runtime_bound / knowledge_only /
            # missing_data / missing_operator / conflict_blocked；含旧值
            # binding_required 历史行）——显式化规则执行障碍，不以
            # knowledge_only 笼统降级。
            try:
                from trade_off.legacy_four_agent.shared.common.baseline import rule_binding_state_stats
                snap["rule_binding_states"] = rule_binding_state_stats(_cli)
            except Exception as _re:
                snap["rule_binding_states"] = {"error": str(_re)}
        finally:
            _cli.close()
    except Exception as _e:
        snap["db_error"] = str(_e)

    # PBF文件快照
    try:
        from trade_off.legacy_four_agent.shared.common import config as _cfg
        _pbf = getattr(_cfg, "OSM_PBF_PATH", None)
        if _pbf and os.path.exists(_pbf):
            _st = os.stat(_pbf)
            snap["osm_pbf"] = {"path": _pbf, "size": _st.st_size, "mtime_ns": _st.st_mtime_ns, "exists": True}
        else:
            snap["osm_pbf"] = {"path": _pbf, "exists": False}
    except Exception as _e:
        snap["osm_pbf"] = {"error": str(_e)}

    # GraphML缓存目录快照
    try:
        from trade_off.legacy_four_agent.shared.common import config as _cfg
        _gdir = getattr(_cfg, "OSMNX_GRAPH_CACHE_DIR", None)
        if _gdir and os.path.isdir(_gdir):
            _files = []
            for _fn in sorted(os.listdir(_gdir)):
                _fp = os.path.join(_gdir, _fn)
                if os.path.isfile(_fp):
                    _st = os.stat(_fp)
                    _files.append({"name": _fn, "size": _st.st_size, "mtime_ns": _st.st_mtime_ns})
            # P1-3: 不截断文件清单，计算目录hash
            _dir_hash = hashlib.sha256(
                json.dumps(_files, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
            ).hexdigest()
            snap["graphml_cache"] = {
                "dir": _gdir, "file_count": len(_files),
                "directory_hash": _dir_hash,
                "files": _files,  # 完整清单参与fingerprint
            }
        else:
            snap["graphml_cache"] = {"dir": _gdir, "exists": False}
    except Exception as _e:
        snap["graphml_cache"] = {"error": str(_e)}

    return snap


def compute_plan_fingerprint(manifest):
    """从manifest内容重新计算plan_fingerprint，用于验证真伪。"""
    payload = {
        "layer": manifest.get("layer"),
        "deep_scope": manifest.get("deep_scope"),
        "repeats": manifest.get("repeats"),
        "base_seed": manifest.get("base_seed"),
        "n_new_mode": manifest.get("n_new_mode"),
        "fixed_n_new": manifest.get("fixed_n_new"),
        "experiment_id": manifest.get("experiment_id"),
        "semantics_version": manifest.get("semantics_version"),
        "expected_records": manifest.get("expected_records", []),
        "expected_result_keys": manifest.get("expected_result_keys", []),
        "expected_paired_keys": manifest.get("expected_paired_keys", []),
        "source_fingerprint": manifest.get("source_fingerprint", {}),
        "config_snapshot": manifest.get("config_snapshot", {}),
        "data_snapshot": manifest.get("data_snapshot", {}),
        "evaluation_method_snapshot": manifest.get("evaluation_method_snapshot", {}),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def atomic_write_json(path, payload):
    """原子写入JSON文件，allow_nan=False。"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
    os.replace(tmp, path)


def validate_eval_methods(methods):
    """严格验证评价规则的合法性。返回(is_valid, errors)。"""
    errors = []
    if not isinstance(methods, dict):
        return False, ["eval_methods is not a dict"]
    required = set(EXPECTED_DIRECTIONS.keys())
    present = set(methods.keys())
    missing = required - present
    if missing:
        errors.append(f"missing metrics: {sorted(missing)}")
    for metric, dec in methods.items():
        if metric not in EXPECTED_DIRECTIONS:
            continue
        if not isinstance(dec, dict):
            errors.append(f"{metric}: entry is not a dict")
            continue
        em = dec.get("eval_method")
        if em not in ALLOWED_EVAL_METHODS:
            errors.append(f"{metric}: invalid eval_method '{em}'")
        direction = dec.get("direction")
        if direction != EXPECTED_DIRECTIONS[metric]:
            errors.append(f"{metric}: direction '{direction}' != expected '{EXPECTED_DIRECTIONS[metric]}'")
        ideal = dec.get("ideal_value")
        if ideal is not None:
            try:
                fv = float(ideal)
                if not math.isfinite(fv):
                    errors.append(f"{metric}: ideal_value not finite")
                if metric == "avg_travel_time_min" and fv <= 0:
                    errors.append(f"{metric}: ideal_value must be > 0")
            except (TypeError, ValueError):
                errors.append(f"{metric}: ideal_value not numeric")
    return len(errors) == 0, errors


def compare_paired_audits(crit_audit, nocrit_audit):
    """v5.9-v16: P2-4 统一配对审计比较函数，run_5/run_6共用。
    动态验证Critique与NoCritique是否真正配对，不相信保存的布尔值。"""
    crit_audit = crit_audit or {}
    nocrit_audit = nocrit_audit or {}
    ph_match = (nocrit_audit.get("proposal_bundle_hash") == crit_audit.get("proposal_bundle_hash")
                and crit_audit.get("proposal_bundle_hash") is not None)
    cp_match = (nocrit_audit.get("candidate_pool_hash") == crit_audit.get("candidate_pool_hash")
                and crit_audit.get("candidate_pool_hash") is not None)
    seed_match = (nocrit_audit.get("random_seed") == crit_audit.get("random_seed"))
    pc_match = (nocrit_audit.get("proposal_count") == crit_audit.get("proposal_count")
                and crit_audit.get("proposal_count", 0) > 0)
    crit_enable = bool(crit_audit.get("enable_critiques"))
    try:
        crit_count = int(crit_audit.get("critique_count") or 0)
    except (TypeError, ValueError):
        crit_count = 0
    nocrit_enable = bool(nocrit_audit.get("enable_critiques"))
    try:
        nocrit_count = int(nocrit_audit.get("critique_count") or 0)
    except (TypeError, ValueError):
        nocrit_count = 0
    critique_switch_valid = (crit_enable and crit_count > 0
                             and not nocrit_enable and nocrit_count == 0)
    paired_valid = bool(ph_match and cp_match and seed_match and pc_match and critique_switch_valid)
    return {
        "paired_ablation_valid": paired_valid,
        "proposal_hash_match": ph_match,
        "candidate_pool_hash_match": cp_match,
        "random_seed_match": seed_match,
        "proposal_count_match": pc_match,
        "critique_switch_valid": critique_switch_valid,
        "crit_version_critique_count": crit_count,
        "nocrit_version_critique_count": nocrit_count,
    }


def safe_result_key(record):
    """v5.9-v16: P2-1 安全提取结果键(case_id, method, repeat_index)，不抛异常。
    返回None表示记录损坏。"""
    try:
        case_id = record.get("case_id")
        method = record.get("method")
        repeat_index = int(record.get("repeat_index", 0))
    except (TypeError, ValueError):
        return None
    if not isinstance(case_id, str) or not case_id:
        return None
    if not isinstance(method, str) or not method:
        return None
    if repeat_index < 0:
        return None
    return case_id, method, repeat_index


# ============================================================
# v5.9-v17: 综合得分计算（run_5和run_6共享，保证完全一致）
# ============================================================

# 固定权重综合得分（政策导向，替代熵值法——方法差异极小时熵值法对噪声敏感）
# 覆盖 0.40 / 老年覆盖 0.25 / 公平 0.25 / 可达 0.10
FIXED_WEIGHTS = {"coverage": 0.40, "elderly_coverage": 0.25, "gini_inv": 0.25, "travel_inv": 0.10}
METRIC_KEYS = ["coverage", "elderly_coverage", "gini_inv", "travel_inv"]

# run_6指标名 → 数据库规则表中的指标名和方向
RUN6_METRIC_METHODS = {
    "coverage": ("coverage_rate", "higher_better"),
    "elderly_coverage": ("elderly_coverage_gap", "higher_better"),  # 内部转gap后用数据库direction
    "gini": ("accessibility_gini", "higher_worse"),
    "avg_travel_time": ("avg_travel_time_min", "higher_worse"),
}


def _clamp(x, lo=0.0, hi=1.0):
    return min(max(float(x), lo), hi)


def method_score(method, direction, ideal, value, metric_name=None):
    """按评价方法服务的决策把原始指标值映射到 [0,1] 正向得分。"""
    method = method or "inverse_scale"
    if method == "threshold":
        if ideal and ideal > 0:
            return _clamp(value / ideal) if direction == "higher_better" else _clamp(1.0 - value / ideal)
        return _clamp(value)
    if method in ("ceiling_gap", "rule_weighted", "inverse_scale", "relative_compare"):
        if direction == "higher_better":
            return _clamp(value)
        else:
            # v5.9-v16: P0-4 按指标名设置尺度，Gini固定1.0不用ideal
            if metric_name and "travel" in metric_name:
                scale = ideal if (ideal and ideal > 0) else 15.0
            elif metric_name and ("gini" in metric_name or "equity" in metric_name):
                scale = 1.0  # Gini本身0-1，不用ideal做除数
            else:
                scale = ideal if (ideal and ideal > 0) else 1.0
            return _clamp(1.0 - value / scale)
    return _clamp(value)


def gap_normalize(metrics: dict, eval_methods: dict) -> dict:
    """把 4 指标映射到 [0,1] 正向得分；评价方法类型由规则库决策表驱动。
    v5.9-v16: P0-3 elderly_coverage转换为gap值，使用数据库direction，不再覆盖方向。"""
    out = {}
    for out_key, (diag_metric, run6_dir) in RUN6_METRIC_METHODS.items():
        dec = eval_methods.get(diag_metric, {})
        method = dec.get("eval_method", "inverse_scale")
        ideal = float(dec.get("ideal_value") or 0)
        # P0-3: elderly_coverage是覆盖率，数据库规则是elderly_coverage_gap（缺口，higher_worse）
        # 必须转换成缺口值并使用数据库方向，不能用覆盖率+higher_better的混合方式
        if out_key == "elderly_coverage":
            value = 1.0 - float(metrics.get(out_key, 0))  # 覆盖率→缺口
            direction = dec.get("direction", "higher_worse")  # 使用数据库方向（缺口越小越好）
        else:
            value = metrics.get(out_key, 0)
            direction = run6_dir
        out[out_key] = method_score(method, direction, ideal, value, metric_name=out_key)
    # 保持键名（gini_inv/travel_inv）与 METRIC_KEYS 一致
    return {
        "coverage": out["coverage"],
        "elderly_coverage": out["elderly_coverage"],
        "gini_inv": out["gini"],
        "travel_inv": out["avg_travel_time"],
    }


def compute_composite(records, eval_methods: dict):
    """对所有记录计算综合得分（固定政策权重）。

    综合得分 = Σ w_k·gap_k（FIXED_WEIGHTS）。不使用熵值法（方法差异极小时熵值法
    会被跨案例变异大的指标主导，且 min-max 归一化放大噪声）。

    返回: (weights_dict, rows_list)
    rows中每个元素: {"record": r, "gap": gap_dict, "composite": float}
    """
    valid = [r for r in records if r.get("ok") and r.get("metrics")]
    rows = []
    for r in valid:
        g = gap_normalize(r["metrics"], eval_methods)
        composite = float(sum(FIXED_WEIGHTS[k] * g[k] for k in METRIC_KEYS))
        rows.append({"record": r, "gap": g, "composite": composite})
    return dict(FIXED_WEIGHTS), rows


def load_eval_methods(*, strict=True) -> dict:
    """v5.9-v17: 从 metric_eval_methods 读取评价方法。strict模式下缺失必需指标直接报错。
    run_5和run_6共享，保证评价口径完全一致。"""
    from trade_off.data.postgis_client import PostGISClient
    try:
        rows = PostGISClient().query(
            "SELECT metric_name, eval_method, direction, ideal_value FROM metric_eval_methods "
            "WHERE type_level2 = '基层医疗卫生机构'", [])
        out = {}
        for r in rows:
            if r["metric_name"] in {v[0] for v in RUN6_METRIC_METHODS.values()}:
                out[r["metric_name"]] = {
                    "eval_method": r["eval_method"],
                    "direction": r["direction"],
                    "ideal_value": float(r["ideal_value"] or 0),
                }
        if strict:
            required = {"coverage_rate", "elderly_coverage_gap", "accessibility_gini", "avg_travel_time_min"}
            missing = required - set(out)
            if missing:
                raise RuntimeError(
                    f"metric_eval_methods incomplete: {sorted(missing)}. "
                    f"正式benchmark要求四项评价规则齐全。"
                )
            _valid, _errors = validate_eval_methods(out)
            if not _valid:
                raise RuntimeError(f"metric_eval_methods invalid: {_errors}")
        return out
    except Exception:
        if strict:
            raise
        return {}
