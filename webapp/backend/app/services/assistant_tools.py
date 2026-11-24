"""AI 助手工具层：LLM 只做理解与编排，数值与执行全部走确定性代码（对齐 L1 设计哲学）。

查询类工具免登录直接执行（查正式表）；执行类工具需登录（入任务队列）。
街道名/类型经白名单归一校验，非法参数直接拒绝（对齐 LLM 提案校验器思想）。
"""
from __future__ import annotations

import json
import urllib.request
from typing import Any, Callable

from synplan.config import FACILITY_TYPES

from ..db import get_client

# -- 口径归一（LLM 输出的类型名映射到 4 主口径） ---------------------------------

_TYPE_ALIASES: dict[str, str] = {}
for _main in FACILITY_TYPES:
    _TYPE_ALIASES[_main] = _main
for _alias in ("幼", "幼儿园", "kindergarten"):
    _TYPE_ALIASES.setdefault(_alias, "幼儿园")
for _alias in ("初中", "高中", "初高中", "中学", "middle_school"):
    _TYPE_ALIASES.setdefault(_alias, "中学")
for _alias in ("医", "医疗", "基层医疗", "基层医疗卫生机构", "medical"):
    _TYPE_ALIASES.setdefault(_alias, "基层医疗卫生机构")


def normalize_type(t: str | None) -> str | None:
    if not t:
        return None
    t = t.strip()
    if t in _TYPE_ALIASES:
        return _TYPE_ALIASES[t]
    for main in FACILITY_TYPES:
        if main in t or t in main:
            return main
    raise ValueError(f"未知设施类型: {t}（可选: {list(FACILITY_TYPES)}）")


def resolve_street(name: str) -> str:
    """街道名容错解析：精确 → 唯一包含匹配；否则报错（禁止编造街道名）。"""
    name = name.strip()
    client = get_client()
    exact = client.query_one(
        "SELECT district_name FROM data.data_boundaries WHERE district_name = %s", [name]
    )
    if exact:
        return exact["district_name"]
    hits = client.query(
        "SELECT district_name FROM data.data_boundaries WHERE district_name LIKE %s",
        [f"%{name.replace('街道', '')}%"],
    )
    if len(hits) == 1:
        return hits[0]["district_name"]
    if not hits:
        raise ValueError(f"找不到街道「{name}」，请用街道名关键词重试 search_streets")
    raise ValueError(
        f"街道「{name}」匹配到 {len(hits)} 条: "
        f"{[h['district_name'] for h in hits[:5]]}，请给出更精确的名称"
    )


# -- 工具实现（确定性查库） -----------------------------------------------------

def _severity_norm(s: str | None) -> str | None:
    return s.strip() if s in ("critical", "high", "medium", "low") else None


def tool_get_diagnosis(street: str | None = None, type: str | None = None,
                       county: str | None = None, severity: str | None = None,
                       n: int = 10) -> dict:
    ftype = normalize_type(type)
    where: list[str] = []
    params: list = []
    if street:
        where.append("street_name = %s")
        params.append(resolve_street(street))
    if ftype:
        where.append("facility_type = %s")
        params.append(ftype)
    if county:
        where.append("county = %s")
        params.append(county)
    sev = _severity_norm(severity)
    if sev:
        where.append("severity_overall = %s")
        params.append(sev)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    rows = get_client().query(
        "SELECT street_name, county, facility_type, coverage_rate, avg_travel_time_min, "
        "accessibility_gini, vulnerable_coverage, access_gap, quality_gap, scale_gap, "
        "cdi_4d, severity_overall, primary_dimension, facility_count, total_pop "
        f"FROM diagnostic.street_diagnostics_v2{where_sql} "
        "ORDER BY cdi_4d DESC LIMIT %s",
        [*params, max(1, min(int(n), 50))],
    )
    return {"rows": rows, "n": len(rows),
            "note": "覆盖率/覆盖均为小数（0.2263=22.63%）；中学口径含初中/高中"}


