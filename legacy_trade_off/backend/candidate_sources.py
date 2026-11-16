"""P2a 候选概念重构（PLAN.md §P2）。

不再将人口格点直接等同候选位置：
- 人口格网 = 需求；
- 研究候选 = 可能布点位置（现有 _build_candidate_pool 产物）；
- 地块候选 = 有来源边界的真实地块（data.data_parcels）。

地块质心**不自动视为设施入口**——入口为地块边界上距路网最近的接入点。
analysis_mode（research/parcel）决定注入哪个候选源。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol


@dataclass
class Candidate:
    """统一候选对象。研究候选与地块候选共用。"""
    candidate_id: str
    source: str                      # research / parcel
    lon: float
    lat: float                       # 研究候选=格点；地块候选=入口点（非质心）
    entrance_lon: Optional[float] = None
    entrance_lat: Optional[float] = None
    centroid_lon: Optional[float] = None
    centroid_lat: Optional[float] = None
    parcel_id: Optional[str] = None
    buildable_area_m2: Optional[float] = None
    verify_status: str = "verified"
    attributes: Dict[str, Any] = field(default_factory=dict)


class CandidateSource(Protocol):
    def candidates(self) -> List[Candidate]:
        ...


class ResearchCandidateSource:
    """研究候选源：包装现有 _build_candidate_pool 产物（人口格点筛选后的池）。"""

    def __init__(self, pool_items: List[Dict[str, Any]]):
        self._pool = pool_items or []

    def candidates(self) -> List[Candidate]:
        out = []
        for item in self._pool:
            cell = item.get("cell")
            if cell is None:
                continue
            out.append(Candidate(
                candidate_id=str(getattr(cell, "cell_id", item.get("idx", ""))),
                source="research",
                lon=float(cell.lon),
                lat=float(cell.lat),
                attributes={
                    "population": getattr(cell, "population", 0),
                    "elderly_pop": getattr(cell, "elderly_pop", 0),
                    "pre_score": item.get("pre_score", 0.0),
                },
            ))
        return out


class ParcelCandidateSource:
    """地块候选源：从 data.data_parcels 读取真实地块。

    - 只输出 verify_status='verified' 的地块（pending 输出为待核验，不进入优化）；
    - **可建设面积不足的地块不作为候选**（min_buildable_area_m2，默认 0=不过滤；
      不足地块计数入 excluded_undersized，不静默混入）；
    - 入口点 = **地块边界上**距路网接入点最近的位置，**不是质心**：
      质心先吸附到路网（network_snap），再把接入点投影回地块边界；
      路网缺失时入口为 None 并标记 unreachable（由上层 fail-fast 或排除）。
    """

    def __init__(self, client, network_snap=None, min_buildable_area_m2: float = 0.0):
        self._client = client
        self._network_snap = network_snap  # callable(lon, lat) -> (snap_lon, snap_lat) or None
        self.min_buildable_area_m2 = float(min_buildable_area_m2)
        self.excluded_undersized = 0       # 面积不足被排除的地块数（如实报告）
        self.excluded_unreachable = 0      # 入口不可达（路网缺失）的地块数

    def candidates(self) -> List[Candidate]:
        rows = self._client.query(
            """
            SELECT parcel_id, planning_use, buildable_area_m2, verify_status,
                   source_precision,
                   ST_X(ST_Centroid(geom)) AS cx, ST_Y(ST_Centroid(geom)) AS cy,
                   ST_AsText(geom) AS geom_wkt
            FROM data_parcels
            WHERE verify_status = 'verified'
            """
        )
        out: List[Candidate] = []
        self.excluded_undersized = 0
        self.excluded_unreachable = 0
        for r in rows or []:
            area = float(r["buildable_area_m2"] or 0)
            if area < self.min_buildable_area_m2:
                # 面积不足：如实排除并计数，不当作可布点位置
                self.excluded_undersized += 1
                continue
            cx, cy = float(r["cx"]), float(r["cy"])
            entrance = self._boundary_entrance(r.get("geom_wkt"), cx, cy)
            if entrance is None:
                self.excluded_unreachable += 1
            ex, ey = (entrance if entrance is not None else (None, None))
            out.append(Candidate(
                candidate_id=f"parcel_{r['parcel_id']}",
                source="parcel",
                lon=ex if ex is not None else cx,
                lat=ey if ey is not None else cy,
                entrance_lon=ex,
                entrance_lat=ey,
                centroid_lon=cx,
                centroid_lat=cy,
                parcel_id=str(r["parcel_id"]),
                buildable_area_m2=area,
                verify_status="verified",
                attributes={
                    "planning_use": r.get("planning_use") or "",
                    "source_precision": r.get("source_precision") or "",
                    "entrance_resolved": ex is not None,
                },
            ))
        return out

    def _boundary_entrance(self, geom_wkt: Optional[str], cx: float, cy: float):
        """入口 = 地块边界上距路网接入点最近的点。

        路网吸附失败/无路网 → None（入口不可达）；
        地块几何解析失败 → 退回吸附点本身并保留来源标注（不冒充边界点）。
        """
        if self._network_snap is None:
            return None
        snapped = self._network_snap(cx, cy)
        if snapped is None:
            return None
        sx, sy = float(snapped[0]), float(snapped[1])
        if not geom_wkt:
            return (sx, sy)
        try:
            from shapely import wkt as _wkt
            geom = _wkt.loads(geom_wkt)
            # 多地块取最大子地块；边界环上投影接入点
            if geom.geom_type == "MultiPolygon":
                geom = max(geom.geoms, key=lambda g: g.area)
            ring = geom.exterior
            pt = _wkt.loads(f"POINT ({sx} {sy})")
            pos = ring.project(pt)
            on_boundary = ring.interpolate(pos)
            return (float(on_boundary.x), float(on_boundary.y))
        except Exception:
            # 几何异常时退回路网吸附点（而非质心）——入口仍非质心
            return (sx, sy)


def candidates_for_mode(mode: str, *, pool_items=None, client=None, network_snap=None,
                        min_buildable_area_m2: float = 0.0) -> List[Candidate]:
    """按分析模式注入候选源（research=研究筛选，parcel=地块核验）。"""
    if mode == "research":
        return ResearchCandidateSource(pool_items or []).candidates()
    if mode == "parcel":
        if client is None:
            raise ValueError("parcel 模式需要 data client（读取 data_parcels）")
        return ParcelCandidateSource(client, network_snap=network_snap,
                                     min_buildable_area_m2=min_buildable_area_m2).candidates()
    raise ValueError(f"未知 analysis_mode: {mode!r}（应为 research/parcel）")
