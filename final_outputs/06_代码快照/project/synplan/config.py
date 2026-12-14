"""synplan 全局配置：.env 加载、路径、运行开关。

约定与冻结包 shared/common/config.py 语义对齐：
- POSTGIS_CONN 环境变量为唯一数据库入口（postgresql://user:pass@host:port/db）
- search_path 沿用八 schema 约定
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# .env 加载（自实现，避免 python-dotenv 依赖）——先于路径解析，
# 使 SYNPLAN_OUTPUT_DIR 等目录开关在 .env 中同样生效
# ---------------------------------------------------------------------------


def _load_dotenv(path: Path) -> dict:
    env = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
_FILE_ENV = _load_dotenv(ENV_FILE)


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name) or _FILE_ENV.get(name) or default


# 静态制图专用；网页仍从 TIANDITU_KEY 读取浏览器端密钥。
TIANDITU_SERVER_KEY = _get("TIANDITU_SERVER_KEY")


# ---------------------------------------------------------------------------
# 路径（SYNPLAN_OUTPUT_DIR 可把一次正式实验的全部产物定向到独立 run 目录，
# 如 experiments/run_20261112_full；缺省 outputs/ 为开发沙盒）
# ---------------------------------------------------------------------------

OUTPUT_DIR = Path(_get("SYNPLAN_OUTPUT_DIR") or PROJECT_ROOT / "outputs")
EXPERIMENT_DIR = PROJECT_ROOT / "experiments"
BASELINE_DIR = EXPERIMENT_DIR / "baseline_v3_20261111"   # v3 口径基线存档（正式产物，deliverables 数据源）
CACHE_DIR = PROJECT_ROOT / "cache"
OSM_CACHE_DIR = CACHE_DIR / "osm"
GRAPH_CACHE_DIR = CACHE_DIR / "osmnx"
MATRIX_CACHE_DIR = CACHE_DIR / "network_matrix"   # 路网距离矩阵磁盘缓存
DELIVERABLE_DIR = PROJECT_ROOT / "deliverables"

for _d in (OUTPUT_DIR, CACHE_DIR, OSM_CACHE_DIR, GRAPH_CACHE_DIR, MATRIX_CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

OSM_PBF_PATH = OSM_CACHE_DIR / "hubei-latest.osm.pbf"


def rule_audit_file(name: str) -> Path:
    """rule_audit 审计件解析：当前 OUTPUT_DIR 优先，缺失则回退 v3 基线存档。

    NL 层（报告/问答）运行时依赖 diagnostic_standards.csv；归档基线后
    新 run 目录在 `rule-audit` 执行前也能用基线件正常应答。
    """
    for base in (OUTPUT_DIR, BASELINE_DIR):
        p = base / "rule_audit" / name
        if p.exists():
            return p
    return OUTPUT_DIR / "rule_audit" / name


# ---------------------------------------------------------------------------
# 数据库（惰性校验：import 不抛错，连接时才要求，便于离线开发与单测）
# ---------------------------------------------------------------------------

POSTGIS_CONN = _get("POSTGIS_CONN", "")


def require_postgis_conn() -> str:
    """返回连接串；未配置时给出明确指引。"""
    conn = POSTGIS_CONN or _get("POSTGIS_CONN", "")
    if not conn:
        raise RuntimeError(
            "POSTGIS_CONN 未配置：请在项目根目录 .env 写入 "
            "POSTGIS_CONN=postgresql://postgres:密码@127.0.0.1:5432/hx"
        )
    return conn

POSTGIS_SCHEMAS = "data,knowledge,diagnostic,benchmark,app,negotiation,optimization,public"

# ---------------------------------------------------------------------------
# 运行开关
# ---------------------------------------------------------------------------

# strict_rule_binding：诊断标准必须来自规则绑定，缺绑定即抛 RuleBindingError（禁止静默 model_default）
STRICT_RULE_BINDING = _get("SYNPLAN_STRICT_RULE_BINDING", "1") not in {"0", "false", "False"}

# LLM 提供方：mock（离线保底）| deepseek（OpenAI 兼容增强，仅组织语言，不生成阈值）
LLM_PROVIDER = _get("LLM_PROVIDER", "mock")
LLM_MODEL = _get("LLM_MODEL", "deepseek-chat")
LLM_API_KEY = _get("LLM_API_KEY", "")
LLM_BASE_URL = _get("LLM_BASE_URL", "https://api.deepseek.com/v1")

RANDOM_SEED = int(_get("SYNPLAN_SEED", "42"))

# ---------------------------------------------------------------------------
# 设施类型。中学保留为兼容别名，新实验使用初中、高中分别计算。
# ---------------------------------------------------------------------------

# (type_level2 规则面键, domain, 显示名, 需求人群列, 脆弱群体列)
# demand_col：load_street_cells 返回 dict 的需求人口键（教育=分学段适龄人口，
# 2026-11-11 口径：幼儿园 1-5 岁/小学 5-10 岁/中学 10-15 岁，半开区间归单波段）；
# vulnerable_col：脆弱群体维人口键（医疗=<10 岁+65+，教育=1-14 岁整组）。
FACILITY_TYPES = {
    "幼儿园": {"domain": "edu", "display": "幼儿园",
               "demand_col": "age_b2", "vulnerable_col": "child"},
    "小学": {"domain": "edu", "display": "小学",
             "demand_col": "age_b3", "vulnerable_col": "child"},
    "初中": {"domain": "edu", "display": "初中",
             "demand_col": "age_b4", "vulnerable_col": "child"},
    "高中": {"domain": "edu", "display": "高中",
             "demand_col": "age_b5", "vulnerable_col": "child"},
    "中学": {"domain": "edu", "display": "中学",
             "demand_col": "age_b4", "vulnerable_col": "child"},
    "基层医疗卫生机构": {"domain": "medical", "display": "基层医疗卫生机构",
                        "demand_col": "pop", "vulnerable_col": "vul_medical"},
}

EDU_TYPES = ["幼儿园", "小学", "初中", "高中"]
MEDICAL_TYPES = ["基层医疗卫生机构"]
# 正式实验类型固定为五类；兼容别名“中学”不进入跑批分母。
EXPERIMENT_TYPES = EDU_TYPES + MEDICAL_TYPES


def demand_col_for(facility_type: str) -> str:
    """设施类型 → 需求人口列名（load_street_cells 返回 dict 的键）。"""
    return FACILITY_TYPES[facility_type]["demand_col"]


def vulnerable_col_for(facility_type: str) -> str:
    """设施类型 → 脆弱群体人口列名（load_street_cells 返回 dict 的键）。"""
    return FACILITY_TYPES[facility_type]["vulnerable_col"]


def vulnerable_metric_for(facility_type: str) -> str:
    """设施类型 → 脆弱群体指标规则键（规则库锚点名，不改规则库）。

    医疗挂 elderly_coverage、教育挂 child_coverage；实际群体口径由
    vulnerable_col 定义（医疗=<10+65+，教育=1-14），诊断 detail 留痕。
    """
    return "elderly_coverage" if FACILITY_TYPES[facility_type]["domain"] == "medical" \
        else "child_coverage"

# ---------------------------------------------------------------------------
# 规则面类型匹配：数据面类型 → rules_norm 的 type_level2/3 匹配键（含上级类目与别名）
# 说明：学校类通用规则挂 L2"学校"；医疗基层规则挂"基层医疗机构"及 L3 卫生院/服务站
# ---------------------------------------------------------------------------

TYPE_RULE_KEYS = {
    "幼儿园": ["幼儿园", "学校"],
    "小学": ["小学", "学校"],
    "初中": ["中学", "初中", "学校"],
    "高中": ["中学", "高中", "学校"],
    "中学": ["中学", "初中", "高中", "学校"],
    "基层医疗卫生机构": ["基层医疗机构", "乡镇卫生院及社区卫生服务中心", "社区卫生服务站", "村卫生室"],
}

# ---------------------------------------------------------------------------
# 方法学默认值（显式登记，全程留痕；仅用于规则库无锚点的指标——绝不静默）
# 报告中标注为"专家设定值（无政策文本锚点，沿用课题组既有口径）"
# ---------------------------------------------------------------------------

METHOD_DEFAULTS = {
    "accessibility_gini_threshold": 0.40,      # 可达性基尼上限（沿用既有诊断口径 0.40）
    "elderly_coverage_standard": 0.60,         # 老年覆盖下限（医疗脆弱群体维）
    "coverage_standard_edu": 0.90,             # 教育空间覆盖率下限（幼/小：10-15 分钟生活圈目标口径）
    "coverage_standard_edu_middle": 0.85,      # 中学空间覆盖率下限
    "coverage_standard_medical": 0.65,         # 基层医疗空间覆盖率下限（沿用既有诊断口径）
    "min_separation_km": 0.5,                  # 新增设施最小间距
}


def method_defaults_for(facility_type: str) -> dict[str, float]:
    """按设施类型实例化方法学默认（诊断指标名 → 默认值），供 RuntimeRuleProvider 第三级回退。

    键为运行时指标名（coverage/accessibility_gini/elderly_coverage/child_coverage），
    coverage 按域取 education/medical 分档默认。
    """
    domain = FACILITY_TYPES.get(facility_type, {}).get("domain", "")
    coverage_key = {
        "edu": "coverage_standard_edu_middle" if facility_type in ("中学", "初中", "高中") else "coverage_standard_edu",
        "medical": "coverage_standard_medical",
    }.get(domain)
    defaults: dict[str, float] = {}
    if coverage_key:
        defaults["coverage"] = METHOD_DEFAULTS[coverage_key]
        if domain == "edu":
            defaults["child_coverage"] = METHOD_DEFAULTS[coverage_key]
    if domain == "medical":
        defaults["elderly_coverage"] = METHOD_DEFAULTS["elderly_coverage_standard"]
    defaults["accessibility_gini"] = METHOD_DEFAULTS["accessibility_gini_threshold"]
    return defaults

# ---------------------------------------------------------------------------
# 指标语义过滤：metric_name 相同但语义不同（政策达成率 vs 空间可达）时的收录/排除词
# 规则名或指标语义含"入园率/普惠率"等达成率表述者不作空间覆盖阈值使用
# ---------------------------------------------------------------------------

SEMANTIC_EXCLUDE = [
    "入园率", "普惠", "毛", "占比", "达标率", "配备比例", "编制", "床位配置",
    "比重", "参保", "建档", "覆盖（适用范围待审）",
]
SEMANTIC_INCLUDE_HINTS = ["覆盖", "可达", "步行", "服务半径", "服务范围", "15分钟", "10分钟", "5分钟"]

# 数据面 type_level3 → 规则面 type_level2 上卷映射（data_facilities_edu 用）
EDU_L3_TO_L2 = {
    "幼儿园": "幼儿园",
    "小学": "小学",
    "初中": "中学",
    "高中": "中学",
    "九年一贯制": "小学",  # 双计入：split_l2=True 时两侧 L2 各计一次（幼儿园除外）
    "完全中学": "中学",
    "edu_other": "edu_other",  # 特殊教育/中职/培训/高校等，不入诊断
}

# ---------------------------------------------------------------------------
# 诊断口径常量（与冻结包 diagnostic_engine 对齐）
# ---------------------------------------------------------------------------

WALK_SPEED_KMH = 5.0            # 步行 5km/h → 15min = 1250m
SEVERITY_THRESHOLDS = {         # gap 分级（diagnostic_engine._identify_issue_and_severity 口径）
    "critical": 0.30,
    "high": 0.15,
    "medium": 0.05,
}
CDI_BASE_WEIGHTS = {"access": 0.50, "quality_equity": 0.30, "quality_vulnerable": 0.20}
MIN_SEPARATION_KM_DEFAULT = 0.5

# ---------------------------------------------------------------------------
# 教育设施标准规模假设（方法学假设：库内无学位容量数据时的规模缺口测算）
# 结题报告标注"课题组假设值（班额×班数，参照《城市居住区规划设计标准》配建班级）"；
# 用户提供班级数/学位数数据后自动替换为实测容量。
# ---------------------------------------------------------------------------
EDU_SEATS_PER_FACILITY = {
    "幼儿园": 12 * 30,    # 12 班 × 30 人 = 360 座
    "小学": 24 * 45,      # 24 班 × 45 人 = 1080 座
    "中学": 24 * 50,      # 24 班 × 50 人 = 1200 座
    "初中": 24 * 50,
    "高中": 24 * 50,
}

# 人口格网 v3 口径（2026-11-10 重组 + 2026-11-11 适龄化决策）：
# data.pop_all（总人口 1 波段）+ data.pop_age（20 年龄段波段），
# 波段注册表 data.pop_age_bands（[lo,hi) 半开区间）；像素 ~83m（0.000833°，WGS84）。
# 波段编号：1=<1 岁、2=1-4、3=5-9、4=10-14、5=15-19、…、15=65-69、…、20=90+。
POP_ELDERLY_BANDS = tuple(int(x) for x in
                          _get("SYNPLAN_POP_ELDERLY_BANDS", "15,16,17,18,19,20").split(","))

# 教育适龄需求波段（半开区间整组归口，零分摊；边界值 5/10/15 岁归入下一学段）：
# 幼儿园 1-5 岁→band2、小学 5-10 岁→band3、中学 10-15 岁→band4
EDU_DEMAND_BANDS = {"幼儿园": (2,), "小学": (3,), "初中": (4,), "高中": (5,)}

# 教育脆弱群体维（child 列）：1-14 岁整组（band2+3+4）。
# 不用适龄人口自身——否则教育 vulnerable_coverage 恒等于 coverage，品质维退化。
EDUCATION_VULNERABLE_BANDS = (2, 3, 4)

# 医疗脆弱群体（vul_medical 列）：<10 岁（band1+2+3）+ 65+ 岁（band15-20）
MEDICAL_VULNERABLE_BANDS = (1, 2, 3, 15, 16, 17, 18, 19, 20)

# ---------------------------------------------------------------------------
# 路网可达性（薄拷贝 backend/network_accessibility.py 语义）
# ---------------------------------------------------------------------------

NETWORK_TYPE = "walk"
NETWORK_BOUNDARY_BUFFER_M = 1250          # 街道边界外扩后提路网（跨界可达）
NETWORK_GRAPH_CACHE_VERSION = "cross_boundary_b1250_v1"
DECAY_FUNCTION = "gaussian"               # exp(-2·r²)，与 kernels.distance_decay 一致
DEFAULT_MAX_TIME_MIN = 15
MAX_NETWORK_CANDIDATE_FACTOR = 3.0        # 候选路网评估截止放宽倍数（冻结包语义）

# 可达性主口径（2026-11-11 重构）：network=路网距离矩阵（主口径），
# straightline=haversine 直线（仅新旧口径对拍/图不可用时回退，回退必须留痕 basis）
ACCESSIBILITY_MODE = _get("SYNPLAN_ACCESSIBILITY_MODE", "network")

# ---------------------------------------------------------------------------
# 空间优化（W3，语义对齐冻结包 spatial_engine/benchmark）
# ---------------------------------------------------------------------------

N_NEW_CAP = 8                             # 单街道新增上限（benchmark n_new_cap=8）

# -- 市域限额实验（2026-11-26 设计；默认 fixed8 保持既有口径逐比特可复现） ------
# policy 模式两级数量约束（均溯源规则库，无硬编码总盘）：
#   街道层：自身千人指标缺口折算 K_s（ceil((常住×座/千人−校数×席位)/席位)，封顶 3），
#           K_s=0 街道输出"规模达标·本期不建"；
#   全市层：Σ K_s（各街道自身核算汇总）= 市级整理的总量约束（citywide_selector），
#           超出的街道选址按总量做名额调剂/落选。
# CITYWIDE_QUOTA 仅作敏感性/对照情景（民生实事节奏，非规则库锚点，报告须标注）。
N_NEW_CAP_MODE = _get("SYNPLAN_N_NEW_CAP_MODE", "fixed8")   # fixed8 | policy
POLICY_CAP_MAX = int(_get("SYNPLAN_POLICY_CAP_MAX", "3"))   # 街道自身缺口折算上限（防单街道一轮 4+ 所）
CITYWIDE_QUOTA = int(_get("SYNPLAN_CITYWIDE_QUOTA", "20"))  # 敏感性情景总量（非主约束）
# 候选需求门槛（policy 模式生效）：候选簇需求人口低于阈值即剔除（防微格网锚点）。
# 医疗 200 = 自然村民小组级下限（防几户散居触发锚点；村室 500-3000 服务人口语义
# 由 1000m 半径与市级择优承接，不落在本门槛）。小学 45 = 1 个班（班额 45 人）。
NEWFAC_MIN_DEMAND = {
    "幼儿园": 0.0, "小学": float(_get("SYNPLAN_NEWFAC_MIN_DEMAND_EDU", "45")),
    "初中": 0.0, "高中": 0.0,
    "基层医疗卫生机构": float(_get("SYNPLAN_NEWFAC_MIN_DEMAND_MED", "200")),
}
CANDIDATE_POOL_SIZE = 30                  # 每街道候选池规模（benchmark candidate_count=30）
RULE_HARD_MARGIN = 0.95                   # 规则软约束松弛转硬：下界型 ×0.95
RULE_HARD_MARGIN_GINI = 1.05              # 上界型 ×1.05
PRIORITY_OFFSET_CAP = 0.25                # 规则优先级目标权重偏移封顶（冻结包 v4.6）
NSGA2_POP_SIZE = 40
NSGA2_GENERATIONS = 60
GREEDY_TARGET_GAIN = 0.01                 # Greedy 停止：边际覆盖增益 <1%

# ---------------------------------------------------------------------------
# 四维价值智能体协商层（W6+ 升级：多轮提案-让步，确定性可复现）
# ---------------------------------------------------------------------------

NEGOTIATION_ROUNDS = int(_get("SYNPLAN_NEGOTIATION_ROUNDS", "3"))   # 主方法默认协商；对照组显式设 0
NEGOTIATION_MAX_ROUNDS = 3                # 多轮协商轮次上限
NEGOTIATION_STEP = 0.25                   # 每轮向可谈区间下限让步的比例
NEGOTIATION_EPS = 0.02                    # 收敛阈：各维张力 ≤ 此值即收敛
LLM_PROPOSER = _get("LLM_PROPOSER", "off")   # off | deepseek（提案强制过规则校验器）
# L1 升级：LLM 提案接入优化主路径（optimize_street 协商前）——默认关=与基线逐比特一致；
# 开启后提案仍强制过 validate_proposals（白名单+rule_id 存在性+可谈区间），只作协商初始界
LLM_IN_LOOP = _get("SYNPLAN_LLM_IN_LOOP", "0") not in {"0", "false", "False"}
# LLM_IN_LOOP 开启时，默认按角色执行规划→工具→反思；可为旧实验显式关闭。
AGENT_REASONING = _get("SYNPLAN_AGENT_REASONING", "1") not in {"0", "false", "False"}
AGENT_MAX_TURNS = int(_get("SYNPLAN_AGENT_MAX_TURNS", "8"))
AGENT_MAX_TOOL_CALLS = int(_get("SYNPLAN_AGENT_MAX_TOOL_CALLS", "12"))
# LLM 必需模式（与 LLM_IN_LOOP 同开使用）：提案调用失败（额度/断网/格式错）时
# 抛错中止跑批（检查点已保存，修复后 --resume 续跑），而非静默回退确定性协商——
# 用于保证主实验（M3/E5）每行结果都是完整主栈产物
LLM_REQUIRED = _get("SYNPLAN_LLM_REQUIRED", "0") not in {"0", "false", "False"}
LLM_CLAUSE_PACK_N = int(_get("SYNPLAN_LLM_CLAUSE_PACK_N", "12"))    # 主依据条款包上限
LLM_CLAUSE_SEARCH_N = int(_get("SYNPLAN_LLM_CLAUSE_SEARCH_N", "8"))  # 检索语料补充上限

# ---------------------------------------------------------------------------
# 复盘式反思 + 跨运行记忆（W6+ 升级：预测 vs 仿真实测偏差 → agent_memory）
# ---------------------------------------------------------------------------

AFTER_ACTION_REVIEW = _get("SYNPLAN_AAR", "1") not in {"0", "false", "False"}
AGENT_MEMORY_TABLE = "diagnostic.agent_memory"

# ---------------------------------------------------------------------------
# 诊断感知型四维智能体（W6+ 升级⑥：诊断作为智能体一等感知，默认关=与基线同解）
# 机制：①各维感知本维诊断 gap/severity；②严重度调制让步速度（缺口 critical 的维
# 让得更谨慎——缺得越狠越应补设施而非松标准）；③诊断底线（floor 至少保住
# 现状+gap_restore·缺口的改善承诺）；④同类街道 capacity_binding 复盘记忆附加减速。
# 张力公式不参与调制（收敛性保证不变）；全部确定性，无 LLM 参与。
# ---------------------------------------------------------------------------

DIAGNOSTIC_AGENTS = _get("SYNPLAN_DIAGNOSTIC_AGENTS", "0") not in {"0", "false", "False"}
DIAG_SEVERITY_STEP_FACTOR = {"critical": 0.5, "high": 0.75}   # 其余 severity=1.0
DIAG_MEMORY_STEP_FACTOR = 0.75            # capacity_binding 记忆存在时的附加减速因子
DIAG_FLOOR_GAP_RESTORE = 0.25             # 诊断底线：floor ≥ 现状 + 25%·(ideal−现状)

# ---------------------------------------------------------------------------
# 服务半径规则指标（主方法默认启用；消融对照可显式关闭）
# 机制：服务半径规则锚（resolve_radius）→ 协商新增第四维「支撑能力-半径」：
#   max_unmet_radius 界（ideal=0 严格起步，floor=现状未覆盖×(1−RESTORE) 改善承诺），
#   经 RuleConstraints.violation 进 NSGA-II。不改变主口径（catchment/诊断/基线解）。
# ---------------------------------------------------------------------------
RADIUS_CHANNEL = _get("SYNPLAN_RADIUS_CHANNEL", "1") not in {"0", "false", "False"}
# 半径语料内质量闸（gen2_radius_audit 审计结论，全库统一适用、可复现）
# 设置一处=配置密度语义（非服务半径上限）；出入口=非半径；测算/缓冲=覆盖评估方法；避难=混合条款
RADIUS_SEMANTIC_EXCLUDE = ("出入口", "测算", "缓冲", "避难", "设置一处")
RADIUS_SANITY_M = (50.0, 5000.0)          # 半径数值合理区间（米）
# 只有经过人工审查并明确登记的特殊情形才使用覆盖值；默认按规则库自动解析。
RADIUS_MANUAL_OVERRIDE_M = {}

# ---------------------------------------------------------------------------
# 闭环仿真（W4，项目书三类仿真智能体 + SimInformedLoop）
# ---------------------------------------------------------------------------

SIM_LOOP_LAMBDA = 0.5                     # 适应度修正：fitness = 规则加权分 − λ·overflow_ratio
SIM_SATURATION_RATIO = 0.8                # 设施状态机：load/cap ≥0.8 crowded，>1.0 saturated
LOOP_OVERFLOW_TRIGGER = 0.01              # R2 触发阈值：overflow_ratio > 1% 才进入约束反馈轮
LOOP_N_NEW_CAP_R2 = 10                    # R2 n_new 上调（benchmark cap8 → 闭环放宽至 10）
# 医疗单设施服务容量（规则锚点：rules_constraints hard「社区卫生服务中心服务人口>10万
# 应增设」→ 单设施承载上限 10 万人；千人床位规则属区级以上医院，不适用于基层）
MEDICAL_SERVICE_POP_PER_FACILITY = 100_000
# policy 模式医疗分型容量假设（方法学设定，报告披露；fixed8 模式不消费、旧口径不变）
MEDICAL_SUBTYPE_CAPACITY = {
    "center": 100_000,          # 社区卫生服务中心：服务人口上限（规则锚点 10 万）
    "township_center": 30_000,  # 乡镇卫生院：3万-10万承载带下限
    "station": 8_000,           # 社区卫生服务站：常见服务规模假设
    "village_clinic": 1_000,    # 村卫生室：行政村人口带下限
    "unverified": 10_000,       # 待核验：沿用中心上限（保守）
}
# 韧性指标（方法学扩展，无规则锚点，报告标注）
RESILIENCE_MIN_FACS = 2                   # 多源可达：15min 内 ≥2 同类设施人口占比
