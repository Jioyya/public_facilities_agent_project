<script setup lang="ts">
import {
  Map as MlMap,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
  type GeoJSONSource,
} from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import type { Feature, FeatureCollection } from 'geojson'
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useAppStore } from '../../stores/app'
import { useAuthStore } from '../../stores/auth'
import { useMapStore, METRICS } from '../../stores/map'
import { useUiStore, FACILITY_VISUALS } from '../../stores/ui'
import { staticData, type FacilityTypeKey, type NewSiteRow } from '../../api/data'
import { tiandituStyle, WUHAN_CENTER, WUHAN_ZOOM } from '../../map/tianditu'

const appStore = useAppStore()
const auth = useAuthStore()
const mapStore = useMapStore()
const uiStore = useUiStore()

// 图层有效可见性：访客仅 POI 与热力（选址点/Web 点需登录）
const sitesEffective = computed(() => mapStore.showSites && auth.isLoggedIn)
const webEffective = computed(() => mapStore.showWebSites && auth.isLoggedIn)

let map: MlMap | null = null
let sitesAll: NewSiteRow[] = []
let disposed = false

// -- 工具 -------------------------------------------------------------------

function centroidOf(fc: GeoJSON.FeatureCollection, name: string): [number, number] | null {
  for (const f of fc.features) {
    if ((f.properties as Record<string, unknown>)?.['district_name'] !== name) continue
    const geom = f.geometry
    const ring: number[][] =
      geom.type === 'Polygon'
        ? geom.coordinates[0]
        : geom.type === 'MultiPolygon'
          ? geom.coordinates[0][0]
          : []
    if (!ring.length) return null
    let sx = 0, sy = 0
    for (const [x, y] of ring) { sx += x; sy += y }
    return [sx / ring.length, sy / ring.length]
  }
  return null
}

function fillColorExpr(stops: [number, string][], smooth: boolean): any {
  // 缺数据的街道透明（to-number 默认值 -1 落在首个 stop 之前）
  if (smooth) {
    // 平滑渐变（热力式）
    const expr: any[] = [
      'interpolate', ['linear'],
      ['to-number', ['get', '_v'], -1],
      -1, 'rgba(0,0,0,0)',
    ]
    for (const [v, color] of stops) expr.push(v, color)
    return expr
  }
  // 分区设色（阶梯）
  const expr: any[] = ['step', ['to-number', ['get', '_v'], -1], 'rgba(0,0,0,0)']
  for (const [v, color] of stops) expr.push(v, color)
  return expr
}

function applyFillColor() {
  if (!map?.getLayer('streets-fill')) return
  map.setPaintProperty(
    'streets-fill', 'fill-color',
    fillColorExpr(mapStore.metricCfg.stops, uiStore.colorSmooth) as never,
  )
  if (!uiStore.colorSmooth) {
    map.setPaintProperty('streets-fill', 'fill-opacity', uiStore.fillOpacity)
  }
}

// ---- 平滑模式：真热力图层（街道面内网格采样，按街道指标加权，呈连续面状） ----
const HEAT_STEP = 0.006 // 采样步长（约 600m），街道内均匀铺点
let heatSample: { street: string; lon: number; lat: number }[] = []

function pointInRing(x: number, y: number, ring: number[][]): boolean {
  let inside = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i]
    const [xj, yj] = ring[j]
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside
  }
  return inside
}

function buildHeatSamples(fc: FeatureCollection) {
  const out: { street: string; lon: number; lat: number }[] = []
  for (const f of fc.features) {
    const name = (f.properties as Record<string, unknown>)?.['district_name'] as string
    const geom = f.geometry
    const ring =
      geom.type === 'Polygon'
        ? geom.coordinates[0]
        : geom.type === 'MultiPolygon'
          ? geom.coordinates[0][0]
          : []
    if (!ring.length || !name) continue
    let minX = 180
    let maxX = -180
    let minY = 90
    let maxY = -90
    for (const [x, y] of ring) {
      if (x < minX) minX = x
      if (x > maxX) maxX = x
      if (y < minY) minY = y
      if (y > maxY) maxY = y
    }
    for (let x = minX; x <= maxX; x += HEAT_STEP) {
      for (let y = minY; y <= maxY; y += HEAT_STEP) {
        if (pointInRing(x, y, ring)) out.push({ street: name, lon: x, lat: y })
      }
    }
  }
  heatSample = out
}

