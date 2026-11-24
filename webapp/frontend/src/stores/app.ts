import { defineStore } from 'pinia'
import { api, type FrontendConfig, type MetaInfo } from '../api/client'

/** 从数据版本号兜底解析更新日期（run_20261115_baseline → 2026-11-15）。 */
function parseUpdated(version: string): string {
  const m = version.match(/(\d{8})/)
  return m
    ? `${m[1].slice(0, 4)}-${m[1].slice(4, 6)}-${m[1].slice(6)}`
    : version
}

// 模块级 promise 缓存（非响应式）：全应用只 bootstrap 一次
let bootstrapPromise: Promise<void> | null = null

/** 全局应用状态：后端配置 + 元数据（设施类型/街道清单）。 */
export const useAppStore = defineStore('app', {
  state: () => ({
    config: null as FrontendConfig | null,
    meta: null as MetaInfo | null,
    backendOk: false,
    counties: [] as { county: string; n_streets: number }[],
  }),
  getters: {
    facilityTypes: (s) => s.meta?.facility_types ?? [],
    streets: (s) => s.meta?.streets ?? [],
    dataVersion: (s) => s.meta?.data_version ?? '',
    dataUpdated: (s) => s.meta?.data_updated ?? parseUpdated(s.meta?.data_version ?? ''),
    demoMode: (s) => s.config?.demo_mode ?? false,
    assistantEnabled: (s) => s.config?.assistant_enabled ?? false,
    tiandituKey: (s) => s.config?.tianditu_key ?? '',
  },
  actions: {
    async bootstrap() {
      try {
        this.config = await api.config()
        this.meta = await api.meta()
        await api.health()
        this.backendOk = true
        try {
          this.counties = (await api.counties()).counties
        } catch {
          /* 断网演示场景：区县下拉由街道清单推导 */
          const s = this.meta?.streets ?? []
          const m = new Map<string, number>()
          for (const it of s) m.set(it.county, (m.get(it.county) ?? 0) + 1)
          this.counties = [...m.entries()].map(([county, n_streets]) => ({ county, n_streets }))
        }
      } catch {
        this.backendOk = false
      }
    },
    /** 幂等等待：MapView 等组件需要 key/元数据就绪后再初始化。 */
    ensureReady(): Promise<void> {
      if (!bootstrapPromise) {
        bootstrapPromise = this.bootstrap()
      }
      return bootstrapPromise
    },
  },
})
