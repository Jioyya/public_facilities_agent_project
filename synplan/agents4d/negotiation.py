"""四维价值智能体多轮协商（确定性）。

原理（对照单轮 merge_approved_rule_constraints 的升级点）：
- 单轮版：Mediator 一次取"最严格界"合成，不感知各维损失；
- 多轮版：每轮 Mediator 公布各维**张力**（该维约束相对"可达包络探针"的不可行量），
  张力为零的智能体按让步比例 δ 向自己的下限让一步（互惠规则），张力超阈的智能体
  受让步收益；收敛判据=全维张力 ≤ ε 或达轮次上限。
- 底线维（出行硬界）与规模维（n_cap/容量）**不参与让步**——一票否决语义保留。

可达包络探针（attainability probe）：一次 greedy_select（贪覆盖，上包络近似）
得到 (coverage, gini, vulnerable) 参考解——协商迭代不需要重跑搜索，纯界运算。

输入输出：
- run_negotiation(base, probe, *, vulnerable_metric=..., external_proposals=None)
  → NegotiationResult(constraints, rounds, converged)
- constraints 与 RuleConstraints 同构（可直接喂 nsga2_select），
  rounds 日志含每轮各维界值/张力/让步，全部可审计。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .. import config
from ..optimization.rule_constraints import RuleConstraints

# 参与让步的三维（metric 名与 RuleConstraints 字段对应）
_SOFT_DIMS: tuple[tuple[str, str, str], ...] = (
    # (metric, 字段, 方向)  ideal=规则软界原值；floor=可谈下限
    ("coverage", "min_coverage", "lower"),
    ("accessibility_gini", "max_gini", "upper"),
    ("vulnerable", "min_vulnerable", "lower"),      # vulnerable_metric 折算见 _metric_of
)
_VUL_METRICS = ("elderly_coverage", "child_coverage")


def _metric_of(field_name: str, vulnerable_metric: str) -> str:
    if field_name == "min_vulnerable":
        return vulnerable_metric
    if field_name == "min_coverage":
        return "coverage"
    return "accessibility_gini"


def _floors(base: RuleConstraints, vulnerable_metric: str) -> dict[str, float]:
    """各维可谈下限（让步不可越过）：诊断相对基线；无则规则界 ×0.85 松弛。"""
    soft = base.rule_soft_constraints
    cov0 = float(base.min_coverage) or 0.0
    gini0 = float(base.max_gini) if base.max_gini < 1.0 else 1.0
    vul0 = float(base.min_vulnerable) or 0.0
    floor_cov = soft.get("min_coverage_diagnostic_relative") or cov0 * 0.85
    floor_gini = gini0 * 1.10 if gini0 < 1.0 else 1.0
    floor_vul = soft.get("min_vulnerable_diagnostic_relative") or vul0 * 0.85
    return {"coverage": floor_cov, "accessibility_gini": floor_gini,
            _metric_of("min_vulnerable", vulnerable_metric): floor_vul}


def _diag_floor(cur: float, ideal: float, direction: str, mech_floor: float) -> float:
    """诊断底线（升级⑥）：让步底限不低于「现状 + DIAG_FLOOR_GAP_RESTORE·(ideal−现状)」
    的改善承诺。诊断较好（现状高）的街道 floor 上抬/下压（少让）；缺口极深的街道
    机械 floor（×0.85/×1.10）仍起作用——保留让步空间，导向"补设施"而非"硬扛标准"。
    现状值缺失（≤0）时不生效，返回机械 floor。"""
    if cur <= 0 or ideal <= 0:
        return mech_floor
    fd = cur + config.DIAG_FLOOR_GAP_RESTORE * (ideal - cur)
    if direction == "lower":
        return max(mech_floor, min(fd, ideal))
    return min(mech_floor, max(fd, ideal))


@dataclass
class DimensionAgent:
    """单维价值智能体：持有本维理想界（规则原值）与可谈下限。

    升级⑥（诊断感知，SYNPLAN_DIAGNOSTIC_AGENTS=1 时启用）：经 run_negotiation
    的 diag/memories 挂载本维诊断（现状值/缺口/严重度）与同类街道复盘记忆，
    让步速度 = 全局步长 × step_factor（severity×记忆调制，≤1 更谨慎），
    floor 可被"诊断底线"上抬（下界型）/下压（上界型）。
    张力公式不参与任何调制——收敛性保证不变。
    """

    name: str                       # 支撑能力-覆盖 / 空间品质-均衡 / 空间品质-脆弱
    field_name: str                 # RuleConstraints 字段
    direction: str                  # lower=越大越严 / upper=越小越严
    ideal: float                    # 本维理想界（规则软界）
    floor: float                    # 让步下限
    gap: float = 0.0                # 本维诊断缺口（感知）
    diag_value: float = 0.0         # 本维诊断现状值（感知）
    severity: str = ""              # 本维严重度（感知）
    step_factor: float = 1.0        # 让步速度调制因子（severity×memory）

    def tension(self, current: float, probe_val: float) -> float:
        """张力：当前界相对探针解的不可行量（≥0；0=本维界可达，无需让步）。

        lower 型（min_coverage/min_vulnerable）：界高于探针可达值 → 张力=界−探针；
        upper 型（max_gini）：界低于探针值 → 张力=探针−界。
        让步使界向 floor 移动 → 张力单调下降 → 收敛有保证。
        """
        if self.direction == "lower":
            return max(0.0, current - probe_val) if current > 0 else 0.0
        return max(0.0, probe_val - current) if current < 1.0 else 0.0

    def concede(self, current: float, step: float) -> float:
        """向 floor 让一步（不越过下限）。"""
        target = current + (self.floor - current) * step if self.direction == "lower" \
            else current + (self.floor - current) * step
        if self.direction == "lower":
            return round(max(target, self.floor), 6)
        return round(min(target, self.floor), 6)


@dataclass
class NegotiationResult:
    constraints: RuleConstraints
    rounds: list[dict] = field(default_factory=list)
    converged: bool = False

    @property
    def n_rounds(self) -> int:
        return len(self.rounds)


class Mediator:
    """Mediator：底线一票否决不变；其余维公布张力、按互惠规则合成让步。"""

    def __init__(self, eps: float | None = None):
        self.eps = eps if eps is not None else config.NEGOTIATION_EPS

    def evaluate(self, agents: dict[str, DimensionAgent], bounds: dict[str, float],
                 probe: dict[str, float]) -> dict[str, float]:
        return {name: a.tension(bounds[a.field_name], probe.get(a.field_name, 0.0))
                for name, a in agents.items()}


def run_negotiation(
    base: RuleConstraints,
    probe,
    *,
    vulnerable_metric: str = "elderly_coverage",
    max_rounds: int | None = None,
    step: float | None = None,
    external_proposals: list[dict] | None = None,
    diag: dict | None = None,
    memories: list[dict] | None = None,
    radius_ctx: dict | None = None,
) -> NegotiationResult:
    """多轮协商主入口。

    base   : merge_approved_rule_constraints 的单轮结果（轮 0 最严格界）
    probe  : EvalResult（greedy 探针解）或含 coverage/accessibility_gini/
             vulnerable_coverage 的对象
    external_proposals : 过校验器的外部（LLM）提案
                         [{"metric","value","rule_id","rationale"}]，作为各维
                         初始界参与协商（仍受 floor 约束，不可越权）。
    diag   : 诊断行（升级⑥感知源：现状/缺口/严重度；SYNPLAN_DIAGNOSTIC_AGENTS=1
             才消费，默认关时整体忽略——与基线逐比特一致）
    memories: recall_memory 取回的同类街道复盘记忆（升级⑥调制源：capacity_binding
             存在时附加减速；同上默认关忽略）
    radius_ctx: 半径通道（方案R，SYNPLAN_RADIUS_CHANNEL=1 时由 optimizer 传入）：
             {"R_m": 政策半径, "unmet_now": 现状 R 外未覆盖占比, "rule_id", "source_title"}。
             新增第四维智能体「支撑能力-半径」：界 max_unmet_radius ideal=0（政策语义
             "半径外无人"）严格起步，floor=unmet_now×(1−DIAG_FLOOR_GAP_RESTORE)
             （改善承诺）；严重度未定义 → step_factor 仅承载记忆调制。
    """
    max_rounds = max_rounds if max_rounds is not None else config.NEGOTIATION_MAX_ROUNDS
    step = step if step is not None else config.NEGOTIATION_STEP

    constraints = copy.deepcopy(base)
    soft = base.rule_soft_constraints
    floors = _floors(base, vulnerable_metric)

    # -- 升级⑥：诊断感知（默认关）-------------------------------------------
    # 每维挂载现状/缺口/严重度 → step_factor 调制让步速度；floor 换诊断底线。
    # 只调制"让多快、让到哪"，不进张力公式——收敛单调性保持。
    perceive = bool(config.DIAGNOSTIC_AGENTS and diag)
    diag_cur: dict[str, float] = {}
    diag_gap: dict[str, float] = {}
    diag_sev: dict[str, str] = {}
    mem_factor = 1.0
    mem_tags: list[str] = []
    if perceive:
        from ..diagnosis.engine import _severity

        cov_rate = float(diag.get("coverage_rate") or 0.0)
        gini_val = float(diag.get("accessibility_gini") or 0.0)
        vul_rate = float(diag.get("vulnerable_coverage") or 0.0)
        acc_gap = float(diag.get("access_gap") or 0.0)
        qua_gap = float(diag.get("quality_gap") or 0.0)
        diag_cur = {"min_coverage": cov_rate, "max_gini": gini_val,
                    "min_vulnerable": vul_rate}
        diag_gap = {"min_coverage": acc_gap, "max_gini": qua_gap,
                    "min_vulnerable": qua_gap}
        diag_sev = {
            "min_coverage": str(diag.get("access_severity")
                                or _severity(acc_gap, cov_rate, is_coverage=True)),
            "max_gini": str(diag.get("quality_severity") or _severity(qua_gap)),
            "min_vulnerable": str(diag.get("quality_severity") or _severity(qua_gap)),
        }
        # 诊断底线：floor 从"规则界×0.85 兜底"升级为"保住现状+25%缺口的改善承诺"
        floors["coverage"] = _diag_floor(
            cov_rate, float(soft.get("min_coverage", 0.0) or 0.0),
            "lower", floors["coverage"])
        floors["accessibility_gini"] = _diag_floor(
            gini_val, float(soft.get("max_gini", 1.0) or 1.0),
            "upper", floors["accessibility_gini"])
        floors[_metric_of("min_vulnerable", vulnerable_metric)] = _diag_floor(
            vul_rate, float(soft.get("min_vulnerable", 0.0) or 0.0),
            "lower", floors[_metric_of("min_vulnerable", vulnerable_metric)])
        # 复盘记忆调制：同类街道存在 capacity_binding 归因 → 全体软维附加减速
        if memories:
            mem_tags = sorted({str(r.get("cause_tag") or "") for r in memories} - {""})
            if "capacity_binding" in mem_tags:
                mem_factor = float(config.DIAG_MEMORY_STEP_FACTOR)

    agents: dict[str, DimensionAgent] = {
        "支撑能力-覆盖": DimensionAgent("支撑能力-覆盖", "min_coverage", "lower",
                                    float(soft.get("min_coverage", 0.0) or 0.0),
                                    floors["coverage"]),
        "空间品质-均衡": DimensionAgent("空间品质-均衡", "max_gini", "upper",
                                    float(soft.get("max_gini", 1.0) or 1.0),
                                    floors["accessibility_gini"]),
        "空间品质-脆弱": DimensionAgent("空间品质-脆弱", "min_vulnerable", "lower",
                                    float(soft.get("min_vulnerable", 0.0) or 0.0),
                                    floors[_metric_of("min_vulnerable", vulnerable_metric)]),
    }
    if radius_ctx is not None:
        unmet_now = float(radius_ctx.get("unmet_now") or 0.0)
        floor_unmet = round(unmet_now * (1.0 - float(config.DIAG_FLOOR_GAP_RESTORE)), 6)
        # 插入于 perceive 循环前 → severity=""（半径锚无严重度语义）→
        # step_factor = 1.0 × mem_factor（仅记忆调制），由下方 perceive 循环统一赋值
        agents["支撑能力-半径"] = DimensionAgent(
            "支撑能力-半径", "max_unmet_radius", "upper", 0.0, floor_unmet)
    if perceive:
        for a in agents.values():
            a.gap = diag_gap.get(a.field_name, 0.0)
            a.diag_value = diag_cur.get(a.field_name, 0.0)
            a.severity = diag_sev.get(a.field_name, "")
            a.step_factor = config.DIAG_SEVERITY_STEP_FACTOR.get(a.severity, 1.0) * mem_factor
    # 维护派生字段 → metric 映射（张力计算用探针解的字段值）
    field_probe = {
        "min_coverage": float(getattr(probe, "coverage", 0.0)),
        "max_gini": float(getattr(probe, "accessibility_gini", 1.0)),
        "min_vulnerable": float(getattr(probe, "vulnerable_coverage", 0.0)),
    }
    if radius_ctx is not None:
        field_probe["max_unmet_radius"] = float(getattr(probe, "unmet_radius", 0.0))

    # 外部（LLM）提案进入初始界（clamp 到 [floor, ideal] 区间；越权部分记日志）
    by_field = {a.field_name: a for a in agents.values()}
    external_log: list[dict] = []
    for p in external_proposals or []:
        fname = {"coverage": "min_coverage", "accessibility_gini": "max_gini",
                 "vulnerable": "min_vulnerable",
                 _metric_of("min_vulnerable", vulnerable_metric): "min_vulnerable"}.get(
                     p.get("metric", ""))
        if fname is None or fname not in by_field:
            continue
        a = by_field[fname]
        v = float(p.get("value", 0.0))
        if a.direction == "lower":
            clamped = min(max(v, a.floor), max(a.ideal, a.floor))
        else:
            clamped = max(min(v, a.floor), min(a.ideal, a.floor))
        # 写入软约束原始提案值（ideal 不变——LLM 只能调初始界，不能改规则界）
        constraints.rule_soft_constraints[f"{fname}_llm_init"] = clamped
        external_log.append({"metric": p.get("metric"), "value": clamped,
                             "rule_id": p.get("rule_id"), "rationale": p.get("rationale", "")})

    # 初始界：轮 0 = Mediator 最严格界（与单轮版一致）；有 LLM 提案则以其为初始
    bounds = {"min_coverage": float(constraints.min_coverage),
              "max_gini": float(constraints.max_gini),
              "min_vulnerable": float(constraints.min_vulnerable)}
    if radius_ctx is not None:
        bounds["max_unmet_radius"] = 0.0   # 政策语义"半径外无人"：严格起步，向 floor 松弛
    for lg in external_log:
        fname = {"coverage": "min_coverage", "accessibility_gini": "max_gini",
                 "vulnerable": "min_vulnerable"}.get(lg["metric"], "")
        if fname:
            bounds[fname] = constraints.rule_soft_constraints[f"{fname}_llm_init"]

    mediator = Mediator()
    rounds: list[dict] = []
    converged = False

    for rnd in range(1, max_rounds + 1):
        tensions = mediator.evaluate(agents, bounds, field_probe)
        max_t = max(tensions.values()) if tensions else 0.0
        entry = {"round": rnd,
                 "bounds": {k: round(v, 6) for k, v in bounds.items()},
                 "tensions": {k: round(v, 6) for k, v in tensions.items()}}
        if perceive:
            entry["basis"] = {name: {"gap": round(a.gap, 4), "severity": a.severity,
                                     "step": round(step * a.step_factor, 4)}
                              for name, a in agents.items()}
        if max_t <= mediator.eps:
            entry["action"] = "converged"
            rounds.append(entry)
            converged = True
            break
        # 让步：张力>ε 的智能体向自己的 floor 让 δ·step_factor 步
        # （底线维不参与，未列入 agents；升级⑥中 step_factor 承载严重度/记忆调制）
        actions: dict[str, float] = {}
        for name, a in agents.items():
            if tensions[name] > mediator.eps:
                new_b = a.concede(bounds[a.field_name], step * a.step_factor)
                if abs(new_b - bounds[a.field_name]) > 1e-9:
                    actions[name] = new_b
                    bounds[a.field_name] = new_b
        entry["action"] = "concede" if actions else "stalemate"
        entry["concessions"] = {k: round(v, 6) for k, v in actions.items()}
        rounds.append(entry)
        if not actions:
            break

    # 合成最终约束（轮 0 底线硬界保持不变；松弛转硬裕度沿用原 soft 值重算）
    constraints.min_coverage = bounds["min_coverage"]
    constraints.max_gini = bounds["max_gini"]
    constraints.min_vulnerable = bounds["min_vulnerable"]
    if "max_unmet_radius" in bounds:
        constraints.max_unmet_radius = bounds["max_unmet_radius"]
        constraints.audit.append({
            "metric": "radius_anchor", "target": "max_unmet_radius",
            "value": {"R_m": radius_ctx.get("R_m"),
                      "unmet_now": round(float(radius_ctx.get("unmet_now") or 0.0), 4),
                      "final_bound": round(float(constraints.max_unmet_radius), 4)},
            "source": str(radius_ctx.get("source") or "service_radius_rule"),
            "rule_id": str(radius_ctx.get("rule_id") or ""),
        })
    constraints.audit.append({
        "metric": "negotiation", "target": "final_bounds",
        "value": {k: round(v, 4) for k, v in bounds.items()},
        "source": "agents4d_negotiation",
        "rule_id": f"rounds={len(rounds)};converged={converged}",
    })
    if external_log:
        constraints.audit.append({
            "metric": "llm_proposals", "target": "external_init",
            "value": external_log, "source": "llm_proposer_validated",
            "rule_id": f"{len(external_log)}_accepted",
        })
    if perceive:
        constraints.audit.append({
            "metric": "diagnostic_perception", "target": "dimension_agents",
            "value": {a.name: {"diag_value": round(a.diag_value, 4),
                               "gap": round(a.gap, 4), "severity": a.severity,
                               "step_factor": round(a.step_factor, 3),
                               "floor": round(a.floor, 4)}
                      for a in agents.values()},
            "source": "agents4d_perception", "rule_id": "diag_agents=1",
        })
        if mem_factor < 1.0:
            constraints.audit.append({
                "metric": "agent_memory", "target": "concession_modulation",
                "value": {"factor": mem_factor, "n_memories": len(memories or []),
                          "cause_tags": mem_tags},
                "source": "agents4d_memory", "rule_id": "diag_agents=1",
            })
    return NegotiationResult(constraints=constraints, rounds=rounds, converged=converged)
