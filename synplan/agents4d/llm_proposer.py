"""LLM 约束提案 + 规则校验器（hybrid 思考层，可复现性由校验器兜底）。

职责切分：
- LLM（可选，off 默认）：**只允许**基于规则摘要提出约束组合与理由，输出强制 JSON；
  LLM_PROPOSER=deepseek | zhipu | openai_compat 均可（OpenAI 兼容接口）；
- validate_proposals：确定性校验器——metric 白名单、rule_id 必须真实存在、
  值必须落在该维 [floor, ideal] 可谈区间内、底线维（access_time）禁碰。
  校验通过的提案才可作为初始界进入 run_negotiation。

可复现性契约：LLM 换模型/换提示词，只要校验器不变，通过校验的约束空间不变；
LLM 失败/关闭时 propose_constraints 返回空列表，协商退化为纯确定性路径。
"""
from __future__ import annotations

import json
import re

from .. import config
from ..nl.llm_client import COMPAT_PROVIDERS, chat_completion
from ..optimization.rule_constraints import RuleConstraints

# 可谈指标白名单（底线 access_time / 容量类一律禁碰）
_ALLOWED_METRICS = {"coverage", "accessibility_gini", "elderly_coverage", "child_coverage"}

SYSTEM_PROMPT = (
    "你是四维价值智能体的约束提案人。基于给定的规则约束摘要、诊断、可达性探针与条款依据包，"
    "提出对软约束界（coverage/accessibility_gini/vulnerable）的调整建议。"
    '只输出 JSON：{"proposals":[{"metric":"...","value":0.0,'
    '"rule_id":"规则编号","rationale":"一句话理由"}]}，'
    "其中 rule_id 必须从上下文 clause_pack[].rule_id 或 available_rule_ids 的值中"
    "【逐字复制】真实规则编号（形如 NRM-XXX-XXXXXXXX），"
    "绝不允许填指标名（min_coverage/max_gini 等不是规则编号）；"
    "若上下文提供了 related_clauses，可在 rationale 中概述所引条款的政策语义。"
    "当诊断显示缺口显著（gap>0 或 severity 为 high/critical）时应提出 1—3 条建议，"
    "不要返回空列表；缺口轻微或无依据时可返回空列表。"
    "不得提出白名单之外的指标，不得引用不存在的规则编号，值必须落在给定可谈区间内。"
)


def propose_constraints(context: dict, instruction: str = "",
                        required: bool = False) -> list[dict]:
    """LLM 提案入口。

    - required=False（默认）：off/mock/任何失败 → []（确定性保底，历史语义）；
    - required=True（LLM 必需模式，SYNPLAN_LLM_REQUIRED=1，主实验用）：
      调用失败（额度耗尽/断网/超时/响应非法）→ 抛 RuntimeError，
      由跑批脚本中止运行（检查点已保存，修复后 --resume 续跑）——
      保证每一行结果都是"完整主栈"产物而非静默降级。
    """
    provider = str(getattr(config, "LLM_PROPOSER", "off")).strip().lower()
    if provider not in COMPAT_PROVIDERS:
        if required:
            raise RuntimeError(
                f"LLM 必需模式要求有效 provider，当前 LLM_PROPOSER={provider!r}")
        return []
    try:
        raw = strip_json_fence(chat_completion(
            # default=str：DB 行含 Decimal/日期等非 JSON 原生类型时降级为字符串，
            # 避免静默 TypeError 回退空提案
            f"{instruction}\n\n{json.dumps(context, ensure_ascii=False, default=str)}",
            SYSTEM_PROMPT, provider,
            base_url=getattr(config, "LLM_BASE_URL", ""),
            model=getattr(config, "LLM_MODEL", ""),
            api_key=getattr(config, "LLM_API_KEY", ""),
            json_mode=True,
        ))
        data = json.loads(raw)
        props = data.get("proposals", [])
        return props if isinstance(props, list) else []
    except Exception as exc:  # noqa: BLE001
        import os
        import sys

        if os.environ.get("SYNPLAN_LLM_DEBUG"):
            print(f"[LLM_PROPOSER_DEBUG] {type(exc).__name__}: {exc}", file=sys.stderr)
        if required:
            raise RuntimeError(
                f"LLM 提案调用失败（必需模式，中止跑批，修复后 --resume 续跑）: "
                f"{type(exc).__name__}: {exc}") from exc
        return []


def validate_proposals(
    proposals: list[dict],
    base: RuleConstraints,
    vulnerable_metric: str = "elderly_coverage",
    known_rule_ids: set[str] | None = None,
    probe_vals: dict[str, float] | None = None,
) -> tuple[list[dict], list[dict]]:
    """确定性校验。返回 (accepted, rejected=[{...,reason}])。

    规则：
    R1 metric 白名单；R2 rule_id 必须在 known_rule_ids（来自库内审计）；
    R3 值必须在该维可谈区间 [floor, ideal]（lower 型）或 [ideal, floor]（upper 型）；
    R4 值不得使约束比"探针可达值"更紧（避免提案不可行解）——由协商层再 clamp 一次，
       此处仅做静态区间检查。
    """
    floors = _floors(base, vulnerable_metric)
    ideals = {"coverage": float(base.rule_soft_constraints.get("min_coverage", 0.0) or 0.0),
              "accessibility_gini": float(base.rule_soft_constraints.get("max_gini", 1.0) or 1.0),
              "vulnerable": float(base.rule_soft_constraints.get("min_vulnerable", 0.0) or 0.0)}
    accepted: list[dict] = []
    rejected: list[dict] = []
    # 别名归一（确定性，与协商层 metric 映射同口径）：vulnerable → 当前类型脆弱指标名
    _alias = {"vulnerable": vulnerable_metric}
    for p in proposals:
        metric = _alias.get(str(p.get("metric", "")), str(p.get("metric", "")))
        reason = None
        if metric not in _ALLOWED_METRICS:
            reason = f"metric `{metric}` 不在白名单"
        elif known_rule_ids is not None and p.get("rule_id") not in known_rule_ids:
            reason = f"rule_id `{p.get('rule_id')}` 不存在于规则库审计集"
        else:
            try:
                v = float(p.get("value"))
            except (TypeError, ValueError):
                v = None
            if v is None:
                reason = "value 非数值"
            else:
                key = "vulnerable" if metric in ("elderly_coverage", "child_coverage") else metric
                lo, hi = sorted((floors[key], ideals[key]))
                if not (lo - 1e-9 <= v <= hi + 1e-9):
                    reason = f"value {v} 超出可谈区间 [{lo:.4f}, {hi:.4f}]"
        if reason:
            rejected.append({**p, "reason": reason})
        else:
            # 出站带规范化指标名（如 vulnerable→elderly_coverage），协商层直接可查
            accepted.append({**p, "metric": metric})
    return accepted, rejected


def _floors(base: RuleConstraints, vulnerable_metric: str) -> dict[str, float]:
    """与 negotiation._floors 同口径的可谈下限（校验与协商必须一致）。"""
    cov0 = float(base.min_coverage) or 0.0
    gini0 = float(base.max_gini) if base.max_gini < 1.0 else 1.0
    vul0 = float(base.min_vulnerable) or 0.0
    return {"coverage": cov0 * 0.85, "accessibility_gini": gini0 * 1.10,
            "vulnerable": vul0 * 0.85}


# 正则兜底：LLM 输出夹带 markdown 代码围栏时剥离（validate 之前的健壮性处理）
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)


def strip_json_fence(text: str) -> str:
    m = _FENCE_RE.search(text)
    return m.group(1) if m else text
