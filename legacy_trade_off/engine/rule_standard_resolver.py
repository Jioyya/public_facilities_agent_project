"""
rule_standard_resolver.py — 规则标准解析器

功能：
1. 对给定的 type_level2，从 rules_norm / rules_constraints 检索指标标准
2. 无规则时调用 LLM 根据常识生成标准
3. 将结果缓存到 diagnostic_standards 表（供后续复用、审计）

用法：
    resolver = RuleStandardResolver(postgis_client)
    standard = resolver.resolve_standard("社区卫生服务中心")
    # -> {"coverage_standard": 0.80, "max_pop_per_facility": 10000,
    #     "gini_threshold": 0.30, "max_travel_time_min": 15,
    #     "source": "rule", "rule_ids": [...], "confidence": 0.92}
"""

import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from trade_off.data.postgis_client import DataValidationError, PostGISClient
from trade_off.legacy_four_agent.agents.core import LLMCaller
from trade_off.knowledge.runtime.compiler import DIAGNOSTIC_STAGE
from trade_off.knowledge.runtime.provider import RuntimeRuleProvider


@dataclass
class DiagnosticStandard:
    """诊断标准数据类。"""

    type_level2: str = ""
    district_name: str = ""
    coverage_standard: float = 0.80
    elderly_coverage_standard: float = 0.70
    max_pop_per_facility: int = 10000
    gini_threshold: float = 0.30
    max_travel_time_min: int = 15
    facility_density_per_1k: Optional[float] = None
    source: str = "llm"  # 'rule', 'llm', 'manual'
    rule_ids: List[str] = field(default_factory=list)
    llm_prompt: str = ""
    llm_response: str = ""
    llm_model: str = ""
    confidence: float = 0.70
    notes: str = ""

    def to_dict(self) -> Dict:
        return {
            "coverage_standard": self.coverage_standard,
            "elderly_coverage_standard": self.elderly_coverage_standard,
            "max_pop_per_facility": self.max_pop_per_facility,
            "gini_threshold": self.gini_threshold,
            "max_travel_time_min": self.max_travel_time_min,
            "facility_density_per_1k": self.facility_density_per_1k,
            "source": self.source,
            "rule_ids": self.rule_ids,
            "confidence": self.confidence,
            "notes": self.notes,
        }


