// 后端 API 客户端：统一 fetch 封装（auth header / 错误抛出）
const TOKEN_KEY = 'webapp_token'

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? ''
}

export function setToken(token: string) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string> | undefined),
  }
  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`

  const resp = await fetch(path, { ...options, headers })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      if (body?.detail) detail = String(body.detail)
    } catch {
      /* ignore */
    }
    throw new ApiError(resp.status, detail)
  }
  return (await resp.json()) as T
}

function get<T>(path: string): Promise<T> {
  return request<T>(path)
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
}

// ---- 类型 ----

export interface FacilityType {
  type: string
  display: string
  domain: string
}

export interface StreetInfo {
  street: string
  county: string
}

export interface MetaInfo {
  data_version: string
  data_updated?: string
  source: string
  facility_types: FacilityType[]
  note: string
  streets: StreetInfo[]
}

export interface FrontendConfig {
  tianditu_key: string
  demo_mode: boolean
  assistant_enabled: boolean
}

export interface UserInfo {
  user_id: number
  username: string
  role: string
}

// ---- 端点 ----

export const api = {
  health: () => get<{ status: string; demo_mode: boolean }>('/api/health'),
  config: () => get<FrontendConfig>('/api/config'),
  meta: () => get<MetaInfo>('/api/meta'),

  register: (username: string, password: string) =>
    post<{ token: string; user: UserInfo }>('/api/auth/register', { username, password }),
  login: (username: string, password: string) =>
    post<{ token: string; user: UserInfo }>('/api/auth/login', { username, password }),
  me: () => get<UserInfo>('/api/auth/me'),

  searchDiagnosis: (params: Record<string, string | number | undefined>) => {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== '') qs.set(k, String(v))
    }
    return get<DiagnosisSearchResult>(`/api/diagnosis?${qs.toString()}`)
  },
  counties: () => get<{ counties: { county: string; n_streets: number }[] }>('/api/diagnosis/counties'),

  submitOptimize: (street: string, facility_type: string, methods: string[]) =>
    post<{ job_id: string; eta_seconds: number; guest_trial?: boolean }>('/api/compute/optimize',
      { street, facility_type, methods }),
  submitBatch: (streets: string[] | null, types: string[] | null, confirm_citywide: boolean) =>
    post<{ job_id: string; n_combos: number; eta_minutes: number }>('/api/batch',
      { streets, types, confirm_citywide }),
  listJobs: (status?: string) =>
    get<{ jobs: JobView[] }>(`/api/jobs${status ? `?status=${status}` : ''}`),
  getJob: (id: string) => get<JobView>(`/api/jobs/${id}`),
  cancelJob: (id: string) => post<{ ok: boolean }>(`/api/jobs/${id}/cancel`),
  getResult: (id: string) => get<ComputeResult>(`/api/compute/result/${id}`),
  getQuota: () =>
    get<{ kind: 'user' | 'guest'; used: number; limit: number; remaining: number }>('/api/quota'),

  chat: (question: string, map_context?: Record<string, unknown>) =>
    post<ChatResponse>('/api/assistant/chat', { question, map_context }),

  chatHistory: () =>
    get<{ messages: { role: 'user' | 'assistant'; text: string; widgets: ChatWidget[]; created_at: string }[] }>('/api/assistant/history'),
  chatHistoryAdd: (role: 'user' | 'assistant', text: string, widgets?: ChatWidget[], sessionId?: string) =>
    post<{ ok: boolean }>('/api/assistant/history/add', { role, text, widgets, session_id: sessionId }),
  chatHistoryClear: () => post<{ ok: boolean; deleted: number }>('/api/assistant/history/clear'),
}

export interface JobView {
  id: string
  type: string
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
  progress: number
  total: number
  stage: string
  error: string | null
  username: string | null
  params: Record<string, unknown>
  created_at: string
  finished_at: string | null
}

export interface RuleAuditItem {
  metric: string | null
  target: string | null
  value: unknown
  source: string | null
  rule_id: string | null
}

export interface RuleDetail {
  rule_id: string
  rule_name: string
  metric_name: string
  requirement_expr: string
  unit: string
  evaluation_scope: string
  source_text: string
  source_title: string
  source_section_title: string
  source_document_code: string
}

export interface OptimizeResultRow {
  street: string
  facility_type: string
  method: string
  scenario_type: string | null
  n_new: number
  before_coverage: number | null
  after_coverage: number | null
  before_gini: number | null
  after_gini: number | null
  job_id: string
  points: { lon: number; lat: number; source: string }[]
  rule_audit?: RuleAuditItem[]
  rules?: Record<string, RuleDetail>
}

export interface ComputeResult {
  kind: string
  rows?: OptimizeResultRow[]
  result?: unknown
}

export interface ChatAction {
  type: 'fly' | 'job'
  street?: string
  job_id?: string
}

export interface ChatWidget {
  type: 'radar' | 'opt_compare' | 'top_table'
  title: string
  street?: string
  facility?: string
  method?: string
  metricNote?: string
  jobId?: string
  values?: Record<string, number>
  coverage?: number
  gini?: number
  cdi?: number
  severity?: string
  primary?: string
  rows?: Record<string, unknown>[]
}

export interface ChatResponse {
  answer: string
  actions: ChatAction[]
  widgets?: ChatWidget[]
  degraded: boolean
  session_id?: string
}

export interface DiagnosisSearchRow {
  street_name: string
  county: string
  facility_type: string
  scenario_type: string
  total_pop: number
  child_pop: number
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
}

export interface DiagnosisSearchResult {
  total: number
  limit: number
  offset: number
  rows: DiagnosisSearchRow[]
}
