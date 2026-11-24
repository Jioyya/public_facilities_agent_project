import { defineStore } from 'pinia'
import type { Feature } from 'geojson'
import type { FacilityTypeKey, MetricKey, MethodKey } from '../api/data'
import type { DiagnosisRow, KpiItem, TopProblemItem } from '../api/data'
import { staticData } from '../api/data'

export const METRICS: Record<MetricKey, { label: string; bad: 'low' | 'high'; stops: [number, string][] }> = {
  coverage_rate: {
    label: '覆盖率',
    bad: 'low',
    stops: [
      [0, '#d73027'], [0.4, '#fc8d59'], [0.6, '#fee090'], [0.8, '#e0f3f8'], [1, '#1a9850'],
    ],
  },
  accessibility_gini: {
    label: '基尼系数',
    bad: 'high',
    stops: [
      [0, '#1a9850'], [0.2, '#a6d96a'], [0.4, '#fee090'], [0.6, '#fc8d59'], [0.8, '#d73027'],
    ],
  },
  vulnerable_coverage: {
    label: '脆弱人群覆盖',
    bad: 'low',
    stops: [
      [0, '#d73027'], [0.4, '#fc8d59'], [0.6, '#fee090'], [0.8, '#e0f3f8'], [1, '#1a9850'],
    ],
  },
  cdi_4d: {
    label: '四维诊断指数',
    bad: 'high',
    stops: [
      [0, '#1a9850'], [0.2, '#a6d96a'], [0.4, '#fee090'], [0.6, '#fc8d59'], [0.8, '#d73027'],
    ],
  },
}

export const SEVERITY_TAG: Record<string, 'danger' | 'warning' | 'info' | 'success'> = {
  critical: 'danger',
  high: 'warning',
  medium: 'info',
  low: 'success',
}

/** 地图主界面状态：指标/类型/图层开关/选中街道/飞行指令。 */
export const useMapStore = defineStore('map', {
  state: () => ({
    ftype: '小学' as FacilityTypeKey,
    metric: 'coverage_rate' as MetricKey,
    siteMethod: 'rules_nsga2' as MethodKey,
    showSites: false,
    showPoi: true,
    showHeat: false,
    selectedStreet: null as string | null,
    streetViewMode: 'diag' as 'diag' | 'opt', // 街道卡片视图：诊断结果 / 优化结果
    flyTarget: null as { lon: number; lat: number; zoom?: number; nonce: number } | null,
    showWebSites: false,
    webSiteFeatures: [] as Feature[],
    diagnosisByStreet: new Map<string, DiagnosisRow>(),
    kpi: null as KpiItem | null,
    topProblems: [] as TopProblemItem[],
    _diagCache: null as Record<string, DiagnosisRow[]> | null,
  }),
  getters: {
    metricCfg: (s) => METRICS[s.metric],
    selectedRow(): DiagnosisRow | null {
      if (!this.selectedStreet) return null
      return this.diagnosisByStreet.get(this.selectedStreet) ?? null
    },
  },
  actions: {
    async ensureDiagnosis() {
      if (!this._diagCache) {
        const payload = await staticData.diagnosis()
        this._diagCache = payload.types
      }
      const rows = this._diagCache[this.ftype] ?? []
      this.diagnosisByStreet = new Map(rows.map((r) => [r.street_name, r]))
      return rows
    },
    async ensureKpiTop() {
      const [kpis, tops] = await Promise.all([staticData.kpis(), staticData.topProblems()])
      this.kpi = kpis.by_type[this.ftype] ?? null
      this.topProblems = tops.by_type[this.ftype] ?? []
    },
    async setType(t: FacilityTypeKey) {
      this.ftype = t
      await Promise.all([this.ensureDiagnosis(), this.ensureKpiTop()])
    },
    flyTo(lon: number, lat: number, zoom?: number) {
      this.flyTarget = { lon, lat, zoom, nonce: Date.now() }
    },
    selectStreet(name: string | null, fly = false) {
      this.selectedStreet = name
      if (fly && name) {
        const row = this.diagnosisByStreet.get(name)
        // 街道无诊断行时也允许飞行（选址点点击等场景）
        if (row) {
          // 以选中行为质心不可得，由地图组件按 feature 计算质心；此处仅选中
        }
      }
    },
  },
})