function heatColors(stops: [number, string][]): any {
  const colors: any[] = ['interpolate', ['linear'], ['heatmap-density'], 0, 'rgba(0,0,0,0)']
  stops.forEach(([, color], i) => colors.push((i + 1) / stops.length, color))
  return colors
}

function applyHeatDiag() {
  if (!map) return
  const smooth = uiStore.colorSmooth
  if (!smooth) {
    if (map.getLayer('diag-heat-layer')) map.setLayoutProperty('diag-heat-layer', 'visibility', 'none')
    if (map.getLayer('streets-fill')) map.setPaintProperty('streets-fill', 'fill-opacity', uiStore.fillOpacity)
    return
  }
  const rows = mapStore.diagnosisByStreet
  const vals = [...rows.values()]
    .map((r) => (r as unknown as Record<string, number>)[mapStore.metric])
    .filter((v) => typeof v === 'number' && v >= 0)
  const max = Math.max(...vals, 0.0001)
  const min = Math.min(...vals, max)
  const features: Feature[] = []
  for (const s of heatSample) {
    const r = rows.get(s.street)
    const v = r ? (r as unknown as Record<string, number>)[mapStore.metric] : undefined
    if (typeof v !== 'number' || v < 0) continue
    features.push({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      properties: { w: max > min ? (v - min) / (max - min) : 0.5 },
    })
  }
  const fc: FeatureCollection = { type: 'FeatureCollection', features }
  const beforeId = map.getLayer('sites-layer') ? 'sites-layer' : undefined
  if (!map.getSource('diag-heat')) {
    map.addSource('diag-heat', { type: 'geojson', data: fc })
    map.addLayer(
      {
        id: 'diag-heat-layer',
        type: 'heatmap',
        source: 'diag-heat',
        paint: {
          'heatmap-weight': ['interpolate', ['linear'], ['get', 'w'], 0, 0, 1, 1],
          'heatmap-intensity': 0.8,
          'heatmap-radius': 16,
          'heatmap-opacity': 0.85,
          'heatmap-color': heatColors(mapStore.metricCfg.stops),
        },
      },
      beforeId,
    )
  } else {
    ;(map.getSource('diag-heat') as GeoJSONSource).setData(fc)
    map.setPaintProperty('diag-heat-layer', 'heatmap-color', heatColors(mapStore.metricCfg.stops))
    map.setLayoutProperty('diag-heat-layer', 'visibility', 'visible')
  }
  // 分区设色压暗让位给热力
  if (map.getLayer('streets-fill')) map.setPaintProperty('streets-fill', 'fill-opacity', 0.1)
}

// -- 图层装配 ---------------------------------------------------------------

function fcBounds(fc: FeatureCollection): [[number, number], [number, number]] {
  let minX = 180
  let maxX = -180
  let minY = 90
  let maxY = -90
  for (const f of fc.features) {
    const geom = f.geometry
    const rings: number[][][] =
      geom.type === 'Polygon'
        ? geom.coordinates
        : geom.type === 'MultiPolygon'
          ? geom.coordinates.flat()
          : []
    for (const ring of rings) {
      for (const [x, y] of ring) {
        if (x < minX) minX = x
        if (x > maxX) maxX = x
        if (y < minY) minY = y
        if (y > maxY) maxY = y
      }
    }
  }
  return [
    [minX, minY],
    [maxX, maxY],
  ]
}

