// 静态数据加载（/data 与 /geo 由 Vite dev / FastAPI 静态挂载双形态服务）
import type { StreetInfo } from './client'

export type FacilityTypeKey = '幼儿园' | '小学' | '中学' | '基层医疗卫生机构'
export type MetricKey = 'coverage_rate' | 'accessibility_gini' | 'vulnerable_coverage' | 'cdi_4d'
export type MethodKey = 'greedy' | 'nsga2' | 'rules_nsga2'

export interface DiagnosisRow {
  street_name: string
  county: string
  facility_type: string
  total_pop: number
  child_pop: number
  elderly_pop: number
  facility_count: number
  coverage_rate: number
  avg_travel_time_min: number
  accessibility_gini: number
  vulnerable_coverage: number
  access_gap: number
  quality_gap: number
  scale_gap: number
  bottomline_count: number
  cdi_4d: number
  primary_dimension: string
  severity_overall: string
  scenario_type: string
}

export interface DiagnosisPayload {
  data_version: string
  types: Record<string, DiagnosisRow[]>
}

export interface OptimizationRow {
  street_name: string
  facility_type: string
  method: MethodKey
  scenario_type: string
  n_new: number
  before_coverage: number
  after_coverage: number
  before_gini: number
  after_gini: number
  before_vulnerable: number
  after_vulnerable: number
  before_travel: number
  after_travel: number
}

export interface LoopRow {
  street_name: string
  facility_type: string
  round_id: string
  method: string
  n_new: number
  coverage: number
  effective_coverage: number
  overflow_ratio: number
  accessibility_gini: number
  fitness: number
  note: string
}

export interface KpiItem {
  n_streets: number
  avg_coverage: number
  avg_gini: number
  avg_cdi_4d: number
  severity_counts: Record<string, number>
}

export interface TopProblemItem {
  street: string
  county: string
  cdi_4d: number
  coverage_rate: number
  accessibility_gini: number
  vulnerable_coverage: number
  severity_overall: string
  primary_dimension: string
}

export interface NewSiteRow {
  street: string
  facility_type: string
  method: MethodKey
  scenario_type: string
  n_new: number
  points: { lon: number; lat: number; source: string }[]
}

export interface PopHeatPayload {
  bucket_deg: number
  n: number
  rows: { lon: number; lat: number; pop: number; age: number }[]
}

async function fetchJson<T>(url: string): Promise<T> {
  const resp = await fetch(url)
  if (!resp.ok) throw new Error(`${url}: HTTP ${resp.status}`)
  return (await resp.json()) as T
}

export const staticData = {
  diagnosis: () => fetchJson<DiagnosisPayload>('/data/diagnosis.json'),
  optimization: () => fetchJson<{ rows: OptimizationRow[] }>('/data/optimization.json'),
  loop: () => fetchJson<{ rows: LoopRow[] }>('/data/loop.json'),
  kpis: () => fetchJson<{ by_type: Record<string, KpiItem> }>('/data/kpis.json'),
  topProblems: () => fetchJson<{ by_type: Record<string, TopProblemItem[]> }>('/data/top_problems.json'),
  newSites: () => fetchJson<{ rows: NewSiteRow[] }>('/data/new_sites.json'),
  popHeat: () => fetchJson<PopHeatPayload>('/data/pop_heat.json'),
  streets: () => fetchJson<GeoJSON.FeatureCollection>('/geo/streets_172.geojson'),
  districts: () => fetchJson<GeoJSON.FeatureCollection>('/geo/districts.geojson'),
  facilitiesEdu: (kind: string) => fetchJson<GeoJSON.FeatureCollection>(`/data/facilities_edu_${encodeURIComponent(kind)}.geojson`),
  facilitiesMedical: () => fetchJson<GeoJSON.FeatureCollection>('/data/facilities_medical.geojson'),
}

export function streetMeta(meta: { streets: StreetInfo[] }, name: string): StreetInfo | undefined {
  return meta.streets.find((s) => s.street === name)
}
