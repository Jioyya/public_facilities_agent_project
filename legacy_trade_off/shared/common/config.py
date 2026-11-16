"""
trade_off/config.py - 配置文件

配置加载优先级（从高到低）：
1. 系统环境变量 (export KEY=value)
2. .env 文件 (项目根目录或 trade_off/ 目录)
3. 本文件中的默认值

敏感信息（API Key、数据库密码）应只放在 .env 中，不要提交到 git。
"""
import os

# 加载 .env 文件（如果存在）
try:
    from dotenv import load_dotenv
    # 先尝试加载 trade_off/.env，再尝试加载项目根目录的 .env
    env_paths = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'),
    ]
    for env_path in env_paths:
        if os.path.exists(env_path):
            load_dotenv(env_path, override=False)
            break
except ImportError:
    pass

# ==================== LLM配置 ====================
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "deepseek")  # deepseek / openai / azure / mock-explicit-dev
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.3"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "2000"))
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "120"))  # 单次LLM调用超时(秒)
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "1"))  # LLM失败重试次数

# LLM 配置校验
if LLM_PROVIDER != "mock" and not LLM_API_KEY:
    print("[warning] LLM_API_KEY is not set; LLM-backed methods will fail until it is configured.")

# ==================== 数据配置 ====================
# 数据模式: postgis only for formal experiments
DATA_MODE = os.getenv("DATA_MODE", "postgis")
if DATA_MODE != "postgis":
    raise RuntimeError("DATA_MODE must be 'postgis' for real-data experiments.")

# PostGIS连接字符串
# 格式: postgresql://user:password@host:port/database
POSTGIS_CONN = os.getenv("POSTGIS_CONN", "")

if not POSTGIS_CONN:
    raise RuntimeError("POSTGIS_CONN is required when DATA_MODE=postgis.")

# 业务表按环节分域存放的 schema（2026-09-22 起 public 仅存扩展与 PostGIS 系统对象）。
# 顺序即连接级 search_path 顺序；legacy 不在内，访问遗留表需显式限定 legacy.<表名>。
POSTGIS_SCHEMAS = os.getenv(
    "POSTGIS_SCHEMAS",
    "data,knowledge,diagnostic,benchmark,app,negotiation,optimization,public",
)
POSTGIS_SCHEMA_LIST = [s.strip() for s in POSTGIS_SCHEMAS.split(",") if s.strip()]

# ==================== 空间计算配置 ====================
DEFAULT_MODE = os.getenv("DEFAULT_MODE", "walk")  # walk / bike / drive
DEFAULT_MAX_TIME = int(os.getenv("DEFAULT_MAX_TIME", "15"))  # 分钟；基层主实验统一15分钟
POPULATION_RASTER_RESOLUTION = int(os.getenv("POPULATION_RASTER_RESOLUTION", "100"))  # 米

# 2SFCA参数
CATCHMENT_SIZE = int(os.getenv("CATCHMENT_SIZE", "1000"))  # catchment区域大小（米）
DECAY_FUNCTION = os.getenv("DECAY_FUNCTION", "gaussian")  # gaussian / linear / step
ACCESSIBILITY_ENGINE = os.getenv("ACCESSIBILITY_ENGINE", "osmnx")
OSMNX_NETWORK_TYPE = os.getenv("OSMNX_NETWORK_TYPE", DEFAULT_MODE)  # walk / bike / drive
_TRADE_OFF_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_OSMNX_GRAPH_CACHE_DIR_RAW = os.getenv("OSMNX_GRAPH_CACHE_DIR", "cache/osmnx")
# 相对路径统一以 trade_off 包目录为基准，避免从不同工作目录启动时读写到
# workspace/cache/osmnx、trade_off/cache/osmnx 等不同位置。
OSMNX_GRAPH_CACHE_DIR = (
    _OSMNX_GRAPH_CACHE_DIR_RAW
    if os.path.isabs(_OSMNX_GRAPH_CACHE_DIR_RAW)
    else os.path.normpath(os.path.join(_TRADE_OFF_DIR, _OSMNX_GRAPH_CACHE_DIR_RAW))
)
_OSM_PBF_PATH_RAW = os.getenv("OSM_PBF_PATH", "cache/osm/hubei-latest.osm.pbf")
OSM_PBF_PATH = (
    _OSM_PBF_PATH_RAW
    if os.path.isabs(_OSM_PBF_PATH_RAW)
    else os.path.normpath(os.path.join(_TRADE_OFF_DIR, _OSM_PBF_PATH_RAW))
)
OSM_PBF_FALLBACK = os.getenv("OSM_PBF_FALLBACK", "true").lower() == "true"
MAX_NETWORK_CANDIDATE_FACTOR = float(os.getenv("MAX_NETWORK_CANDIDATE_FACTOR", "1.5"))
MIN_FACILITY_SEPARATION_KM = float(os.getenv("MIN_FACILITY_SEPARATION_KM", "0.5"))