async function addStreetLayers(fc: FeatureCollection) {
  buildHeatSamples(fc)
  map!.addSource('streets', { type: 'geojson', data: fc })
  map!.addLayer({
    id: 'streets-fill', type: 'fill', source: 'streets',
    paint: {
      'fill-color': fillColorExpr(METRICS[mapStore.metric].stops, uiStore.colorSmooth) as never,
      'fill-opacity': uiStore.fillOpacity,
    },
  })
  map!.addLayer({
    id: 'streets-line', type: 'line', source: 'streets',
    paint: { 'line-color': '#8a8a8a', 'line-width': 0.6 },
  })
  // 选中街道：深蓝宽晕（外圈）+ 亮青蓝描边（内圈），与红橙色带对比强烈
  map!.addLayer({
    id: 'streets-selected-halo', type: 'line', source: 'streets',
    filter: ['==', ['get', 'district_name'], ''],
    paint: {
      'line-color': '#1a5cff',
      'line-width': ['interpolate', ['linear'], ['zoom'], 8, 10, 12, 16],
      'line-opacity': 0.4,
      'line-blur': 1.5,
    },
  })
  map!.addLayer({
    id: 'streets-selected', type: 'line', source: 'streets',
    filter: ['==', ['get', 'district_name'], ''],
    paint: { 'line-color': '#00c2ff', 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 3.5, 12, 6] },
  })
  map!.on('click', 'streets-fill', (e) => {
    const name = e.features?.[0]?.properties?.['district_name'] as string | undefined
    if (name) {
      mapStore.selectStreet(name)
      mapStore.streetViewMode = 'diag' // 地图点选街道默认展示诊断
    }
  })
  map!.on('mousemove', 'streets-fill', (e) => {
    map!.getCanvas().style.cursor = e.features?.length ? 'pointer' : ''
  })
}

async function updateChoropleth() {
  const rows = await mapStore.ensureDiagnosis()
  void rows
  const source = map!.getSource('streets') as GeoJSONSource | undefined
  if (!source) return
  const data = (await source.getData()) as FeatureCollection
  const clone: FeatureCollection = {
    ...data,
    features: data.features.map((f) => {
      const name = (f.properties as Record<string, unknown>)?.['district_name'] as string
      const row = mapStore.diagnosisByStreet.get(name)
      const v = row ? (row as unknown as Record<string, number>)[mapStore.metric] : undefined
      return { ...f, properties: { ...f.properties, _v: v ?? -1 } }
    }),
  }
  source.setData(clone)
  applyFillColor()
  if (uiStore.colorSmooth) applyHeatDiag()
}

function buildSitesSource(rows: NewSiteRow[]): FeatureCollection {
  const features: Feature[] = []
  for (const r of rows) {
    for (const p of r.points) {
      features.push({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [p.lon, p.lat] },
        properties: {
          street: r.street, facility_type: r.facility_type, method: r.method,
          src: p.source,
        },
      })
    }
  }
  return { type: 'FeatureCollection', features }
}

async function addSitesLayer() {
  sitesAll = (await staticData.newSites()).rows
  map!.addSource('sites', { type: 'geojson', data: buildSitesSource(sitesAll) })
  map!.addLayer({
    id: 'sites-layer', type: 'circle', source: 'sites',
    filter: ['all', ['==', ['get', 'facility_type'], ''], ['==', ['get', 'method'], '']],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 2, 11, 4.5, 14, 8],
      'circle-color': '#1a6fff',
      'circle-stroke-color': '#ffffff',
      'circle-stroke-width': 1,
      'circle-opacity': ['interpolate', ['linear'], ['zoom'], 8, 0.55, 11, 0.85],
    },
  })
  map!.addLayer({
    id: 'sites-sel-layer', type: 'circle', source: 'sites',
    filter: ['all', ['==', ['get', 'facility_type'], ''], ['==', ['get', 'method'], '']],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 4, 11, 7, 14, 12],
      'circle-color': '#1a6fff',
      'circle-stroke-color': '#ffffff',
      'circle-stroke-width': 1.5,
      'circle-opacity': 0.95,
    },
  })
  map!.on('click', 'sites-layer', (e) => {
    const p = e.features?.[0]?.properties
    if (p?.['street']) {
      mapStore.selectStreet(p['street'] as string)
      mapStore.streetViewMode = 'opt'
      ElMessage.info(`新增选址点 · ${p['street']} · ${p['facility_type']}（${p['method']}）`)
    }
  })
  updateSitesFilter()
  applySitesVisibility()
  applyPointSelFilters(mapStore.selectedStreet)
}

function applySitesVisibility() {
  if (!map) return
  for (const lid of ['sites-layer', 'sites-sel-layer']) {
    if (map.getLayer(lid)) {
      map.setLayoutProperty(lid, 'visibility', sitesEffective.value ? 'visible' : 'none')
    }
  }
}

