"""OpenAI 兼容 Chat 客户端（deepseek / zhipu(智谱) / openai_compat 通用）。

两家 API 均为 `{base}/chat/completions` + Bearer 鉴权：
- deepseek:  https://api.deepseek.com/v1        （model: deepseek-chat）
- zhipu:     https://open.bigmodel.cn/api/paas/v4（model: glm-4.6 / glm-4-flash 等）

可复现性契约不变：调用方任何失败（无 KEY/超时/异常）自行回退确定性路径；
本模块只做纯 HTTP 封装，不写状态。
"""
from __future__ import annotations

import json
import urllib.request

COMPAT_PROVIDERS = {"deepseek", "zhipu", "glm", "openai_compat"}

_DEFAULT_BASE = {
    "deepseek": "https://api.deepseek.com/v1",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
    "glm": "https://open.bigmodel.cn/api/paas/v4",
    "openai_compat": "",
}
_DEFAULT_MODEL = {
    "deepseek": "deepseek-chat",
    "zhipu": "glm-4.6",
    "glm": "glm-4.6",
    "openai_compat": "",
}


def chat_completion(user: str, system: str, provider: str, *,
                    base_url: str = "", model: str = "", api_key: str = "",
                    temperature: float = 0.2, json_mode: bool = False,
                    timeout: int = 90) -> str:
    """单轮补全；失败抛异常（调用方回退）。json_mode=True 请求 JSON 输出。"""
    provider = provider.strip().lower()
    base = (base_url or _DEFAULT_BASE.get(provider, "")).rstrip("/")
    if not base:
        raise RuntimeError(f"provider `{provider}` 缺少 base_url")
    model = model or _DEFAULT_MODEL.get(provider, "")
    if not model:
        raise RuntimeError(f"provider `{provider}` 缺少 model")
    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def chat_tool_turn(messages: list[dict], tools: list[dict], provider: str, *,
                   base_url: str = "", model: str = "", api_key: str = "",
                   timeout: int = 90) -> dict:
    """OpenAI 兼容原生 tools/function calling 单轮响应；消息由调用方维护。"""
    provider = provider.strip().lower()
    base = (base_url or _DEFAULT_BASE.get(provider, "")).rstrip("/")
    model = model or _DEFAULT_MODEL.get(provider, "")
    if not base or not model:
        raise RuntimeError(f"provider `{provider}` 缺少 base_url 或 model")
    payload = {"model": model, "messages": messages, "temperature": 0.2,
               "tools": tools, "tool_choice": "auto"}
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    message = data["choices"][0]["message"]
    if not isinstance(message, dict):
        raise ValueError("模型返回了无效 message")
    return message