# ==================== 协商配置 ====================
MAX_ROUNDS = int(os.getenv("MAX_ROUNDS", "5"))  # 最大协商轮次
EVIDENCE_REQUIRED = os.getenv("EVIDENCE_REQUIRED", "true").lower() == "true"
MIN_CONFIDENCE = float(os.getenv("MIN_CONFIDENCE", "0.6"))  # Agent提案最低置信度
OPTIMIZATION_ITERATIONS = int(os.getenv("OPTIMIZATION_ITERATIONS", "3"))  # 协商-优化迭代次数
NSGA2_MAX_EVALS = int(os.getenv("NSGA2_MAX_EVALS", "500"))  # NSGA-II 最大染色体评估数（smoke 用 60）
OPTIMIZATION_IMPROVEMENT_EPS = float(os.getenv("OPTIMIZATION_IMPROVEMENT_EPS", "0.005"))

# 约束硬边界（不可妥协）
HARD_CONSTRAINTS = {
    "coverage_min": float(os.getenv("COVERAGE_MIN", "0.65")),
    "gini_max": float(os.getenv("GINI_MAX", "0.40")),
    "elderly_coverage_min": float(os.getenv("ELDERLY_COVERAGE_MIN", "0.60")),
}

# ==================== 日志配置 ====================
SAVE_LOG = os.getenv("SAVE_LOG", "true").lower() == "true"
# 日志/可视化输出目录统一以 trade_off 包目录为基准，避免从不同工作目录启动时
# 把协商报告、可视化等产物散落到 medical/logs、medical/visualizations 等位置。
# 所有过程日志/报告统一落在 trade_off/outputs 下（logs / visualizations）。
_LOG_DIR_RAW = os.getenv("LOG_DIR", "outputs/log")
LOG_DIR = (
    _LOG_DIR_RAW
    if os.path.isabs(_LOG_DIR_RAW)
    else os.path.normpath(os.path.join(_TRADE_OFF_DIR, _LOG_DIR_RAW))
)
_VISUALIZATION_DIR_RAW = os.getenv("VISUALIZATION_DIR", "outputs/visualizations")
VISUALIZATION_DIR = (
    _VISUALIZATION_DIR_RAW
    if os.path.isabs(_VISUALIZATION_DIR_RAW)
    else os.path.normpath(os.path.join(_TRADE_OFF_DIR, _VISUALIZATION_DIR_RAW))
)

# 日志详细程度: minimal / normal / verbose
LOG_LEVEL = os.getenv("LOG_LEVEL", "verbose")

# 输出格式
OUTPUT_FORMATS = {
    "json": os.getenv("OUTPUT_JSON", "true").lower() == "true",
    "markdown": os.getenv("OUTPUT_MARKDOWN", "true").lower() == "true",
    "html": os.getenv("OUTPUT_HTML", "true").lower() == "true",
    "geojson": os.getenv("OUTPUT_GEOJSON", "true").lower() == "true",
}

# ==================== Benchmark配置 ====================
BENCHMARK_OUTPUT = os.getenv("BENCHMARK_OUTPUT", "./benchmark_results")
BENCHMARK_PARALLEL = os.getenv("BENCHMARK_PARALLEL", "false").lower() == "true"
BENCHMARK_MAX_WORKERS = int(os.getenv("BENCHMARK_MAX_WORKERS", "4"))
RANDOM_SEED = int(os.getenv("RANDOM_SEED", "42"))

# ==================== 性能配置 ====================
# 缓存设置
USE_CACHE = os.getenv("USE_CACHE", "true").lower() == "true"
CACHE_TTL = int(os.getenv("CACHE_TTL", "3600"))  # 秒

# 超时设置
ENGINE_TIMEOUT = int(os.getenv("ENGINE_TIMEOUT", "30"))  # 空间计算引擎超时（秒）
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "60"))     # LLM调用超时（秒）
NEGOTIATION_TIMEOUT = int(os.getenv("NEGOTIATION_TIMEOUT", "600"))  # 单次协商总超时（秒）
