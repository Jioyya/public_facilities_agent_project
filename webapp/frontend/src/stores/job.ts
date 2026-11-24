import { defineStore } from 'pinia'
import { api, type JobView } from '../api/client'
import { useAuthStore } from './auth'

let timer: number | null = null

/** 任务中心状态：登录后自动轮询活跃任务（4s），全部结束自动降频停止。 */
export const useJobStore = defineStore('jobs', {
  state: () => ({
    jobs: [] as JobView[],
    loaded: false,
    badge: 0,
  }),
  getters: {
    activeCount: (s) =>
      s.jobs.filter((j) => j.status === 'queued' || j.status === 'running').length,
  },
  actions: {
    async refresh() {
      const auth = useAuthStore()
      if (!auth.isLoggedIn) {
        this.jobs = []
        this.badge = 0
        return
      }
      try {
        this.jobs = (await api.listJobs()).jobs
        this.badge = this.activeCount
        this.loaded = true
      } catch {
        /* 401/网络失败静默 */
      }
    },
    ensurePolling() {
      if (timer !== null) return
      timer = window.setInterval(() => {
        if (this.activeCount > 0 || !this.loaded) {
          void this.refresh()
        }
      }, 4000)
      void this.refresh()
    },
    isMineJobDone(jobId: string): JobView | undefined {
      return this.jobs.find((j) => j.id === jobId)
    },
  },
})