function updateSitesFilter() {
  if (!map) return
  const filter = [
    'all',
    ['==', ['get', 'facility_type'], mapStore.ftype],
    ['==', ['get', 'method'], mapStore.siteMethod],
    ['to-boolean', ['get', 'street']],
  ]
  for (const lid of ['sites-layer', 'sites-sel-layer']) {
    if (map.getLayer(lid)) map.setFilter(lid, filter as never)
  }
}

// -- POI 图层 ---------------------------------------------------------------

const poiCache = new Map<string, FeatureCollection>()

async function poiForType(ftype: FacilityTypeKey): Promise<FeatureCollection> {
  if (poiCache.has(ftype)) return poiCache.get(ftype)!
  let fc: FeatureCollection
  if (ftype === '基层医疗卫生机构') {
    const all = await staticData.facilitiesMedical()
    fc = {
      type: 'FeatureCollection',
      features: all.features.filter(
        (f) => (f.properties as Record<string, unknown>)?.['t2'] === '基层医疗卫生机构',
      ),
    }
  } else if (ftype === '中学') {
    const [junior, senior] = await Promise.all([
      staticData.facilitiesEdu('初中'),
      staticData.facilitiesEdu('高中'),
    ])
    fc = { type: 'FeatureCollection', features: [...junior.features, ...senior.features] }
  } else {
    fc = await staticData.facilitiesEdu(ftype)
  }
  poiCache.set(ftype, fc)
  return fc
}

async function updatePoiLayer() {
  if (!mapStore.showPoi) {
    if (map!.getLayer('poi-layer')) map!.setLayoutProperty('poi-layer', 'visibility', 'none')
    return
  }
  const fc = await poiForType(mapStore.ftype)
  const poiColor = FACILITY_VISUALS[mapStore.ftype]?.color ?? '#909399'
  const src = map!.getSource('poi') as GeoJSONSource | undefined
  if (!src) {
    map!.addSource('poi', { type: 'geojson', data: fc })
    // 现有设施点：双层（普通 + 选中街道放大层，filter 切换）
    const poiPaint = (radius: any) => ({
      'circle-radius': radius,
      'circle-color': poiColor,
      'circle-stroke-color': '#ffffff',
      'circle-stroke-width': 0.8,
      'circle-opacity': uiStore.poiOpacity,
    })
    map!.addLayer({
      id: 'poi-layer', type: 'circle', source: 'poi',
      filter: ['!=', ['get', 'street'], mapStore.selectedStreet ?? ''],
      paint: poiPaint(['interpolate', ['linear'], ['zoom'], 8, 3.5, 12, 6]),
    })
    map!.addLayer({
      id: 'poi-sel-layer', type: 'circle', source: 'poi',
      filter: ['==', ['get', 'street'], mapStore.selectedStreet ?? ''],
      paint: poiPaint(['interpolate', ['linear'], ['zoom'], 8, 7, 12, 12]),
    })
    map!.on('click', 'poi-layer', (e) => {
      const f = e.features?.[0]
      if (!f) return
      const p = (f.properties ?? {}) as Record<string, unknown>
      const name = p['name'] ?? '未命名设施'
      const t3 = String(p['t3'] ?? p['t2'] ?? '') || '—'
      const county = String(p['county'] ?? '')
      const street = String(p['street'] ?? '')
      const addr = String(p['address'] ?? '')
      const emoji = FACILITY_VISUALS[mapStore.ftype]?.emoji ?? '📍'
      const coords = (f.geometry as unknown as { coordinates: [number, number] }).coordinates
      new Popup({ closeButton: true, maxWidth: '280px' })
        .setLngLat(coords)
        .setHTML(
          `<div style="font-size:13px;line-height:1.7">` +
          `<b>${emoji} ${String(name)}</b><br>` +
          `<span style="color:#606266">` +
          `类型：${t3}<br>` +
          (county ? `区县：${county}<br>` : '') +
          (street ? `所属街道：${street}<br>` : '') +
          (addr ? `地址：${addr}<br>` : '') +
          `来源：现有设施（POI）` +
          `</span></div>`,
        )
        .addTo(map!)
    })
    for (const lid of ['poi-layer', 'poi-sel-layer']) {
      map!.on('click', lid, (e) => {
        const f = e.features?.[0]
        if (!f) return
        const p = (f.properties ?? {}) as Record<string, unknown>
        const name = p['name'] ?? '未命名设施'
        const t3 = String(p['t3'] ?? p['t2'] ?? '') || '—'
        const county = String(p['county'] ?? '')
        const street = String(p['street'] ?? '')
        const addr = String(p['address'] ?? '')
        const emoji = FACILITY_VISUALS[mapStore.ftype]?.emoji ?? '📍'
        const coords = (f.geometry as unknown as { coordinates: [number, number] }).coordinates
        new Popup({ closeButton: true, maxWidth: '280px' })
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:13px;line-height:1.7">` +
            `<b>${emoji} ${String(name)}</b><br>` +
            `<span style="color:#606266">` +
            `类型：${t3}<br>` +
            (county ? `区县：${county}<br>` : '') +
            (street ? `所属街道：${street}<br>` : '') +
            (addr ? `地址：${addr}<br>` : '') +
            `来源：现有设施（POI）` +
            `</span></div>`,
          )
          .addTo(map!)
      })
      map!.on('mouseenter', lid, () => { map!.getCanvas().style.cursor = 'crosshair' })
      map!.on('mouseleave', lid, () => { map!.getCanvas().style.cursor = '' })
    }
  } else {
    src.setData(fc)
    for (const lid of ['poi-layer', 'poi-sel-layer']) {
      if (map!.getLayer(lid)) {
        map!.setLayoutProperty(lid, 'visibility', 'visible')
        map!.setPaintProperty(lid, 'circle-color', poiColor)
        map!.setPaintProperty(lid, 'circle-opacity', uiStore.poiOpacity)
      }
    }
  }
  applyPointSelFilters(mapStore.selectedStreet)
}

