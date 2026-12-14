"""轻量 PostGIS 客户端（自建，替代缺失的 trade_off.data.postgis_client）。

仅提供冻结包实际使用的最小接口面：query / execute / gdf / load_gdf。
search_path 沿用八 schema 约定；连接参数来自 synplan.config.POSTGIS_CONN。
"""
from __future__ import annotations

import re
from typing import Any, Iterable

import geopandas as gpd
import psycopg2
import psycopg2.extras
import pandas as pd

from .. import config


class PostGISClient:
    """psycopg2 薄封装。线程安全性：每次方法调用独立 cursor，连接惰性建立。"""

    def __init__(self, conn_str: str | None = None, schemas: str | None = None):
        self.conn_str = conn_str or config.require_postgis_conn()
        self.schemas = schemas or config.POSTGIS_SCHEMAS
        self._conn: Any = None

    # -- 连接管理 -----------------------------------------------------------

    @property
    def conn(self):
        if self._conn is None or self._conn.closed:
            self._conn = psycopg2.connect(self.conn_str)
            with self._conn.cursor() as cur:
                cur.execute(f"SET search_path TO {self.schemas}")
        return self._conn

    def close(self) -> None:
        if self._conn is not None and not self._conn.closed:
            self._conn.close()

    def __enter__(self) -> "PostGISClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- 查询 ---------------------------------------------------------------

    def query(self, sql: str, params: list | tuple | None = None) -> list[dict]:
        """SELECT → list[dict]（RealDictCursor）；出错自动回滚保持连接可用。"""
        try:
            with self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(sql, params)
                return [dict(row) for row in cur.fetchall()]
        except psycopg2.Error:
            self.conn.rollback()
            raise

    def query_df(self, sql: str, params: list | tuple | None = None) -> pd.DataFrame:
        return pd.DataFrame(self.query(sql, params))

    def query_one(self, sql: str, params: list | tuple | None = None) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, sql: str, params: list | tuple | None = None) -> int:
        """INSERT/UPDATE/DELETE/DDL → 受影响行数；出错自动回滚。"""
        try:
            with self.conn.cursor() as cur:
                cur.execute(sql, params)
                self.conn.commit()
                return cur.rowcount
        except psycopg2.Error:
            self.conn.rollback()
            raise

    def execute_many(self, statements: Iterable[tuple[str, list | tuple | None]]) -> None:
        """多条语句单事务提交（任一失败整体回滚）。"""
        with self.conn.cursor() as cur:
            for sql, params in statements:
                cur.execute(sql, params)
        self.conn.commit()

    # -- 空间 ---------------------------------------------------------------

    def gdf(
        self,
        sql: str,
        params: list | tuple | None = None,
        geom_col: str = "geom",
        crs: str | int = "EPSG:4326",
    ) -> gpd.GeoDataFrame:
        """SELECT（必须含 geom 列）→ GeoDataFrame（psycopg2 返回 hex WKB → shapely 解码）。"""
        import shapely

        df = self.query_df(sql, params)
        if df.empty:
            return gpd.GeoDataFrame(df, geometry=[], crs=crs)
        geometry = shapely.from_wkb(df[geom_col])
        return gpd.GeoDataFrame(df.drop(columns=[geom_col]), geometry=geometry, crs=crs)

    def load_gdf(
        self,
        gdf: gpd.GeoDataFrame,
        table: str,
        schema: str = "data",
        if_exists: str = "append",
    ) -> int:
        """GeoDataFrame 写库（shapely→WKT，psycopg2 批量）。

        建表需调用方先行执行 DDL；本方法只做行写入。
        返回写入行数。
        """
        if gdf.empty:
            return 0
        frames = gdf.copy()
        geom_wkt = frames.geometry.to_wkt()
        frames = frames.drop(columns=[frames.geometry.name])
        frames["geom"] = geom_wkt
        columns = list(frames.columns)
        placeholders = ", ".join(["%s"] * len(columns))
        col_list = ", ".join(f'"{c}"' for c in columns)
        sql = f'INSERT INTO {schema}.{table} ({col_list}) VALUES ({placeholders})'
        rows = [tuple(None if pd.isna(v) else v for v in rec) for rec in frames.itertuples(index=False)]
        with self.conn.cursor() as cur:
            psycopg2.extras.execute_batch(cur, sql, rows)
        self.conn.commit()
        return len(rows)

    # -- 工具 ---------------------------------------------------------------

    def table_exists(self, schema: str, table: str) -> bool:
        row = self.query_one(
            "SELECT to_regclass(%s) AS oid", [f"{schema}.{table}"]
        )
        return bool(row and row.get("oid"))

    def count(self, schema: str, table: str, where: str = "", params: list | None = None) -> int:
        sql = f"SELECT COUNT(*) AS n FROM {schema}.{table}"
        if where:
            sql += f" WHERE {where}"
        row = self.query_one(sql, params)
        return int(row["n"]) if row else 0


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