def tool_get_optimization(street: str, type: str | None = None) -> dict:
    ftype = normalize_type(type)
    street_name = resolve_street(street)
    where = ["street_name = %s"]
    params: list = [street_name]
    if ftype:
        where.append("facility_type = %s")
        params.append(ftype)
    rows = get_client().query(
        "SELECT street_name, facility_type, method, scenario_type, n_new, "
        "before_coverage, after_coverage, before_gini, after_gini, "
        "before_vulnerable, after_vulnerable, before_travel, after_travel "
        "FROM optimization.street_optimization_v2 "
        f"WHERE {' AND '.join(where)} ORDER BY facility_type, method",
        params,
    )
    return {"rows": rows, "n": len(rows),
            "note": "method: greedy=贪心, nsga2=NSGA-II, rules_nsga2=规则+NSGA-II（推荐口径）"}


def tool_get_top_problems(type: str | None = None, n: int = 10) -> dict:
    ftype = normalize_type(type)
    params: list = []
    where = ""
    if ftype:
        where = " WHERE facility_type = %s"
        params.append(ftype)
    rows = get_client().query(
        "SELECT street_name, county, facility_type, coverage_rate, accessibility_gini, "
        "cdi_4d, severity_overall, primary_dimension "
        f"FROM diagnostic.street_diagnostics_v2{where} "
        "ORDER BY cdi_4d DESC LIMIT %s",
        [*params, max(1, min(int(n), 20))],
    )
    return {"rows": rows, "n": len(rows)}


def tool_search_streets(keyword: str) -> dict:
    rows = get_client().query(
        "SELECT district_name, county_name FROM data.data_boundaries "
        "WHERE district_name LIKE %s ORDER BY district_name LIMIT 20",
        [f"%{keyword.replace('街道', '')}%"],
    )
    return {"streets": [{"street": r["district_name"], "county": r["county_name"]} for r in rows]}


def tool_run_optimization(user: dict | None, ip: str, street: str, type: str,
                          methods: list[str] | None = None) -> dict:
    """访客可试用（每日限次），登录用户额度更高——与在线优化面板共享同一配额池。"""
    from .. import settings

    if settings.DEMO_MODE:
        raise PermissionError("演示模式下在线计算已禁用")
    from ..routers.compute import submit_optimize_job

    street_name = resolve_street(street)
    ftype = normalize_type(type)
    methods = [m for m in (methods or ["greedy", "nsga2", "rules_nsga2"])
               if m in ("greedy", "nsga2", "rules_nsga2")] or ["rules_nsga2"]
    try:
        resp = submit_optimize_job(user, ip, street_name, ftype, methods)
    except PermissionError:
        raise
    job_id = resp["job_id"]
    trial_note = "" if user else "（访客试用额度内提交，注册登录后每日额度更高）"
    return {"job_id": job_id, "street": street_name, "facility_type": ftype,
            "methods": methods, "eta_seconds": 15,
            "note": f"任务已入队，前端任务卡片会自动轮询进度{trial_note}"}