// -- 人口热力图层 -----------------------------------------------------------

async function updateHeatLayer() {
  if (!mapStore.showHeat) {
    if (map!.getLayer('heat-layer')) map!.setLayoutProperty('heat-layer', 'visibility', 'none')
    return
  }
  if (!map!.getSource('heat')) {
    const payload = await staticData.popHeat()
    let maxPop = 0
    const features: Feature[] = payload.rows.map((r) => {
      if (r.pop > maxPop) maxPop = r.pop
      return {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [r.lon, r.lat] },
        properties: { pop: r.pop, age: r.age },
      }
    })
    map!.addSource('heat', { type: 'geojson', data: { type: 'FeatureCollection', features } })
    // 热力层插在点状图层之下（点默认最上层）
    const beforeId = map!.getLayer('sites-layer')
      ? 'sites-layer'
      : map!.getLayer('streets-selected-halo')
        ? 'streets-selected-halo'
        : undefined
    map!.addLayer({
      id: 'heat-layer', type: 'heatmap', source: 'heat',
      paint: {
        'heatmap-weight': ['interpolate', ['linear'], ['get', 'pop'], 0, 0, maxPop, 1],
        'heatmap-intensity': 0.7,
        'heatmap-radius': 18,
        'heatmap-opacity': 0.55,
        'heatmap-color': [
          'interpolate', ['linear'], ['heatmap-density'],
          0, 'rgba(0,0,0,0)', 0.2, '#1a9850', 0.4, '#fee090', 0.7, '#fc8d59', 1, '#d73027',
        ],
      },
    }, beforeId)
  } else {
    map!.setLayoutProperty('heat-layer', 'visibility', 'visible')
  }
}

// -- web 实验选址点图层（橙色，与正式基线隔离） --------------------------------

function ensureWebSitesLayer() {
  if (map!.getSource('websites')) return
  map!.addSource('websites', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } })
  const webPaint = (radius: any) => ({
    'circle-radius': radius,
    'circle-color': '#e6a23c',
    'circle-stroke-color': '#ffffff',
    'circle-stroke-width': 2,
  })
  map!.addLayer({
    id: 'websites-layer', type: 'circle', source: 'websites',
    filter: ['!=', ['get', 'street'], mapStore.selectedStreet ?? ''],
    paint: webPaint(['interpolate', ['linear'], ['zoom'], 8, 6, 12, 11]),
  })
  map!.addLayer({
    id: 'websites-sel-layer', type: 'circle', source: 'websites',
    filter: ['==', ['get', 'street'], mapStore.selectedStreet ?? ''],
    paint: webPaint(['interpolate', ['linear'], ['zoom'], 8, 9, 12, 15]),
  })
  map!.on('click', 'websites-layer', (e) => {
    const p = e.features?.[0]?.properties
    if (p?.['street']) {
      ElMessage.info(`web 实验选址点 · ${p['street']} · ${p['facility_type']}（${p['method']}）`)
    }
  })
  applyPointSelFilters(mapStore.selectedStreet)
}

