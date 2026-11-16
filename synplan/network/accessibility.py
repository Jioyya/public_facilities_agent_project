"""路网可达性引擎（薄拷贝 backend/network_accessibility.py，逐口径照抄 + import 替换）。

- 每街道边界外扩 1250m 提取步行路网（本地 PBF 优先，Overpass 退避兜底），GraphML 磁盘缓存
- 批量 E2SFCA：逐设施单源 Dijkstra 截止搜索 + 高斯衰减 exp(-2r²) + 容量权重 1.0
- 基尼：Mussard 人口加权（kernels.weighted_gini，与冻结包 GiniCalculator 逐比特等价）
"""
from __future__ import annotations

import hashlib
import math
import os
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .. import config
from ..metrics.kernels import weighted_gini

SPEED_KMH = {"walk": 5.0, "bike": 15.0, "drive": 30.0}


@dataclass
class NetFacility:
    facility_id: str
    name: str = ""
    lon: float = 0.0
    lat: float = 0.0
    capacity: float = 1.0          # 类型机会权重：主四类固定 1.0（冻结包口径）


@dataclass
class NetDemandCell:
    cell_id: str
    lon: float
    lat: float
    population: float
    elderly_pop: float = 0.0
    child_pop: float = 0.0


@dataclass
class NetMetrics:
    coverage: float = 0.0
    elderly_coverage: float = 0.0
    avg_travel_time: float = 0.0
    accessibility_gini: float = 0.0
    travel_time_gini: float = 0.0


@dataclass
class FacilityReach:
    facility: NetFacility
    pop_distances_m: dict[int, float] = field(default_factory=dict)