# -- 工具注册表 ----------------------------------------------------------------

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_diagnosis",
            "description": "查询街道四维诊断结果（覆盖率/基尼/脆弱覆盖/旅行时间/四维缺口/CDI/严重度）。可按街道、类型、区县、严重度过滤。",
            "parameters": {
                "type": "object",
                "properties": {
                    "street": {"type": "string", "description": "街道名（可不含'街道'后缀）"},
                    "type": {"type": "string", "description": "设施类型：幼儿园/小学/初中/高中/医疗"},
                    "county": {"type": "string", "description": "区县名，如 蔡甸区"},
                    "severity": {"type": "string", "enum": ["critical", "high", "medium", "low"]},
                    "n": {"type": "integer", "description": "返回条数上限，默认10"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_optimization",
            "description": "查询某街道已落库的优化方案（新增设施数与优化前后指标对比，三种方法）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "street": {"type": "string"},
                    "type": {"type": "string"},
                },
                "required": ["street"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_problems",
            "description": "查询问题最严重的街道排行（按 CDI 四维诊断指数降序）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "n": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_streets",
            "description": "按关键词搜索街道名（返回街道与所属区县）。",
            "parameters": {
                "type": "object",
                "properties": {"keyword": {"type": "string"}},
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_optimization",
            "description": "对指定街道×设施类型实时运行空间优化计算（Greedy/NSGA-II/规则+NSGA-II）。未登录访客也可试用（每日限 3 次），登录用户每日 20 次；返回任务ID，约15秒完成。",
            "parameters": {
                "type": "object",
                "properties": {
                    "street": {"type": "string"},
                    "type": {"type": "string"},
                    "methods": {"type": "array", "items": {"type": "string",
                                "enum": ["greedy", "nsga2", "rules_nsga2"]}},
                },
                "required": ["street", "type"],
            },
        },
    },
]

_EXECUTORS: dict[str, Callable[..., Any]] = {
    "get_diagnosis": lambda user, **kw: tool_get_diagnosis(**kw),
    "get_optimization": lambda user, **kw: tool_get_optimization(**kw),
    "get_top_problems": lambda user, **kw: tool_get_top_problems(**kw),
    "search_streets": lambda user, **kw: tool_search_streets(**kw),
    "run_optimization": lambda user, **kw: tool_run_optimization(user, kw.pop("ip"), **kw),
}

MAX_TOOL_ROUNDS = 4
MAX_WIDGETS = 2  # 每条回答最多附带的图表/表格卡片数


def _round(v, digits: int = 4):
    if isinstance(v, (int, float)):
        return round(float(v), digits)
    try:
        from decimal import Decimal
        if isinstance(v, Decimal):
            return round(float(v), digits)
    except ImportError:
        pass
    return v


def _tbl_row(r: dict) -> dict:
    return {
        "street": r.get("street_name", ""),
        "county": r.get("county", ""),
        "type": r.get("facility_type", ""),
        "coverage": _round(r.get("coverage_rate")),
        "gini": _round(r.get("accessibility_gini")),
        "vulnerable": _round(r.get("vulnerable_coverage")),
        "cdi": _round(r.get("cdi_4d")),
        "severity": r.get("severity_overall", ""),
        "primary": r.get("primary_dimension", ""),
    }


def _build_widget(fn: str, result: dict) -> dict | None:
    """把工具查询结果转成前端可渲染的图表卡片（radar / opt_compare / top_table）。"""
    rows = result.get("rows") or []
    if fn == "get_diagnosis" and rows:
        if len(rows) == 1:
            r = rows[0]
            return {
                "type": "radar",
                "title": f"{r['street_name']} · {r['facility_type']} 四维画像",
                "street": r["street_name"],
                "values": {
                    "access_gap": _round(r.get("access_gap")),
                    "quality_gap": _round(r.get("quality_gap")),
                    "scale_gap": _round(r.get("scale_gap")),
                    "vulnerable_coverage": _round(r.get("vulnerable_coverage")),
                },
                "coverage": _round(r.get("coverage_rate")),
                "gini": _round(r.get("accessibility_gini")),
                "cdi": _round(r.get("cdi_4d")),
                "severity": r.get("severity_overall"),
                "primary": r.get("primary_dimension"),
            }
        return {"type": "top_table", "title": "诊断明细",
                "rows": [_tbl_row(r) for r in rows[:6]]}
    if fn == "get_top_problems" and rows:
        return {"type": "top_table", "title": "问题街道排行",
                "rows": [_tbl_row(r) for r in rows[:6]]}
    if fn == "get_optimization" and rows:
        return {
            "type": "opt_compare",
            "title": "优化方案对比（新增设施数与前后指标）",
            "rows": [
                {"method": r.get("method"), "n_new": r.get("n_new"),
                 "before_coverage": _round(r.get("before_coverage")),
                 "after_coverage": _round(r.get("after_coverage")),
                 "before_gini": _round(r.get("before_gini")),
                 "after_gini": _round(r.get("after_gini"))}
                for r in rows[:6]
            ],
        }
    return None

SYSTEM_PROMPT = """你是"武汉市公共服务设施布局优化平台"的 AI 助手。职责：通过工具查询诊断与优化数据、并可在用户明确要求时发起在线优化计算。

规则：
1. 数值必须全部来自工具返回结果，禁止编造或凭记忆回答；引用时保留足够精度或换算成百分比。
2. 设施类型口径：系统只有 幼儿园/小学/中学/基层医疗卫生机构 四个主口径；用户说初中/高中时按"中学"口径查询，并说明"中学口径含初中/高中"。
3. 覆盖率等指标是小数（0.2263 = 22.63%），回答时建议换算为百分比。
4. 用户要求"跑优化/算一下/试试"等执行类请求时调用 run_optimization。提交额度：未登录访客每日 3 次试用，登录用户每日 20 次；额度耗尽（429）时如实告知并建议登录提升额度。
5. 回答用简体中文，简洁分点；适当时给出下一步建议（如"点击地图定位该街道"、"切换到 XX 指标着色"）。
6. 工具返回的数据会自动渲染成图表/表格卡片附在回答下方：文字回答只给结论与解读，**不要逐条复述数据行或罗列长表格**。"""


# -- LLM 调用（OpenAI 兼容 tools 协议，复用 synplan 的 provider 约定） ------------

def _llm_call(messages: list[dict], tools: list[dict]) -> dict:
    from synplan import config

    provider = (config._get("LLM_PROVIDER") or "").strip().lower()
    api_key = config._get("LLM_API_KEY")
    base = (config._get("LLM_BASE_URL") or "").rstrip("/")
    model = config._get("LLM_MODEL")
    default_base = {"deepseek": "https://api.deepseek.com/v1",
                    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
                    "glm": "https://open.bigmodel.cn/api/paas/v4"}
    base = base or default_base.get(provider, "")
    if not provider or not api_key or not base:
        raise RuntimeError("LLM 未配置完整（LLM_PROVIDER/LLM_API_KEY/LLM_BASE_URL）")
    payload = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]