watch(() => mapStore.webSiteFeatures, (feats) => {
  if (!map?.isStyleLoaded()) return
  ensureWebSitesLayer()
  ;(map.getSource('websites') as GeoJSONSource).setData({
    type: 'FeatureCollection', features: feats,
  })
})

watch(webEffective, (v) => {
  if (!map?.getLayer('websites-layer')) return
  map.setLayoutProperty('websites-layer', 'visibility', v ? 'visible' : 'none')
})

// -- 生命周期 ---------------------------------------------------------------

onMounted(async () => {
  // worker 独立文件（vite 构建不搬运），显式指向 public/ 下的副本
  // （用 .js 后缀保证 FileResponse 推断出 text/javascript，ES module worker 强校验 MIME）
  setWorkerUrl('/maplibre-gl-worker.js')
  // 等待后端配置就绪，保证天地图 key 已加载（子组件 mounted 先于父组件 bootstrap 完成）
  await appStore.ensureReady()
  const key = appStore.tiandituKey
  if (!key) {
    ElMessage.warning('未配置天地图 key（.env TIANDITU_KEY），底图将显示为空白网格')
  }
  map = new MlMap({
    container: 'map-container',
    style: key
      ? (tiandituStyle(key) as never)
      : ({ version: 8, sources: {}, layers: [] } as never),
    center: WUHAN_CENTER,
    zoom: WUHAN_ZOOM,
    attributionControl: false,
  })
  map.addControl(new NavigationControl({ showCompass: false }), 'bottom-right')
  map.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left')

  map.on('load', () => {
    // 每次刷新自适应武汉全域：居中于左栏与 AI 停靠列之间（0.92 为面板 zoom）
    void staticData.streets().then((fc) => {
      map?.fitBounds(fcBounds(fc), {
        padding: {
          top: 10,
          bottom: 84,
          left: 14 + (uiStore.leftWidth + 10) * PANEL_ZOOM,
          right: uiStore.chatOpen ? 9 : 27,
        },
        duration: 0,
      })
    })
  })

  map.on('load', async () => {
    if (disposed) return
    try {
      await addStreetLayers(await staticData.streets())
      await Promise.all([updateChoropleth(), addSitesLayer()])
      if (mapStore.showPoi) await updatePoiLayer()
      if (uiStore.poiOpacity !== 0.9) map!.setPaintProperty('poi-layer', 'circle-opacity', uiStore.poiOpacity)
      await mapStore.ensureKpiTop()
    } catch (e) {
      ElMessage.error(`地图数据加载失败：${e instanceof Error ? e.message : e}`)
    }
  })
})

onUnmounted(() => {
  disposed = true
  map?.remove()
  map = null
})

// -- 状态联动 ---------------------------------------------------------------

watch(() => mapStore.metric, () => { if (map?.isStyleLoaded()) void updateChoropleth() })
watch(() => uiStore.colorSmooth, () => { if (map?.isStyleLoaded()) { applyFillColor(); applyHeatDiag() } })
watch(() => uiStore.fillOpacity, (v) => {
  if (map?.getLayer('streets-fill')) map.setPaintProperty('streets-fill', 'fill-opacity', v)
})

watch(() => mapStore.ftype, async () => {
  if (!map) return
  await updateChoropleth()
  await updatePoiLayer()
  updateSitesFilter()
})

watch(() => mapStore.siteMethod, () => updateSitesFilter())

watch(sitesEffective, () => applySitesVisibility())

watch(webEffective, (v) => {
  if (!map) return
  for (const lid of ['websites-layer', 'websites-sel-layer']) {
    if (map.getLayer(lid)) map.setLayoutProperty(lid, 'visibility', v ? 'visible' : 'none')
  }
})

watch(() => mapStore.showPoi, () => { void updatePoiLayer() })
watch(() => mapStore.showHeat, () => { void updateHeatLayer() })

