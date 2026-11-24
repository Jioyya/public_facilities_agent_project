"""PostGISClient 线程局部工厂。

PostGISClient 内部单连接非线程安全：FastAPI 请求线程与队列 worker 线程
必须各持独立实例。本模块按线程提供实例（线程结束自动丢弃引用）。
"""
from __future__ import annotations

import threading

from synplan.db.postgis_client import PostGISClient

_local = threading.local()


def get_client() -> PostGISClient:
    """当前线程的共享 client（每线程首次调用时建立连接）。"""
    client = getattr(_local, "client", None)
    if client is None:
        client = PostGISClient()
        _local.client = client
    return client


def new_client() -> PostGISClient:
    """显式新建独立实例（worker 线程等需要长生命周期连接的场景）。"""
    return PostGISClient()