def run_tool_loop(question: str, user: dict | None, ip: str = "",
                  map_context: dict | None = None) -> tuple[str, list[dict], list[dict]]:
    """执行工具循环，返回 (最终回答, 动作列表)。LLM 任何失败由调用方兜底 qa_router。"""
    context_line = ""
    if map_context and map_context.get("selected_street"):
        context_line = f"\n\n[当前地图上下文] 用户正在查看街道：{map_context['selected_street']}。" \
                       f"用户提问中的'这个街道/当前街道'指它。"
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT + context_line},
        {"role": "user", "content": question},
    ]
    actions: list[dict] = []
    widgets: list[dict] = []

    for _ in range(MAX_TOOL_ROUNDS):
        msg = _llm_call(messages, TOOLS)
        tool_calls = msg.get("tool_calls")
        if not tool_calls:
            return msg.get("content") or "（模型未返回内容）", actions, widgets
        messages.append({"role": "assistant", "content": msg.get("content") or "",
                         "tool_calls": tool_calls})
        for call in tool_calls:
            fn = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except ValueError:
                args = {}
            executor = _EXECUTORS.get(fn)
            if fn == "run_optimization":
                args["ip"] = ip
            if executor is None:
                result = {"error": f"未知工具 {fn}"}
            else:
                try:
                    result = executor(user, **args)
                    if fn == "get_diagnosis" and result.get("rows"):
                        actions.append({"type": "fly", "street": result["rows"][0]["street_name"]})
                    if fn == "get_top_problems" and result.get("rows"):
                        actions.append({"type": "fly", "street": result["rows"][0]["street_name"]})
                    if fn == "get_optimization" and result.get("rows"):
                        actions.append({"type": "fly", "street": result["rows"][0]["street_name"]})
                    if fn == "run_optimization":
                        actions.append({"type": "job", "job_id": result["job_id"],
                                        "street": result.get("street")})
                    if len(widgets) < MAX_WIDGETS:
                        w = _build_widget(fn, result)
                        if w:
                            widgets.append(w)
                except PermissionError as exc:
                    result = {"error": "permission_denied", "message": str(exc)}
                except ValueError as exc:
                    result = {"error": "invalid_input", "message": str(exc)}
                except Exception as exc:  # 工具异常也回填给 LLM 解释
                    result = {"error": f"{type(exc).__name__}", "message": str(exc)}
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id", ""),
                "content": json.dumps(result, ensure_ascii=False, default=str),
            })

    # 轮次耗尽，强制总结
    messages.append({"role": "user", "content": "请基于以上工具结果直接给出最终回答，勿再调用工具。"})
    msg = _llm_call(messages, tools=[])
    return msg.get("content") or "（模型未返回内容）", actions, widgets
