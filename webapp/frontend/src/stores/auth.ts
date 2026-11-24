import { defineStore } from 'pinia'
import { api, getToken, setToken, type UserInfo } from '../api/client'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: getToken(),
    user: null as UserInfo | null,
  }),
  getters: {
    isLoggedIn: (s) => !!s.token,
    isAdmin: (s) => s.user?.role === 'admin',
  },
  actions: {
    async bootstrap() {
      if (!this.token) return
      try {
        this.user = await api.me()
      } catch {
        // token 失效则清除
        this.logout()
      }
    },
    async login(username: string, password: string) {
      const resp = await api.login(username, password)
      this.token = resp.token
      this.user = resp.user
      setToken(resp.token)
    },
    async register(username: string, password: string) {
      const resp = await api.register(username, password)
      this.token = resp.token
      this.user = resp.user
      setToken(resp.token)
      return resp
    },
    logout() {
      this.token = ''
      this.user = null
      setToken('')
    },
  },
})
