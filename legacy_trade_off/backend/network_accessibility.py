"""
OSMnx-backed network accessibility calculations.

The implementation caches OSMnx graphs on disk and computes population-facility
distances in batches by running one cutoff Dijkstra search per facility.
"""
from __future__ import annotations

import hashlib
import math
import os
from collections import OrderedDict
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

from shapely.geometry import shape
from shapely.ops import unary_union

from trade_off.legacy_four_agent.backend.spatial_metrics import GiniCalculator
from trade_off.legacy_four_agent.shared.common.config import (
    CATCHMENT_SIZE,
    DECAY_FUNCTION,
    DEFAULT_MAX_TIME,
    DEFAULT_MODE,
    MAX_NETWORK_CANDIDATE_FACTOR,
    OSMNX_GRAPH_CACHE_DIR,
    OSMNX_NETWORK_TYPE,
    OSM_PBF_FALLBACK,
    OSM_PBF_PATH,
)
from trade_off.legacy_four_agent.shared.common.core_types import Metrics
from trade_off.data.postgis_client import BoundaryData, FacilityData, PopulationData


SPEED_KMH = {"walk": 5.0, "bike": 15.0, "drive": 30.0}
BOUNDARY_BUFFER_M = 1250
GRAPH_CACHE_VERSION = "cross_boundary_b1250_v1"


@dataclass
class FacilityReach:
    facility: FacilityData
    pop_distances_m: Dict[int, float]