class NetworkAccessibilityEngine:
    """带 GraphML 缓存的路网 E2SFCA 计算器（冻结包语义，LRU 内存控制）。"""

    def __init__(self, cache_dir: str | None = None, show_progress: bool = False):
        self.cache_dir = cache_dir or str(config.GRAPH_CACHE_DIR)
        self.show_progress = show_progress
        self._graphs: OrderedDict[str, Any] = OrderedDict()
        self._node_cache: OrderedDict[tuple, Any] = OrderedDict()
        self._length_cache: OrderedDict[tuple, Any] = OrderedDict()
        os.makedirs(self.cache_dir, exist_ok=True)

    # -- 对外计算 -----------------------------------------------------------

    def calculate_metrics(
        self,
        street_name: str,
        boundary_geom,
        facilities: list[NetFacility],
        population: list[NetDemandCell],
        max_time: int = config.DEFAULT_MAX_TIME_MIN,
        mode: str = config.NETWORK_TYPE,
    ) -> NetMetrics:
        if not facilities or not population:
            return NetMetrics()

        graph = self._load_graph(street_name, boundary_geom, mode)
        max_dist_m = self._max_distance_m(max_time, mode)
        reaches = self._facility_reaches(graph, facilities, population, max_dist_m)

        supply_ratios: dict[str, float] = {}
        for reach in reaches:
            demand = 0.0
            for pop_idx, dist_m in reach.pop_distances_m.items():
                demand += population[pop_idx].population * self._distance_decay(dist_m, max_dist_m)
            supply_ratios[reach.facility.facility_id] = reach.facility.capacity / max(demand, 1.0)

        accessibility_values = [0.0] * len(population)
        nearest_time_by_cell: list[float | None] = [None] * len(population)
        for reach in reaches:
            ratio = supply_ratios.get(reach.facility.facility_id, 0.0)
            for pop_idx, dist_m in reach.pop_distances_m.items():
                decay = self._distance_decay(dist_m, max_dist_m)
                accessibility_values[pop_idx] += ratio * decay
                travel_min = self._travel_minutes(dist_m, mode)
                cur = nearest_time_by_cell[pop_idx]
                if cur is None or travel_min < cur:
                    nearest_time_by_cell[pop_idx] = travel_min

        total_pop = 0.0
        covered_pop = 0.0
        elderly_total = 0.0
        elderly_covered = 0.0
        weighted_travel = 0.0
        for idx, cell in enumerate(population):
            total_pop += cell.population
            elderly_total += cell.elderly_pop
            if accessibility_values[idx] > 0:
                covered_pop += cell.population
                elderly_covered += cell.elderly_pop
                weighted_travel += (nearest_time_by_cell[idx] or max_time) * cell.population
            else:
                weighted_travel += max_time * cell.population

        coverage = covered_pop / total_pop if total_pop else 0.0
        elderly_coverage = elderly_covered / elderly_total if elderly_total else 0.0
        avg_travel = weighted_travel / total_pop if total_pop else 0.0
        gini = weighted_gini(
            np.array([max(v, 0.0) for v in accessibility_values]),
            np.array([max(c.population, 0.0) for c in population]),
        )
        tt_gini = weighted_gini(
            np.array([t if t is not None else float(max_time) for t in nearest_time_by_cell]),
            np.array([max(c.population, 0.0) for c in population]),
        )
        return NetMetrics(
            coverage=coverage, elderly_coverage=elderly_coverage, avg_travel_time=avg_travel,
            accessibility_gini=gini, travel_time_gini=tt_gini,
        )

    def min_distances_km(
        self,
        street_name: str,
        boundary_geom,
        facilities: list[NetFacility],
        population: list[NetDemandCell],
        max_time: int = config.DEFAULT_MAX_TIME_MIN,
        mode: str = config.NETWORK_TYPE,
    ) -> dict[str, float]:
        """逐需求单元到最近设施的路网最小距离（km；不可达记放宽截止 km）。"""
        graph = self._load_graph(street_name, boundary_geom, mode)
        max_dist_m = self._max_distance_m(max_time, mode) * config.MAX_NETWORK_CANDIDATE_FACTOR
        reaches = self._facility_reaches(graph, facilities, population, max_dist_m)
        distances = {c.cell_id: float("inf") for c in population}
        for reach in reaches:
            for pop_idx, dist_m in reach.pop_distances_m.items():
                cid = population[pop_idx].cell_id
                distances[cid] = min(distances[cid], dist_m / 1000.0)
        fallback = max_dist_m / 1000.0
        return {cid: (fallback if v == float("inf") else v) for cid, v in distances.items()}

    def distance_matrix_m(
        self,
        street_name: str,
        boundary_geom,
        demand_lon: np.ndarray,
        demand_lat: np.ndarray,
        fac_lon: np.ndarray,
        fac_lat: np.ndarray,
        max_time: int = config.DEFAULT_MAX_TIME_MIN,
        mode: str = config.NETWORK_TYPE,
        cutoff_factor: float = 1.0,
    ) -> np.ndarray:
        """(n_demand, n_fac) 路网距离矩阵（米，含设施/需求两侧 snap 接驳）。

        超截止（max_time × 速度 × cutoff_factor）记 np.inf——下游 evaluate /
        distance_decay 均为 inf-aware（inf > catchment 即判未覆盖、衰减为 0）。
        复用 _load_graph/_nearest_nodes_with_dist/_single_source_lengths 原语；
        与 _facility_reaches 同一 Dijkstra 语义（逐设施单源、逐需求 snap 补接驳），
        仅输出形态不同（矩阵 vs 逐设施数）。
        """
        n_demand, n_fac = len(demand_lon), len(fac_lon)
        if n_demand == 0 or n_fac == 0:
            return np.full((max(n_demand, 0), max(n_fac, 0)), np.inf)

        graph = self._load_graph(street_name, boundary_geom, mode)
        cutoff_m = self._max_distance_m(max_time, mode) * float(cutoff_factor)

        pop_nodes, pop_snap = self._nearest_nodes_with_dist(
            graph, list(zip(demand_lon, demand_lat)))
        fac_nodes, fac_snap = self._nearest_nodes_with_dist(
            graph, list(zip(fac_lon, fac_lat)))

        pop_indices_by_node: dict[int, list[int]] = defaultdict(list)
        for idx, node in enumerate(pop_nodes):
            pop_indices_by_node[node].append(idx)

        matrix = np.full((n_demand, n_fac), np.inf)
        for fi, node in enumerate(fac_nodes):
            fs = fac_snap[fi] if fi < len(fac_snap) else 0.0
            lengths = self._single_source_lengths(graph, node, max(cutoff_m - fs, 0.0))
            for pop_node, dist_m in lengths.items():
                for pi in pop_indices_by_node.get(pop_node, ()):
                    ps = pop_snap[pi] if pi < len(pop_snap) else 0.0
                    total = fs + dist_m + ps
                    if total <= cutoff_m:
                        matrix[pi, fi] = min(matrix[pi, fi], total)
        return matrix

    # -- 内部（冻结包语义照抄） ----------------------------------------------

    def _facility_reaches(
        self, graph, facilities: list[NetFacility], population: list[NetDemandCell], cutoff_m: float
    ) -> list[FacilityReach]:
        pop_points = [(c.lon, c.lat) for c in population]
        fac_points = [(f.lon, f.lat) for f in facilities]
        pop_nodes, pop_snap = self._nearest_nodes_with_dist(graph, pop_points)
        fac_nodes, fac_snap = self._nearest_nodes_with_dist(graph, fac_points)

        pop_indices_by_node: dict[int, list[int]] = defaultdict(list)
        for idx, node in enumerate(pop_nodes):
            pop_indices_by_node[node].append(idx)

        reaches = []
        for fi, (facility, node) in enumerate(zip(facilities, fac_nodes)):
            fs = fac_snap[fi] if fi < len(fac_snap) else 0.0
            network_cutoff = max(cutoff_m - fs, 0.0)
            lengths = self._single_source_lengths(graph, node, network_cutoff)
            pop_distances: dict[int, float] = {}
            for pop_node, dist_m in lengths.items():
                for pop_idx in pop_indices_by_node.get(pop_node, []):
                    ps = pop_snap[pop_idx] if pop_idx < len(pop_snap) else 0.0
                    total = fs + dist_m + ps
                    if total <= cutoff_m:
                        pop_distances[pop_idx] = min(pop_distances.get(pop_idx, float("inf")), total)
            reaches.append(FacilityReach(facility=facility, pop_distances_m=pop_distances))
        return reaches

    def _load_graph(self, street_name: str, boundary_geom, mode: str):
        # psycopg2 返回 WKB hex（str/bytes/memoryview）→ shapely 解码，调用方无需预处理
        if isinstance(boundary_geom, (str, bytes, memoryview)):
            import shapely

            boundary_geom = shapely.from_wkb(boundary_geom)
        mode = self._network_type(mode)
        key = self._graph_key(street_name, boundary_geom, mode)
        if key in self._graphs:
            self._graphs.move_to_end(key)
            return self._graphs[key]

        ox = self._import_osmnx()
        if self.show_progress:
            ox.settings.log_console = True
        cache_path = os.path.join(self.cache_dir, f"{key}.graphml")
        if os.path.exists(cache_path):
            graph = ox.load_graphml(cache_path)
            self._graphs[key] = graph
            if len(self._graphs) > 2:
                self._graphs.popitem(last=False)
            return graph

        polygon = self._buffer_polygon_m(boundary_geom, config.NETWORK_BOUNDARY_BUFFER_M)
        if config.OSM_PBF_PATH.exists():
            if self.show_progress:
                print(f"    [本地PBF] {street_name} 从 pbf 提取步行路网", flush=True)
            graph = self._graph_from_local_pbf(polygon, mode)
            graph = ox.project_graph(graph)
            ox.save_graphml(graph, cache_path)
            self._graphs[key] = graph
            if len(self._graphs) > 2:
                self._graphs.popitem(last=False)
            return graph
        raise FileNotFoundError(
            f"本地 PBF 不存在：{config.OSM_PBF_PATH}（synplan 仅离线模式，不做 Overpass 下载）"
        )

    @staticmethod
    def _buffer_polygon_m(polygon, distance_m: float):
        import geopandas as gpd

        gs = gpd.GeoSeries([polygon], crs="EPSG:4326")
        projected = gs.to_crs(gs.estimate_utm_crs())
        return projected.buffer(distance_m).to_crs("EPSG:4326").iloc[0]

    def _graph_from_local_pbf(self, buffered_polygon, mode: str):
        import networkx as nx
        import osmnx as ox
        import pyogrio
        from shapely.geometry import LineString

        lines = pyogrio.read_dataframe(
            str(config.OSM_PBF_PATH),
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
        lines["geometry"] = lines.geometry.intersection(buffered_polygon)
        lines = lines[~lines.geometry.is_empty].dropna(subset=["geometry"]).copy()
        if lines.empty:
            raise ValueError("PBF 中没有符合通行条件的道路")

        graph = nx.MultiDiGraph()
        graph.graph.update(crs="EPSG:4326", simplified=False, source=str(config.OSM_PBF_PATH))
        node_ids: dict[tuple, int] = {}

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
            parts = geometry.geoms if geometry.geom_type == "MultiLineString" else [geometry]
            for part in parts:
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
                    if mode == "walk":
                        reverse = dict(attrs)
                        reverse["geometry"] = LineString([end[:2], start[:2]])
                        graph.add_edge(v, u, **reverse)

        if not graph.nodes or not graph.edges:
            raise ValueError("PBF 道路要素未能构成有效路网")
        largest = max(nx.weakly_connected_components(graph), key=len)
        graph = graph.subgraph(largest).copy()
        return ox.simplification.simplify_graph(graph)

    @staticmethod
    def _great_circle_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lambda = math.radians(lon2 - lon1)
        a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
        return 2 * 6_371_009 * math.asin(min(1.0, math.sqrt(a)))

    def _nearest_nodes_with_dist(self, graph, lon_lat_points):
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

    @staticmethod
    def _project_points(graph, lon_lat_points):
        crs = graph.graph.get("crs")
        if not crs:
            return [lon for lon, _ in lon_lat_points], [lat for _, lat in lon_lat_points]
        from pyproj import Transformer

        transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        xs, ys = transformer.transform(
            [lon for lon, _ in lon_lat_points], [lat for _, lat in lon_lat_points]
        )
        return list(xs), list(ys)

    def _single_source_lengths(self, graph, node: int, cutoff_m: float) -> dict[int, float]:
        import networkx as nx

        key = (id(graph), node, round(cutoff_m, 3))
        if key in self._length_cache:
            self._length_cache.move_to_end(key)
        if key not in self._length_cache:
            self._length_cache[key] = nx.single_source_dijkstra_path_length(
                graph, node, cutoff=cutoff_m, weight="length"
            )
        if len(self._length_cache) > 60:
            oldest = next(iter(self._length_cache))
            del self._length_cache[oldest]
        return self._length_cache[key]

    @staticmethod
    def _graph_key(street_name: str, boundary_geom, mode: str) -> str:
        geom_hash = hashlib.sha1(str(boundary_geom).encode("utf-8")).hexdigest()[:12]
        return (
            f"{street_name}_{mode}_{config.NETWORK_GRAPH_CACHE_VERSION}_{geom_hash}"
        ).replace(os.sep, "_")

    @staticmethod
    def _network_type(mode: str) -> str:
        return mode if mode in {"walk", "bike", "drive"} else config.NETWORK_TYPE

    @staticmethod
    def _max_distance_m(max_time: int, mode: str) -> float:
        speed = SPEED_KMH.get(mode, 5.0)
        return speed * (max_time / 60.0) * 1000.0

    @staticmethod
    def _travel_minutes(dist_m: float, mode: str) -> float:
        speed = SPEED_KMH.get(mode, 5.0)
        return dist_m / (speed * 1000.0 / 60.0)

    @staticmethod
    def _distance_decay(dist_m: float, max_dist_m: float) -> float:
        # DECAY_FUNCTION=gaussian（config 固定），与 kernels.distance_decay 同式
        if max_dist_m <= 0:
            return 0.0
        ratio = min(max(dist_m / max_dist_m, 0.0), 1.0)
        return math.exp(-2.0 * ratio * ratio)

    @staticmethod
    def _import_osmnx():
        import osmnx as ox

        try:
            ox.settings.doh_url_template = None
        except Exception:  # noqa: BLE001
            pass
        try:
            import osmnx._http as ox_http

            ox_http._config_dns = lambda url: None  # noqa: B023
        except Exception:  # noqa: BLE001
            pass
        try:
            ox.settings.requests_timeout = 45
        except Exception:  # noqa: BLE001
            pass
        return ox