watch(() => mapStore.selectedStreet, (name) => {
  if (!map?.getLayer('streets-selected')) return
  const filter = ['==', ['get', 'district_name'], name ?? ''] as never
  map.setFilter('streets-selected', filter)
  if (map.getLayer('streets-selected-halo')) {
    map.setFilter('streets-selected-halo', filter)
  }
})

// 侧栏开合联动地图 padding：街道卡片打开时，把视野中心让出遮挡区域（0.92 为面板 zoom 缩放）
const PANEL_ZOOM = 0.92

function syncMapPadding() {
  if (!map) return
  const left = mapStore.selectedStreet
    ? 14 + (uiStore.streetLeftEff + uiStore.streetW + 10 - 14) * PANEL_ZOOM
    : 14 + (uiStore.leftWidth + 10 - 14) * PANEL_ZOOM
  map.setPadding({ top: 10, bottom: 84, left, right: 27 })
}

watch(() => [mapStore.selectedStreet, uiStore.opsCard], () => {
  if (map?.isStyleLoaded() || map) syncMapPadding()
})

// 底图透明度联动
watch(() => uiStore.basemapOpacity, (v) => {
  if (!map || !appStore.tiandituKey) return
  if (map.getLayer('tdt-vec')) map.setPaintProperty('tdt-vec', 'raster-opacity', v)
  if (map.getLayer('tdt-cva')) map.setPaintProperty('tdt-cva', 'raster-opacity', Math.min(1, v + 0.05))
})

// 图层不透明度联动（图例卡片中的滑条）
watch(() => uiStore.poiOpacity, (v) => {
  if (!map) return
  for (const lid of ['poi-layer', 'poi-sel-layer']) {
    if (map.getLayer(lid)) map.setPaintProperty(lid, 'circle-opacity', v)
  }
})
watch(() => uiStore.heatOpacity, (v) => {
  if (map?.getLayer('heat-layer')) map.setPaintProperty('heat-layer', 'heatmap-opacity', v)
})
watch(() => uiStore.sitesOpacity, (v) => {
  if (!map) return
  for (const lid of ['sites-layer', 'sites-sel-layer']) {
    if (map.getLayer(lid)) map.setPaintProperty(lid, 'circle-opacity', v)
  }
  for (const lid of ['websites-layer', 'websites-sel-layer']) {
    if (map.getLayer(lid)) map.setPaintProperty(lid, 'circle-opacity', Math.min(1, v + 0.1))
  }
})

// 选中街道时放大该街道内的所有点：双层 filter 切换（普通层隐藏该街道、放大层只显示该街道）
const POINT_LAYER_PAIRS: [string, string][] = [
  ['poi-layer', 'poi-sel-layer'],
  ['sites-layer', 'sites-sel-layer'],
  ['websites-layer', 'websites-sel-layer'],
]

function applyPointSelFilters(street: string | null) {
  if (!map) return
  const name = street ?? ''
  for (const [normalId, selId] of POINT_LAYER_PAIRS) {
    if (map.getLayer(normalId)) {
      map.setFilter(normalId, ['!=', ['get', 'street'], name])
    }
    if (map.getLayer(selId)) {
      map.setFilter(selId, ['==', ['get', 'street'], name])
    }
  }
}
watch(() => mapStore.selectedStreet, (s) => {
  if (!map) return
  applyPointSelFilters(s)
})

// 停靠列开合/窗口尺寸变化时重设画布尺寸
watch(() => uiStore.chatOpen, () => {
  setTimeout(() => map?.resize(), 350)
})
watch(() => uiStore.chatWidth, () => {
  setTimeout(() => map?.resize(), 50)
})
const onWinResize = () => map?.resize()
onMounted(() => window.addEventListener('resize', onWinResize))
onUnmounted(() => window.removeEventListener('resize', onWinResize))

// 选中街道 → 飞行定位（Top10 / 检索 / 站点 / 任务详情统一走这里）
watch(() => mapStore.selectedStreet, async (name, old) => {
  if (!name || !map || name === old) return
  const fc = await staticData.streets()
  const c = centroidOf(fc, name)
  if (c) map.flyTo({ center: c, zoom: Math.max(map.getZoom(), 10.5), duration: 1200 })
})
</script>

<template>
  <div id="map-container" class="map-container" />
</template>

<style scoped>
.map-container {
  position: absolute;
  inset: 0;
}
</style>