class NetworkAccessibilityEngine:
    """Cached OSMnx graph loader and batch E2SFCA calculator."""

    def __init__(self, cache_dir: str = OSMNX_GRAPH_CACHE_DIR, show_progress: bool = False):
        self.cache_dir = cache_dir
        self.show_progress = show_progress
        self._graphs = OrderedDict()  # 优化4: LRU缓存，最多3个街道网络图
        self._node_cache = OrderedDict()  # 优化5: LRU缓存，最多200个
        self._length_cache = OrderedDict()  # 优化5: LRU缓存，最多200个
        os.makedirs(cache_dir, exist_ok=True)

    def calculate_metrics(
        self,
        boundary: BoundaryData,
        facilities: List[FacilityData],
        population: List[PopulationData],
        max_time: int = DEFAULT_MAX_TIME,
        mode: str = DEFAULT_MODE,
    ) -> Metrics:
        if not facilities or not population:
            raise ValueError("facilities and population are required")

        graph = self._load_graph(boundary, mode)
        max_dist_m = self._max_distance_m(max_time, mode)
        reaches = self._facility_reaches(graph, facilities, population, max_dist_m)

        supply_ratios = {}
        for reach in reaches:
            demand = 0.0
            for pop_idx, dist_m in reach.pop_distances_m.items():
                cell = population[pop_idx]
                demand += cell.population * self._distance_decay(dist_m, max_dist_m)
            # facility.capacity 现为“类型机会权重”（主四类=1.0，辅助四类=0.5），不再表示床位容量
            supply_ratios[reach.facility.facility_id] = reach.facility.capacity / max(demand, 1.0)

        accessibility_values = [0.0 for _ in population]
        covered_pop = 0
        total_pop = 0
        elderly_covered = 0
        elderly_total = 0
        weighted_travel_minutes = 0.0

        nearest_time_by_cell = [None for _ in population]
        for reach in reaches:
            ratio = supply_ratios.get(reach.facility.facility_id, 0.0)
            for pop_idx, dist_m in reach.pop_distances_m.items():
                decay = self._distance_decay(dist_m, max_dist_m)
                accessibility_values[pop_idx] += ratio * decay
                travel_min = self._travel_minutes(dist_m, mode)
                current = nearest_time_by_cell[pop_idx]
                if current is None or travel_min < current:
                    nearest_time_by_cell[pop_idx] = travel_min

        for idx, cell in enumerate(population):
            total_pop += cell.population
            elderly_total += cell.elderly_pop
            if accessibility_values[idx] > 0:
                covered_pop += cell.population
                elderly_covered += cell.elderly_pop
                weighted_travel_minutes += (nearest_time_by_cell[idx] or max_time) * cell.population
            else:
                weighted_travel_minutes += max_time * cell.population

        coverage = covered_pop / total_pop if total_pop else 0.0
        elderly_coverage = elderly_covered / elderly_total if elderly_total else 0.0
        avg_travel_time = weighted_travel_minutes / total_pop if total_pop else 0.0
        accessibility_gini = GiniCalculator.compute(
            [max(float(value), 0.0) for value in accessibility_values],
            [max(float(cell.population), 0.0) for cell in population],
        )
        travel_time_gini = GiniCalculator.compute(
            [
                float(nearest_time_by_cell[index])
                if nearest_time_by_cell[index] is not None
                else float(max_time)
                for index in range(len(population))
            ],
            [max(float(cell.population), 0.0) for cell in population],
        )
        return Metrics(
            coverage=coverage,
            gini=accessibility_gini,
            accessibility_gini=accessibility_gini,
            travel_time_gini=travel_time_gini,
            elderly_coverage=elderly_coverage,
            avg_travel_time=avg_travel_time,
        )

    def cell_accessibility(
        self,
        boundary: BoundaryData,
        facilities: List[FacilityData],
        population: List[PopulationData],
        max_time: int = DEFAULT_MAX_TIME,
        mode: str = DEFAULT_MODE,
    ) -> Dict[str, float]:
        graph = self._load_graph(boundary, mode)
        max_dist_m = self._max_distance_m(max_time, mode)
        reaches = self._facility_reaches(graph, facilities, population, max_dist_m)
        values = {cell.cell_id: 0.0 for cell in population}

        supply_ratios = {}
        for reach in reaches:
            demand = 0.0
            for pop_idx, dist_m in reach.pop_distances_m.items():
                demand += population[pop_idx].population * self._distance_decay(dist_m, max_dist_m)
            supply_ratios[reach.facility.facility_id] = reach.facility.capacity / max(demand, 1.0)

        for reach in reaches:
            ratio = supply_ratios.get(reach.facility.facility_id, 0.0)
            for pop_idx, dist_m in reach.pop_distances_m.items():
                cell = population[pop_idx]
                values[cell.cell_id] += ratio * self._distance_decay(dist_m, max_dist_m)
        return values

    def min_distances_to_facilities_km(
        self,
        boundary: BoundaryData,
        facilities: List[FacilityData],
        population: List[PopulationData],
        max_time: int = DEFAULT_MAX_TIME,
        mode: str = DEFAULT_MODE,
    ) -> Dict[str, float]:
        graph = self._load_graph(boundary, mode)
        max_dist_m = self._max_distance_m(max_time, mode) * MAX_NETWORK_CANDIDATE_FACTOR
        reaches = self._facility_reaches(graph, facilities, population, max_dist_m)
        distances = {cell.cell_id: float("inf") for cell in population}
        for reach in reaches:
            for pop_idx, dist_m in reach.pop_distances_m.items():
                cell_id = population[pop_idx].cell_id
                distances[cell_id] = min(distances[cell_id], dist_m / 1000.0)
        fallback_km = max_dist_m / 1000.0
        return {cell_id: (fallback_km if value == float("inf") else value) for cell_id, value in distances.items()}

    def separated(
        self,
        boundary: BoundaryData,
        site: FacilityData,
        selected: List[FacilityData],
        min_separation_km: float,
        mode: str = DEFAULT_MODE,
    ) -> bool:
        if not selected:
            return True
        graph = self._load_graph(boundary, mode)
        site_node = self._nearest_nodes(graph, [(site.lon, site.lat)])[0]
        selected_nodes = self._nearest_nodes(graph, [(item.lon, item.lat) for item in selected])
        lengths = self._single_source_lengths(graph, site_node, min_separation_km * 1000.0)
        return all(lengths.get(node, float("inf")) >= min_separation_km * 1000.0 for node in selected_nodes)

    def _facility_reaches(
        self,
        graph,
        facilities: List[FacilityData],
        population: List[PopulationData],
        cutoff_m: float,
    ) -> List[FacilityReach]:
        pop_points = [(cell.lon, cell.lat) for cell in population]
        fac_points = [(facility.lon, facility.lat) for facility in facilities]
        pop_nodes, pop_snap_dists = self._nearest_nodes_with_dist(graph, pop_points)
        fac_nodes, fac_snap_dists = self._nearest_nodes_with_dist(graph, fac_points)

        pop_indices_by_node = defaultdict(list)
        for idx, node in enumerate(pop_nodes):
            pop_indices_by_node[node].append(idx)

        reaches = []
        for fi, (facility, node) in enumerate(zip(facilities, fac_nodes)):
            fac_snap = fac_snap_dists[fi] if fi < len(fac_snap_dists) else 0.0
            # 路网截止值需扣除设施端接驳距离，避免漏算
            network_cutoff = max(cutoff_m - fac_snap, 0.0)
            lengths = self._single_source_lengths(graph, node, network_cutoff)
            pop_distances = {}
            for pop_node, dist_m in lengths.items():
                for pop_idx in pop_indices_by_node.get(pop_node, []):
                    pop_snap = pop_snap_dists[pop_idx] if pop_idx < len(pop_snap_dists) else 0.0
                    total_dist = fac_snap + dist_m + pop_snap
                    if total_dist <= cutoff_m:
                        pop_distances[pop_idx] = min(pop_distances.get(pop_idx, float("inf")), total_dist)
            reaches.append(FacilityReach(facility=facility, pop_distances_m=pop_distances))
        return reaches

    def _load_graph(self, boundary: BoundaryData, mode: str):
        mode = self._network_type(mode)
        key = self._graph_key(boundary, mode)
        if key in self._graphs:
            # LRU: 移到末尾表示最近使用
            self._graphs.move_to_end(key)
            return self._graphs[key]

        ox = self._import_osmnx()
        if self.show_progress:
            # OSMnx 会输出 Overpass 等待、请求、429/504 重试等细节，便于判断
            # 下载是在服务端排队、执行查询，还是已经返回并开始构图。
            ox.settings.log_console = True
        cache_path = os.path.join(self.cache_dir, f"{key}.graphml")
        if os.path.exists(cache_path):
            graph = ox.load_graphml(cache_path)
            self._graphs[key] = graph
            # LRU: 超过3个时删除最旧的网络图
            if len(self._graphs) > 2:  # 内存优化: 3->2
                oldest_key = next(iter(self._graphs))
                del self._graphs[oldest_key]
            return graph

        geom = shape(boundary.geometry)
        polygon = unary_union([geom])
        network_polygon = self._buffer_polygon_m(polygon, BOUNDARY_BUFFER_M)
        if OSM_PBF_FALLBACK and os.path.exists(OSM_PBF_PATH):
            if self.show_progress:
                print(
                    f"    [本地PBF] {boundary.district_name} GraphML 未命中，"
                    f"从 {os.path.basename(OSM_PBF_PATH)} 提取步行路网",
                    flush=True,
                )
            try:
                graph = self._graph_from_local_pbf(network_polygon, mode)
                graph = ox.project_graph(graph)
                ox.save_graphml(graph, cache_path)
                self._graphs[key] = graph
                # LRU: 超过3个时删除最旧的网络图
                if len(self._graphs) > 2:  # 内存优化: 3->2
                    oldest_key = next(iter(self._graphs))
                    del self._graphs[oldest_key]
                if self.show_progress:
                    print(
                        f"    [本地PBF] {boundary.district_name} 完成："
                        f"{len(graph.nodes):,} 节点 / {len(graph.edges):,} 边，已写入 GraphML",
                        flush=True,
                    )
                return graph
            except Exception as pbf_exc:  # noqa: BLE001
                if self.show_progress:
                    print(
                        f"    [本地PBF] {boundary.district_name} 提取失败：{pbf_exc}；"
                        "降级到 Overpass",
                        flush=True,
                    )

        # 带退避重试的 overpass 下载：overpass 公共实例对连续请求限流，
        # 失败后按指数退避等待重试（15s/30s/60s），短暂限流时自动恢复而不断档。
        # 成功请求之间强制 1s 间隔，降低触发 IP 级限流的概率。
        import time as _time

        graph = None
        last_exc = None
        for _attempt in range(4):
            try:
                if self.show_progress:
                    print(
                        f"    [路网下载] {boundary.district_name} "
                        f"尝试 {_attempt + 1}/4",
                        flush=True,
                    )
                graph = ox.graph_from_polygon(
                    network_polygon,
                    network_type=mode,
                    simplify=True,
                    retain_all=False,
                )
                break
            except Exception as _exc:  # noqa: BLE001
                last_exc = _exc
                if _attempt < 3:
                    wait_seconds = 15 * (_attempt + 1)
                    if self.show_progress:
                        print(
                            f"    [路网下载] {boundary.district_name} 失败: {_exc}; "
                            f"{wait_seconds}s 后重试",
                            flush=True,
                        )
                    _time.sleep(wait_seconds)
        if graph is None:
            raise last_exc
        _time.sleep(1.0)
        graph = ox.project_graph(graph)
        ox.save_graphml(graph, cache_path)
        self._graphs[key] = graph
        # LRU: 超过3个时删除最旧的网络图
        if len(self._graphs) > 2:  # 内存优化: 3->2
            oldest_key = next(iter(self._graphs))
            del self._graphs[oldest_key]
        return graph

    @staticmethod
    def _buffer_polygon_m(polygon, distance_m: float):
        """Buffer a WGS84 boundary in a local metric CRS."""
        import geopandas as gpd

        polygon_gs = gpd.GeoSeries([polygon], crs="EPSG:4326")
        projected = polygon_gs.to_crs(polygon_gs.estimate_utm_crs())
        return projected.buffer(distance_m).to_crs("EPSG:4326").iloc[0]

    def _graph_from_local_pbf(self, buffered_polygon, mode: str):
        """Extract the already-buffered local network without Overpass."""
        import networkx as nx
        import osmnx as ox
        import pyogrio
        from shapely.geometry import LineString

        lines = pyogrio.read_dataframe(
            OSM_PBF_PATH,
            layer="lines",
            bbox=buffered_polygon.bounds,
            columns=["osm_id", "name", "highway", "other_tags"],
        )
        if lines.empty:
            raise ValueError("PBF 中未找到边界附近的线要素")

        lines = lines[lines["highway"].notna()].copy()
        excluded = {
            "abandoned", "bus_guideway", "construction", "motor", "no",
            "planned", "platform", "proposed", "raceway", "razed",
            "rest_area", "services",
        }
        if mode == "walk":
            excluded.add("cycleway")
        lines = lines[~lines["highway"].astype(str).isin(excluded)]
        tags = lines["other_tags"].fillna("").astype(str)
        blocked = tags.str.contains('"access"=>"private"', regex=False)
        if mode == "walk":
            blocked |= tags.str.contains('"foot"=>"no"', regex=False)
        lines = lines[~blocked].copy()
        # OGR 的 bbox 筛选返回与 bbox 相交的完整 OSM way；再次按缓冲多边形
        # 裁剪，避免一条长道路把街道之外的大量节点带入局部图。
        lines["geometry"] = lines.geometry.intersection(buffered_polygon)
        lines = lines[~lines.geometry.is_empty].dropna(subset=["geometry"]).copy()
        if lines.empty:
            raise ValueError("PBF 中没有符合通行条件的道路")

        graph = nx.MultiDiGraph()
        graph.graph.update(crs="EPSG:4326", simplified=False, source=str(OSM_PBF_PATH))
        node_ids = {}

        def node_id(coord):
            key = (round(float(coord[0]), 7), round(float(coord[1]), 7))
            if key not in node_ids:
                node_ids[key] = len(node_ids) + 1
                graph.add_node(node_ids[key], x=key[0], y=key[1])
            return node_ids[key]

        for row in lines.itertuples(index=False):
            geometry = row.geometry
            if geometry is None or geometry.is_empty:
                continue
            geometries = geometry.geoms if geometry.geom_type == "MultiLineString" else [geometry]
            for part in geometries:
                coords = list(part.coords)
                for start, end in zip(coords, coords[1:]):
                    if start[:2] == end[:2]:
                        continue
                    u, v = node_id(start), node_id(end)
                    length = self._great_circle_m(start[1], start[0], end[1], end[0])
                    attrs = {
                        "osmid": str(row.osm_id),
                        "name": "" if row.name is None else str(row.name),
                        "highway": str(row.highway),
                        "length": length,
                        "geometry": LineString([start[:2], end[:2]]),
                    }
                    graph.add_edge(u, v, **attrs)
                    # 步行网络按 OSMnx 的约定视作双向网络。
                    if mode == "walk":
                        reverse = dict(attrs)
                        reverse["geometry"] = LineString([end[:2], start[:2]])
                        graph.add_edge(v, u, **reverse)

        if not graph.nodes or not graph.edges:
            raise ValueError("PBF 道路要素未能构成有效路网")
        largest_nodes = max(nx.weakly_connected_components(graph), key=len)
        graph = graph.subgraph(largest_nodes).copy()
        return ox.simplification.simplify_graph(graph)

    @staticmethod
    def _great_circle_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lambda = math.radians(lon2 - lon1)
        a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
        return 2 * 6_371_009 * math.asin(min(1.0, math.sqrt(a)))

    def _nearest_nodes(self, graph, lon_lat_points: List[Tuple[float, float]]) -> List[int]:
        if not lon_lat_points:
            return []
        key = (id(graph), tuple((round(lon, 7), round(lat, 7)) for lon, lat in lon_lat_points))
        if key in self._node_cache:
            self._node_cache.move_to_end(key)
            return self._node_cache[key]

        ox = self._import_osmnx()
        xs, ys = self._project_points(graph, lon_lat_points)
        nodes = ox.distance.nearest_nodes(graph, X=xs, Y=ys)
        if not isinstance(nodes, list):
            nodes = list(nodes)
        self._node_cache[key] = nodes
        if len(self._node_cache) > 100:  # 内存优化: 200->100
            oldest_key = next(iter(self._node_cache))
            del self._node_cache[oldest_key]
        return nodes

    def _nearest_nodes_with_dist(self, graph, lon_lat_points: List[Tuple[float, float]]):
        """返回 (节点列表, 接驳距离列表[米])。投影坐标下用欧氏距离。"""
        if not lon_lat_points:
            return [], []
        ox = self._import_osmnx()
        xs, ys = self._project_points(graph, lon_lat_points)
        result = ox.distance.nearest_nodes(graph, X=xs, Y=ys, return_dist=True)
        nodes, dists = result[0], result[1]
        if not isinstance(nodes, list):
            nodes = list(nodes)
        if not isinstance(dists, list):
            dists = list(dists)
        return nodes, [float(d) for d in dists]

    def _project_points(self, graph, lon_lat_points: List[Tuple[float, float]]) -> Tuple[List[float], List[float]]:
        crs = graph.graph.get("crs")
        if not crs:
            return [lon for lon, _ in lon_lat_points], [lat for _, lat in lon_lat_points]
        from pyproj import Transformer

        transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        xs, ys = transformer.transform(
            [lon for lon, _ in lon_lat_points],
            [lat for _, lat in lon_lat_points],
        )
        return list(xs), list(ys)

    def _single_source_lengths(self, graph, node: int, cutoff_m: float) -> Dict[int, float]:
        import networkx as nx

        key = (id(graph), node, round(cutoff_m, 3))
        if key in self._length_cache:
            self._length_cache.move_to_end(key)
        if key not in self._length_cache:
            self._length_cache[key] = nx.single_source_dijkstra_path_length(
                graph, node, cutoff=cutoff_m, weight="length"
            )
        if len(self._length_cache) > 60:  # 内存优化: 200->60
            oldest_key = next(iter(self._length_cache))
            del self._length_cache[oldest_key]
        return self._length_cache[key]

    def _graph_key(self, boundary: BoundaryData, mode: str) -> str:
        geom_hash = hashlib.sha1(str(boundary.geometry).encode("utf-8")).hexdigest()[:12]
        return (
            f"{boundary.district_name}_{mode}_{GRAPH_CACHE_VERSION}_{geom_hash}"
        ).replace(os.sep, "_")

    def _network_type(self, mode: str) -> str:
        if OSMNX_NETWORK_TYPE in {"walk", "bike", "drive"}:
            return OSMNX_NETWORK_TYPE
        return mode if mode in {"walk", "bike", "drive"} else "walk"

    def _max_distance_m(self, max_time: int, mode: str) -> float:
        speed = SPEED_KMH.get(mode, SPEED_KMH.get(DEFAULT_MODE, 5.0))
        time_dist_m = speed * (max_time / 60.0) * 1000.0
        # 服务半径由步行时间决定（5km/h×15min=1250m）；catchment 仅作下限保护。
        # P3：下限经统一参数解析层同步（SpatialEngine.resolve_spatial_params 写入
        # catchment_floor_m；未解析时退回 env 的 CATCHMENT_SIZE，数值默认不变）
        floor = float(getattr(self, "catchment_floor_m", CATCHMENT_SIZE))
        return max(time_dist_m, floor)

    def _travel_minutes(self, dist_m: float, mode: str) -> float:
        speed = SPEED_KMH.get(mode, SPEED_KMH.get(DEFAULT_MODE, 5.0))
        return dist_m / (speed * 1000.0 / 60.0)

    def _distance_decay(self, dist_m: float, max_dist_m: float) -> float:
        if max_dist_m <= 0:
            return 0.0
        ratio = min(max(dist_m / max_dist_m, 0.0), 1.0)
        if DECAY_FUNCTION == "linear":
            return max(0.0, 1.0 - ratio)
        if DECAY_FUNCTION == "step":
            if ratio <= 1 / 3:
                return 1.0
            if ratio <= 2 / 3:
                return 0.68
            return 0.22
        import math

        return math.exp(-2.0 * ratio * ratio)

    @staticmethod
    def _import_osmnx():
        try:
            import osmnx as ox
        except ImportError as exc:
            raise RuntimeError(
                "OSMnx is required for network accessibility. Install dependencies with "
                "`pip install -r trade_off/requirements.txt`."
            ) from exc
        # ---- 网络兼容补丁（国内网络环境）----
        # 1) 禁用 DoH：OSMnx DNS 解析失败时 fallback 到 Google 8.8.8.8（被墙），会卡死
        try:
            ox.settings.doh_url_template = None
        except Exception:
            pass
        # 2) 禁用 DNS socket hack：OSMnx 用 gethostbyname 强制 IPv4（162.55.144.139 不可达，
        #    本机仅 IPv6 可达 overpass-api.de），禁用后走系统 getaddrinfo(IPv6) 正常下载
        try:
            import osmnx._http as ox_http
            ox_http._config_dns = lambda url: None
        except Exception:
            pass
        # 3) 缩短请求超时（默认 180s：overpass 限流时会长时间卡死空转），
        #    并控制 overpass 服务器端执行超时，避免单请求长期占用
        try:
            ox.settings.requests_timeout = 45
        except Exception:
            pass
        try:
            ox.settings.overpass_settings = "[out:json][timeout:60]"
        except Exception:
            pass
        return ox