class RuleStandardResolver:
    """
    规则标准解析器：从规则库检索标准，无规则时调用 LLM 补全。

    职责边界：
    - 对给定的 type_level2（如"社区卫生服务中心"），返回一套完整的诊断标准
    - 优先从 rules_norm / rules_constraints 表检索（可审计、可复现）
    - 无规则时调用 LLM 生成标准（带 prompt/response 缓存，确保可审计）
    - LLM 失败时回退到内置常识标准（COMMON_SENSE_STANDARDS）
    - 所有结果缓存到 diagnostic_standards 表，避免重复调用 LLM

    标准包含的指标：
    - coverage_standard: 覆盖率目标（0-1）
    - max_pop_per_facility: 单个设施服务人口上限
    - gini_threshold: Gini 公平性阈值
    - max_travel_time_min: 最大可接受出行时间
    - facility_density_per_1k: 每千人设施数目标（可选）
    """

    # 已知类型_level2 的常识标准（作为 LLM 生成前的最后 fallback）
    # 数值来源：《城市居住区规划设计标准》GB50180-2018、《社区卫生服务中心基本标准》等
    COMMON_SENSE_STANDARDS = {
        "社区卫生服务中心": {
            "coverage_standard": 0.80,
            "max_pop_per_facility": 10000,
            "gini_threshold": 0.30,
            "max_travel_time_min": 15,
            "facility_density_per_1k": 0.10,
        },
        "综合医院": {
            "coverage_standard": 0.60,
            "max_pop_per_facility": 50000,
            "gini_threshold": 0.35,
            "max_travel_time_min": 30,
            "facility_density_per_1k": 0.02,
        },
        "诊所": {
            "coverage_standard": 0.90,
            "max_pop_per_facility": 3000,
            "gini_threshold": 0.25,
            "max_travel_time_min": 10,
            "facility_density_per_1k": 0.33,
        },
        "专科医院": {
            "coverage_standard": 0.50,
            "max_pop_per_facility": 30000,
            "gini_threshold": 0.35,
            "max_travel_time_min": 30,
            "facility_density_per_1k": 0.033,
        },
        "急救中心": {
            "coverage_standard": 0.95,
            "max_pop_per_facility": 500000,
            "gini_threshold": 0.20,
            "max_travel_time_min": 10,
            "facility_density_per_1k": 0.002,
        },
        "老年护理机构": {
            "coverage_standard": 0.70,
            "max_pop_per_facility": 15000,
            "gini_threshold": 0.30,
            "max_travel_time_min": 15,
            "facility_density_per_1k": 0.067,
        },
    }

    def __init__(self, client: PostGISClient):
        self.client = client

    # -----------------------------------------------------------------------
    # 公共接口
    # -----------------------------------------------------------------------

    def resolve_standard(self, type_level2: str, district: Optional[str] = None) -> DiagnosticStandard:
        """
        解析指定 type_level2 的诊断标准。

        解析流程（四级降级策略）：
        1. 查缓存表 diagnostic_standards（如有且未过期则直接返回，避免重复计算）
        2. 查 rules_norm + rules_constraints，提取 coverage、gini、capacity 相关阈值
           - 支持按 district 过滤空间范围
           - 支持 type_level2 / type_level3 匹配
           - 仅选取 review_status='approved' 且 active=TRUE 的规则
        3. 无规则命中 -> 调用 LLM 生成标准（带完整 prompt/response 缓存）
        4. LLM 调用失败 -> 回退到 COMMON_SENSE_STANDARDS（内置常识标准）
           - 标记 source='llm'（因为规则确实未命中），但 confidence 降低至 0.50

        参数：
            type_level2: 设施二级分类（如"社区卫生服务中心"）
            district: 行政区名称（可选，用于空间范围过滤）

        返回：
            DiagnosticStandard 对象，包含标准值、来源、置信度、审计信息
        """
        # 1. 查缓存
        cached = self._get_cached_standard(type_level2, district or "")
        if cached:
            return cached

        # Runtime never asks an LLM to invent a policy threshold.  Compose an
        # auditable bundle from consumer-bound rules, then fill only missing
        # fields with explicitly labelled model defaults.
        standard = self._resolve_from_runtime_bindings(type_level2, district or "")
        self._cache_standard(standard)
        return standard

    def _resolve_from_runtime_bindings(self, type_level2: str, district: str) -> DiagnosticStandard:
        defaults = dict(self.COMMON_SENSE_STANDARDS.get(type_level2, {}))
        standard = DiagnosticStandard(type_level2=type_level2, district_name=district)
        for field_name, value in defaults.items():
            setattr(standard, field_name, value)
        standard.source = "model_default"
        standard.confidence = 0.50
        standard.notes = "未命中政策绑定的字段使用显式模型默认值"

        provider = RuntimeRuleProvider(self.client)
        mapping = {
            "coverage": "coverage_standard",
            "elderly_coverage": "elderly_coverage_standard",
            "gini": "gini_threshold",
            "avg_travel_time": "max_travel_time_min",
            "facility_density_per_1k": "facility_density_per_1k",
        }
        matched = []
        confidences = []
        for metric, field_name in mapping.items():
            resolved = provider.resolve_metric(type_level2, district, metric, DIAGNOSTIC_STAGE)
            if resolved.standard_value is None:
                continue
            value = resolved.standard_value
            if field_name == "max_travel_time_min":
                value = int(value)
            setattr(standard, field_name, value)
            matched.extend(resolved.source_rule_ids)
            confidences.append(resolved.confidence)
        if matched:
            standard.source = "rule_binding"
            standard.rule_ids = sorted(set(matched))
            standard.confidence = sum(confidences) / len(confidences)
            standard.notes = f"命中 {len(standard.rule_ids)} 条运行时绑定政策规则；其余字段为模型默认值"
        return standard

    # -----------------------------------------------------------------------
    # 规则检索
    # -----------------------------------------------------------------------

    def _resolve_from_rules(self, type_level2: str, district: Optional[str] = None) -> DiagnosticStandard:
        """从 rules_norm 和 rules_constraints 解析标准。"""
        standard = DiagnosticStandard(type_level2=type_level2, district_name=district or "")
        rule_ids = []
        confidences = []

        # 查 rules_norm：coverage、gini、capacity 相关
        norm_rows = self._query_rules_norm(type_level2, district)
        for row in norm_rows:
            metric = row.get("metric_name", "").lower()
            expr = row.get("requirement_expr", "")
            kind = row.get("requirement_kind", "")
            val = self._extract_numeric(expr)

            if val is None:
                continue

            if metric == "elderly_coverage":
                standard.elderly_coverage_standard = val
            elif metric == "coverage":
                standard.coverage_standard = val
            elif metric == "gini":
                standard.gini_threshold = val
            elif any(k in metric for k in ("capacity", "人口", "服务", "千人")):
                if kind == "interval" and val > 100:
                    standard.max_pop_per_facility = int(val)
                elif val < 1 and val > 0:
                    standard.facility_density_per_1k = val
            elif any(k in metric for k in ("travel_time", "出行时间", "时间", "分钟")):
                standard.max_travel_time_min = int(val)

            rule_ids.append(str(row["rule_id"]))
            confidences.append(float(row.get("confidence") or 0.7))

        # 查 rules_constraints：硬约束补充
        constraint_rows = self._query_rules_constraints(type_level2, district)
        for row in constraint_rows:
            expr = row.get("constraint_expr", "")
            val = self._extract_numeric(expr)
            if val is None:
                continue
            # 约束表达式中常见关键词推断
            lower_expr = expr.lower()
            if any(k in lower_expr for k in ("coverage", "覆盖")) and val <= 1.0:
                standard.coverage_standard = max(standard.coverage_standard, val)
            elif any(k in lower_expr for k in ("gini", "公平")) and val <= 1.0:
                standard.gini_threshold = min(standard.gini_threshold, val)
            elif any(k in lower_expr for k in ("人口", "服务")) and val > 100:
                standard.max_pop_per_facility = int(val)

            rule_ids.append(str(row["rule_id"]))
            confidences.append(float(row.get("confidence") or 0.7))

        if rule_ids:
            standard.source = "rule"
            standard.rule_ids = rule_ids
            standard.confidence = round(sum(confidences) / len(confidences), 3)
            standard.notes = f"命中 {len(rule_ids)} 条规则"
        return standard

    def _query_rules_norm(self, type_level2: str, district: Optional[str]) -> List[Dict]:
        """查询 rules_norm 表。

        注意：type_level2 / type_level3 为 TEXT[] 数组，使用 ANY 匹配；
        district 过滤使用 spatial_scope_ids 数组而非已废弃的 applicable_scope。
        """
        try:
            return [
                {
                    "rule_id": rule.rule_id,
                    "metric_name": rule.metric_name,
                    "requirement_expr": rule.requirement_expr,
                    "requirement_kind": rule.requirement_kind,
                    "confidence": rule.confidence,
                }
                for rule in self.client.get_norm_rules(
                    type_level2, district, approved_only=True
                )
            ]
        except Exception:
            return []

    def _query_rules_constraints(self, type_level2: str, district: Optional[str]) -> List[Dict]:
        """查询 rules_constraints 表。

        注意：type_level2 / type_level3 为 TEXT[] 数组，使用 ANY 匹配；
        district 过滤使用 spatial_scope_ids 数组而非已废弃的 applicable_scope。
        """
        try:
            return [
                {
                    "rule_id": rule.rule_id,
                    "constraint_expr": rule.constraint_expr,
                    "confidence": rule.confidence,
                }
                for rule in self.client.get_planning_constraints(
                    district or "", type_level2, approved_only=True
                )
            ]
        except Exception:
            return []

    @staticmethod
    def _extract_numeric(expr: str):
        """从表达式字符串中提取代表性数值，支持区间与比较运算符。"""
        if not expr:
            return None
        expr = expr.strip()
        # 区间形式 [a,b]、[a,)、(,b]
        interval_match = re.match(
            r"^[\[(]\s*(-?\d+\.?\d*)?\s*,\s*(-?\d+\.?\d*)?\s*[\])]$", expr
        )
        if interval_match:
            lower, upper = interval_match.groups()
            if lower and upper:
                return (float(lower) + float(upper)) / 2.0
            if lower:
                return float(lower)
            if upper:
                return float(upper)
            return None
        # 比较运算符 >=a、<=a、>a、<a
        comp_match = re.match(r"^(>=|<=|>|<)\s*(-?\d+\.?\d*)$", expr)
        if comp_match:
            return float(comp_match.group(2))
        # 默认提取第一个数字（保留原有行为）
        m = re.search(r"(\d+\.?\d*)", expr.replace("%", ""))
        if not m:
            return None
        val = float(m.group(1))
        if "%" in expr:
            val = val / 100.0
        return val

    # -----------------------------------------------------------------------
    # LLM Fallback
    # -----------------------------------------------------------------------

    def _fallback_to_llm(self, type_level2: str, district: str = "") -> DiagnosticStandard:
        """调用 LLM 生成标准，失败时回退到常识标准。"""
        prompt = self._build_llm_prompt(type_level2)
        standard = DiagnosticStandard(type_level2=type_level2, district_name=district)
        standard.llm_prompt = prompt
        standard.llm_model = getattr(LLMCaller, "model", "unknown")

        try:
            llm = LLMCaller()
            response = llm.chat(prompt)
            standard.llm_response = response
            parsed = self._parse_llm_response(response)
            if parsed:
                standard.coverage_standard = parsed.get("coverage_standard", standard.coverage_standard)
                standard.elderly_coverage_standard = parsed.get(
                    "elderly_coverage_standard", standard.elderly_coverage_standard
                )
                standard.max_pop_per_facility = parsed.get("max_pop_per_facility", standard.max_pop_per_facility)
                standard.gini_threshold = parsed.get("gini_threshold", standard.gini_threshold)
                standard.max_travel_time_min = parsed.get("max_travel_time_min", standard.max_travel_time_min)
                standard.facility_density_per_1k = parsed.get("facility_density_per_1k")
                standard.source = "llm"
                standard.confidence = 0.70
                standard.notes = "由 LLM 根据常识生成"
                return standard
        except Exception as exc:
            standard.notes = f"LLM 调用失败: {exc}，回退到常识标准"

        # 回退到内置常识标准
        cs = self.COMMON_SENSE_STANDARDS.get(type_level2, {})
        standard.coverage_standard = cs.get("coverage_standard", 0.70)
        standard.elderly_coverage_standard = cs.get(
            "elderly_coverage_standard", standard.coverage_standard
        )
        standard.max_pop_per_facility = cs.get("max_pop_per_facility", 10000)
        standard.gini_threshold = cs.get("gini_threshold", 0.35)
        standard.max_travel_time_min = cs.get("max_travel_time_min", 15)
        standard.facility_density_per_1k = cs.get("facility_density_per_1k")
        standard.source = "llm"  # 标记为 llm 因为规则确实未命中
        standard.confidence = 0.50
        if not standard.notes:
            standard.notes = "规则未命中，回退到内置常识标准"
        return standard

    @staticmethod
    def _build_llm_prompt(type_level2: str) -> str:
        return (
            f"你是城乡规划与公共卫生专家。请为'{type_level2}'生成一套设施规划诊断标准。\n"
            "请以 JSON 格式返回以下字段：\n"
            "- coverage_standard: 覆盖率目标（0-1之间）\n"
            "- elderly_coverage_standard: 老年人口覆盖率目标（0-1之间）\n"
            "- max_pop_per_facility: 单个设施服务人口上限\n"
            "- gini_threshold: Gini 公平性阈值（0-1之间）\n"
            "- max_travel_time_min: 最大可接受出行时间（分钟）\n"
            "- facility_density_per_1k: 每千人设施数目标（可选）\n"
            "只返回 JSON，不要额外解释。"
        )

    @staticmethod
    def _parse_llm_response(response: str) -> Optional[Dict]:
        """尝试从 LLM 响应中解析 JSON。"""
        try:
            # 尝试提取 ```json ... ``` 块
            m = re.search(r"```json\s*(.*?)\s*```", response, re.DOTALL)
            if m:
                return json.loads(m.group(1))
            # 尝试直接解析
            return json.loads(response)
        except Exception:
            return None

    # -----------------------------------------------------------------------
    # 缓存读写
    # -----------------------------------------------------------------------

    def _get_cached_standard(self, type_level2: str, district: str = "") -> Optional[DiagnosticStandard]:
        """从 diagnostic_standards 表读取缓存。"""
        try:
            rows = self.client.query(
                """
                SELECT * FROM diagnostic_standards
                WHERE type_level2 = %s AND district_name = %s
                ORDER BY updated_at DESC LIMIT 1
                """,
                [type_level2, district],
            )
            if rows:
                row = rows[0]
                return DiagnosticStandard(
                    type_level2=row.get("type_level2", type_level2),
                    district_name=row.get("district_name", district),
                    coverage_standard=float(row.get("coverage_standard", 0.80)),
                    elderly_coverage_standard=float(
                        row.get("elderly_coverage_standard")
                        or row.get("coverage_standard", 0.70)
                    ),
                    max_pop_per_facility=int(row.get("max_pop_per_facility", 10000)),
                    gini_threshold=float(row.get("gini_threshold", 0.30)),
                    max_travel_time_min=int(row.get("max_travel_time_min", 15)),
                    facility_density_per_1k=row.get("facility_density_per_1k"),
                    source=row.get("source", "llm"),
                    rule_ids=row.get("rule_ids") or [],
                    confidence=float(row.get("confidence", 0.70)),
                    notes=row.get("notes", ""),
                )
        except Exception:
            pass
        return None

    def _cache_standard(self, standard: DiagnosticStandard) -> None:
        """将标准写入 diagnostic_standards 表。

        使用 ON CONFLICT (type_level2, district_name) DO UPDATE 处理重复插入，
        避免 UNIQUE 约束冲突。
        """
        try:
            self.client.execute(
                """
                INSERT INTO diagnostic_standards
                (type_level2, district_name, coverage_standard, elderly_coverage_standard,
                 max_pop_per_facility, gini_threshold,
                 max_travel_time_min, facility_density_per_1k, source, rule_ids,
                 confidence, llm_prompt, llm_response, llm_model, notes, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (type_level2, district_name) DO UPDATE SET
                    coverage_standard = EXCLUDED.coverage_standard,
                    elderly_coverage_standard = EXCLUDED.elderly_coverage_standard,
                    max_pop_per_facility = EXCLUDED.max_pop_per_facility,
                    gini_threshold = EXCLUDED.gini_threshold,
                    max_travel_time_min = EXCLUDED.max_travel_time_min,
                    facility_density_per_1k = EXCLUDED.facility_density_per_1k,
                    source = EXCLUDED.source,
                    rule_ids = EXCLUDED.rule_ids,
                    confidence = EXCLUDED.confidence,
                    llm_prompt = EXCLUDED.llm_prompt,
                    llm_response = EXCLUDED.llm_response,
                    llm_model = EXCLUDED.llm_model,
                    notes = EXCLUDED.notes,
                    updated_at = NOW()
                """,
                [
                    standard.type_level2,
                    standard.district_name,
                    standard.coverage_standard,
                    standard.elderly_coverage_standard,
                    standard.max_pop_per_facility,
                    standard.gini_threshold,
                    standard.max_travel_time_min,
                    standard.facility_density_per_1k,
                    standard.source,
                    standard.rule_ids,
                    standard.confidence,
                    standard.llm_prompt,
                    standard.llm_response,
                    standard.llm_model,
                    standard.notes,
                ],
            )
        except Exception:
            pass
