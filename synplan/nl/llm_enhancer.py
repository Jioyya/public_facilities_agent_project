"""LLM 语言增强（可选层）：只组织语言，不生成任何数字/阈值/规则引用。

- LLM_PROVIDER=mock（默认）：原样返回模板文本（离线保底，结题演示可复现）
- LLM_PROVIDER=deepseek | zhipu | openai_compat：调用 OpenAI 兼容接口润色措辞；
  任何失败（无 KEY/超时/异常）自动回退模板原文——保证 NL 层永远有确定性输出。
"""
from __future__ import annotations

from .. import config
from .llm_client import COMPAT_PROVIDERS, chat_completion

SYSTEM_PROMPT = (
    "你是公共设施规划报告的文字编辑。只允许重组措辞、调整语序与连接词；"
    "严禁修改、增删任何数字、百分比、规则编号、条款号与指标名。输出中文。"
)


def enhance(text: str, instruction: str = "请将以下诊断/方案说明润色为更通顺的报告语言。") -> str:
    provider = str(getattr(config, "LLM_PROVIDER", "mock")).strip().lower()
    if provider not in COMPAT_PROVIDERS or not text.strip():
        return text
    try:
        return chat_completion(
            f"{instruction}\n\n{text}", SYSTEM_PROMPT, provider,
            base_url=getattr(config, "LLM_BASE_URL", ""),
            model=getattr(config, "LLM_MODEL", ""),
            api_key=getattr(config, "LLM_API_KEY", ""),
        )
    except Exception:  # noqa: BLE001  任何失败回退模板原文（保底）
        return text
