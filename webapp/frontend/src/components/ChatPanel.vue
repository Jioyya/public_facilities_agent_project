<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Promotion, Close } from '@element-plus/icons-vue'
import type { Feature } from 'geojson'
import { api, type ChatAction, type ChatResponse, type ChatWidget } from '../api/client'
import { useAppStore } from '../stores/app'
import { useAuthStore } from '../stores/auth'
import { useMapStore } from '../stores/map'
import { useJobStore } from '../stores/job'
import { useUiStore } from '../stores/ui'
import ChartBase from './charts/ChartBase.vue'

interface ChatMsg {
  role: 'user' | 'assistant'
  text: string
  degraded?: boolean
  actions?: ChatAction[]
  widgets?: ChatWidget[]
}

const appStore = useAppStore()
const auth = useAuthStore()
const mapStore = useMapStore()
const jobStore = useJobStore()
const uiStore = useUiStore()

const open = computed({
  get: () => uiStore.chatOpen,
  set: (v: boolean) => (uiStore.chatOpen = v),
})

// 拖拽调节宽度（左边缘手柄）
let dragState: { startX: number; startW: number } | null = null
function startResize(e: MouseEvent) {
  dragState = { startX: e.clientX, startW: uiStore.chatWidth }
  const move = (ev: MouseEvent) => {
    if (!dragState) return
    uiStore.setChatWidth(dragState.startW + (dragState.startX - ev.clientX))
  }
  const up = () => {
    dragState = null
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}

const input = ref('')
const busy = ref(false)
const WELCOME: ChatMsg = {
  role: 'assistant',
  text: '你好！我是平台 AI 助手。可以问我诊断结果（如"洪山区小学覆盖最差的是哪个街道"），'
    + '也可以让我直接运行优化（如"帮蔡甸街道跑一次小学优化"）——'
    + '访客每日可试用 3 次，注册登录后每日 20 次。',
}
const messages = ref<ChatMsg[]>([WELCOME])

// ---- 历史记忆：登录用户走数据库（跨设备），访客走 localStorage ----

let historyLoaded = false

async function bootstrapHistory() {
  if (auth.isLoggedIn) {
    try {
      const h = await api.chatHistory()
      if (h.messages.length) {
        messages.value = [
          WELCOME,
          { role: 'assistant', text: `📂 已加载 ${h.messages.length} 条历史对话（与账号绑定，跨设备可见）` },
          ...h.messages.map((m) => ({ role: m.role, text: m.text, widgets: m.widgets })),
        ]
        scrollBottom()
        return
      }
    } catch { /* 网络失败保持默认 */ }
    messages.value = [WELCOME]
  } else {
    const saved = localStorage.getItem('webapp_chat_guest')
    if (saved) {
      try { messages.value = JSON.parse(saved) } catch { messages.value = [WELCOME] }
    }
  }
}

watch(
  () => [auth.isLoggedIn, open.value],
  ([loggedIn, o]) => {
    if (historyLoaded && !loggedIn) return
    if (loggedIn || o) {
      historyLoaded = true
      void bootstrapHistory()
    }
  },
  { immediate: true },
)

function persistGuest() {
  if (!auth.isLoggedIn) {
    localStorage.setItem('webapp_chat_guest', JSON.stringify(messages.value.slice(-60)))
  }
}

// ---- 会话管理：每次打开=新会话；右上角历史面板可查看/删除 ----

const sessionId = ref('')
const showSessions = ref(false)
const sessions = ref<{ session_id: string; preview: string; n_msgs: number; last_at: string }[]>([])
const sessionsLoading = ref(false)

async function loadSessions() {
  if (!auth.isLoggedIn) return
  sessionsLoading.value = true
  try {
    const resp = await fetch('/api/assistant/sessions', {
      headers: { Authorization: `Bearer ${auth.token}` },
    })
    const data = await resp.json()
    sessions.value = data.sessions ?? []
  } catch {
    sessions.value = []
  } finally {
    sessionsLoading.value = false
  }
}

watch(showSessions, (v) => { if (v) void loadSessions() })

// 点击悬浮面板与其他区域时自动关闭历史对话
function onDocClick(e: MouseEvent) {
  const t = e.target as HTMLElement
  if (showSessions.value && !t.closest('.sessions-panel') && !t.closest('.chat-header-right')) {
    showSessions.value = false
  }
}
onMounted(() => document.addEventListener('mousedown', onDocClick))
onUnmounted(() => document.removeEventListener('mousedown', onDocClick))

function newConversation() {
  messages.value = [WELCOME]
  sessionId.value = ''
  showSessions.value = false
  persistGuest()
}

async function openSession(sid: string) {
  try {
    const resp = await fetch(`/api/assistant/history?session_id=${encodeURIComponent(sid)}`, {
      headers: { Authorization: `Bearer ${auth.token}` },
    })
    const data = await resp.json()
    sessionId.value = sid
    showSessions.value = false
    if (data.messages?.length) {
      messages.value = [WELCOME, { role: 'assistant', text: '📂 已加载该次对话' },
        ...data.messages.map((m: { role: 'user' | 'assistant'; text: string; widgets?: ChatWidget[] }) =>
          ({ role: m.role, text: m.text, widgets: m.widgets ?? [] }))]
      scrollBottom()
    } else {
      messages.value = [WELCOME]
    }
  } catch {
    ElMessage.error('加载历史对话失败')
  }
}

async function deleteSession(sid: string) {
  try {
    await fetch(`/api/assistant/session/${sid}`, { method: 'DELETE', headers: { Authorization: `Bearer ${auth.token}` } })
    sessions.value = sessions.value.filter((s) => s.session_id !== sid)
    if (sessionId.value === sid) newConversation()
    ElMessage.success('该次对话已删除')
  } catch {
    ElMessage.error('删除失败')
  }
}

const PRESETS = [
  '全市小学问题最严重的街道有哪些？',
  '蔡甸街道的优化方案是什么？',
  '江夏区中学诊断情况怎么样？',
]

// LLM 输出的 markdown 符号净化（** 加粗 / - 列表 / | 表格 等）
function cleanAiText(t: string): string {
  return t
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/^\s*#{1,6}\s+/gm, '')
    .replace(/^\s*[-*•]\s+/gm, '· ')
    .replace(/^\s*\|.*\|\s*$/gm, '')
    .replace(/`/g, '')
    .replace(/\n{3,}/g, '\n\n')
}

// AI 提交的优化任务：完成后直接在对话里展示结果卡片
async function trackChatJob(jobId: string, label: string) {
  const pending = messages.value.push({
    role: 'assistant',
    text: `⏳ ${label} 已提交（任务 ${jobId}），计算中… 完成后结果会直接展示在这里。`,
  })
  scrollBottom()
  for (;;) {
    await new Promise((r) => setTimeout(r, 3000))
    let job
    try {
      job = await api.getJob(jobId)
    } catch {
      continue
    }
    if (job.status === 'done') {
      try {
        const result = await api.getResult(jobId)
        const rows = result.kind === 'optimize' ? (result.rows ?? []) : []
        // 替换 pending 提示为完成卡片
        const idx = pending - 1
        if (messages.value[idx]?.text.startsWith('⏳')) {
          messages.value.splice(idx, 1)
        }
        const best = rows.find((r) => r.method === 'rules_nsga2') ?? rows[0]
        if (best) {
          mapStore.selectStreet(best.street)
          mapStore.streetViewMode = 'opt'
        }
        messages.value.push({
          role: 'assistant',
          text: `✅ ${label} 已完成`,
          widgets: rows.length
            ? [{
                type: 'opt_compare',
                title: `优化结果 · ${best.street} · ${best.facility_type} · ${best.method}`,
                street: best.street,
                facility: best.facility_type,
                method: best.method,
                metricNote: '覆盖率/基尼/脆弱覆盖（优化前后）',
                jobId,
                rows: rows.map((r) => ({
                  method: r.method, n_new: r.n_new,
                  before_coverage: r.before_coverage, after_coverage: r.after_coverage,
                  before_gini: r.before_gini, after_gini: r.after_gini,
                })),
              }]
            : [],
        })
        if (auth.isLoggedIn) {
          const last = messages.value[messages.value.length - 1]
          void api.chatHistoryAdd('assistant', last.text, last.widgets, sessionId.value || undefined)
        }
        persistGuest()
        void jobStore.refresh()
        scrollBottom()
      } catch {
        messages.value.push({ role: 'assistant', text: `任务 ${jobId} 已完成，但结果读取失败，请在任务中心查看。` })
        scrollBottom()
      }
      return
    }
    if (job.status === 'failed' || job.status === 'cancelled') {
      const idx = pending - 1
      if (messages.value[idx]?.text.startsWith('⏳')) {
        messages.value.splice(idx, 1)
      }
      messages.value.push({
        role: 'assistant',
        text: `⚠️ ${label} ${job.status === 'failed' ? '失败' : '已取消'}：${job.error ?? ''}`,
      })
      scrollBottom()
      return
    }
  }
}

async function send(text?: string) {
  const q = (text ?? input.value).trim()
  if (!q || busy.value) return
  input.value = ''
  messages.value.push({ role: 'user', text: q })
  busy.value = true
  scrollBottom()
  try {
    const resp: ChatResponse = await api.chat(q, {
      selected_street: mapStore.selectedStreet,
      facility_type: mapStore.ftype,
      metric: mapStore.metric,
    })
    messages.value.push({
      role: 'assistant', text: resp.answer, degraded: resp.degraded,
      actions: resp.actions, widgets: resp.widgets ?? [],
    })
    if (resp.session_id) sessionId.value = resp.session_id
    for (const a of resp.actions) {
      if (a.type === 'fly' && a.street) {
        // 问答涉及的街道：地图飞行定位 + 街道详情卡片并排展示
        mapStore.selectStreet(a.street)
      }
      if (a.type === 'job' && a.job_id) {
        if (a.street) mapStore.selectStreet(a.street)
        void jobStore.refresh()
        void trackChatJob(a.job_id, '在线优化')
      }
    }
  } catch (e) {
    messages.value.push({
      role: 'assistant',
      text: e instanceof Error ? `请求失败：${e.message}` : '请求失败，请稍后重试。',
    })
  } finally {
    busy.value = false
    persistGuest()
    scrollBottom()
  }
}

function scrollBottom() {
  void nextTick(() => {
    const el = document.querySelector('.chat-messages')
    if (el) el.scrollTop = el.scrollHeight
  })
}

// ---- 图表卡片渲染 ---------------------------------------------------------

const RADAR_DIMS = [
  { name: '可达性', key: 'access_gap' },
  { name: '品质', key: 'quality_gap' },
  { name: '规模', key: 'scale_gap' },
  { name: '脆弱覆盖', key: 'vulnerable_coverage' },
]

const radarOption = (w: ChatWidget) => ({
  radar: {
    indicator: RADAR_DIMS.map((d) => ({ name: d.name, max: 1 })),
    radius: '62%',
  },
  series: [{
    type: 'radar',
    data: [{ value: RADAR_DIMS.map((d) => Math.max(0, 1 - (w.values?.[d.key] ?? 0))) }],
    areaStyle: { opacity: 0.25 },
    color: '#409eff',
  }],
  tooltip: {},
})

async function showWidgetSites(w: ChatWidget) {
  if (!w.jobId) return
  try {
    const result = await api.getResult(w.jobId)
    const rows = result.kind === 'optimize' ? (result.rows ?? []) : []
    const features: Feature[] = []
    for (const r of rows) {
      if (r.method !== 'rules_nsga2') continue
      for (const p of r.points) {
        features.push({
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [p.lon, p.lat] },
          properties: { street: r.street, facility_type: r.facility_type, method: r.method },
        })
      }
    }
    mapStore.webSiteFeatures = features
    mapStore.showWebSites = true
    if (w.street) mapStore.selectStreet(w.street)
    ElMessage.success(`已上图 ${features.length} 个 web 实验选址点`)
  } catch {
    ElMessage.error('选址点数据读取失败')
  }
}

const optCompareOption = (w: ChatWidget) => ({
  grid: { left: 44, right: 12, top: 26, bottom: 30 },
  legend: { top: 0, textStyle: { fontSize: 10 } },
  xAxis: { type: 'category', data: (w.rows ?? []).map((r) => r.method), axisLabel: { fontSize: 10 } },
  yAxis: { type: 'value', max: 1 },
  series: [
    { name: '优化前', type: 'bar', data: (w.rows ?? []).map((r) => r.before_coverage), itemStyle: { color: '#909399' } },
    { name: '优化后', type: 'bar', data: (w.rows ?? []).map((r) => r.after_coverage), itemStyle: { color: '#409eff' } },
  ],
  tooltip: { trigger: 'axis' },
})
</script>

<template>
  <div
    v-show="open"
    class="chat-dock"
    :style="{ width: uiStore.chatWidth + 'px', paddingTop: uiStore.opsCard === 'jobs' ? '292px' : '0' }"
  >
    <!-- 任务中心与 AI 助手之间的分割线 -->
    <div v-if="uiStore.opsCard === 'jobs'" class="ops-divider" />
    <div class="resize-handle" @mousedown="startResize" />
    <div class="chat-header">
      <span class="chat-title">AI 助手</span>
      <div class="chat-header-right">
        <el-tag v-if="!appStore.assistantEnabled" size="small" type="info">离线模式</el-tag>
        <el-button size="small" text type="primary" @click="newConversation">新对话</el-button>
        <el-button v-if="auth.isLoggedIn" size="small" text @click="showSessions = !showSessions">历史</el-button>
        <el-button text circle @click="open = false"><el-icon><Close /></el-icon></el-button>
      </div>
    </div>

    <!-- 会话列表面板 -->
    <div v-if="showSessions" class="sessions-panel">
      <div v-if="!auth.isLoggedIn" class="sessions-empty">登录后可查看历史对话（按账号保存）</div>
      <template v-else>
        <div v-loading="sessionsLoading" class="sessions-list">
          <div v-if="!sessions.length" class="sessions-empty">暂无历史对话</div>
          <div v-for="s in sessions" :key="s.session_id" class="session-row" @click="openSession(s.session_id)">
            <div class="session-main">
              <div class="session-preview">{{ s.preview }}</div>
              <div class="session-meta">{{ s.n_msgs }} 条 · {{ s.last_at.slice(0, 16).replace('T', ' ') }}</div>
            </div>
            <el-button text type="danger" size="small" @click.stop="deleteSession(s.session_id)">删除</el-button>
          </div>
        </div>
      </template>
    </div>

    <div class="chat-messages">
      <div
        v-for="(m, i) in messages"
        :key="i"
        :class="['chat-msg', m.role === 'user' ? 'msg-user' : 'msg-bot']"
      >
        <div class="msg-body">
          <div class="bubble">
            <div class="msg-text">{{ cleanAiText(m.text) }}</div>
            <div v-if="m.degraded" class="degraded-tag">离线模式（LLM 断供，确定性问答兜底）</div>
            <!-- 图表卡片融合在消息内部 -->
            <div v-if="m.widgets?.length" class="widget-stack">
              <div v-for="(w, wi) in m.widgets" :key="wi" class="widget-card">
                <div class="widget-title">{{ w.title }}</div>
                <ChartBase v-if="w.type === 'radar'" :option="radarOption(w)" height="170px" />
                <div v-if="w.type === 'radar'" class="widget-facts">
                  <span>覆盖 <b>{{ ((w.coverage ?? 0) * 100).toFixed(1) }}%</b></span>
                  <span>基尼 <b>{{ w.gini?.toFixed(2) }}</b></span>
                  <span>CDI <b>{{ w.cdi?.toFixed(3) }}</b></span>
                  <el-tag size="small" :type="w.severity === 'critical' ? 'danger' : w.severity === 'high' ? 'warning' : 'info'" round>{{ w.severity }}</el-tag>
                </div>
                <ChartBase v-if="w.type === 'opt_compare'" :option="optCompareOption(w)" height="150px" />
                <div v-if="w.type === 'opt_compare'" class="widget-labels">
                  <el-tag size="small" type="primary">{{ w.method ?? '—' }}</el-tag>
                  <el-tag size="small" type="info">{{ w.facility ?? '—' }}</el-tag>
                  <el-tag size="small">{{ w.metricNote ?? '覆盖率（优化前后）' }}</el-tag>
                </div>
                <el-table v-if="w.type === 'opt_compare'" :data="w.rows" size="small" class="widget-table">
                  <el-table-column prop="method" label="方法" width="95" />
                  <el-table-column prop="n_new" label="新增" width="50" align="right" />
                  <el-table-column label="覆盖率(前→后)">
                    <template #default="{ row }">
                      {{ ((row.before_coverage ?? 0) * 100).toFixed(1) }}% → {{ ((row.after_coverage ?? 0) * 100).toFixed(1) }}%
                    </template>
                  </el-table-column>
                  <el-table-column label="基尼(前→后)" width="105" align="right">
                    <template #default="{ row }">{{ row.before_gini?.toFixed(2) }} → {{ row.after_gini?.toFixed(2) }}</template>
                  </el-table-column>
                </el-table>
                <div v-if="w.type === 'opt_compare'" class="widget-actions">
                  <el-button v-if="w.street" text type="primary" size="small" @click="mapStore.selectStreet(w.street)">
                    在地图中定位 {{ w.street }}
                  </el-button>
                  <el-button v-if="w.jobId" text type="success" size="small" @click="showWidgetSites(w)">
                    选址点上图
                  </el-button>
                </div>
                <el-table
                  v-if="w.type === 'top_table'"
                  :data="w.rows"
                  size="small"
                  class="widget-table click-table"
                  @row-click="(row: { street?: string }) => row.street && mapStore.selectStreet(row.street)"
                >
                  <el-table-column prop="street" label="街道" min-width="95" show-overflow-tooltip />
                  <el-table-column prop="type" label="类型" width="70" show-overflow-tooltip />
                  <el-table-column label="覆盖" width="60" align="right">
                    <template #default="{ row }">{{ ((row.coverage ?? 0) * 100).toFixed(1) }}%</template>
                  </el-table-column>
                  <el-table-column label="CDI" width="55" align="right">
                    <template #default="{ row }">{{ row.cdi?.toFixed(2) }}</template>
                  </el-table-column>
                  <el-table-column prop="severity" label="严重度" width="78" align="center" />
                </el-table>
                <el-button
                  v-if="w.street && w.type === 'radar'"
                  text type="primary" size="small" class="widget-link"
                  @click="mapStore.selectStreet(w.street)"
                >在地图中定位 {{ w.street }}</el-button>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div v-if="busy" class="chat-msg msg-bot">
        <div class="bubble typing">思考中…</div>
      </div>
    </div>

    <div class="presets">
      <el-button v-for="p in PRESETS" :key="p" size="small" plain @click="send(p)">{{ p }}</el-button>
    </div>

    <div class="chat-input">
      <el-input
        v-model="input"
        placeholder="输入问题，回车发送"
        :disabled="busy"
        @keydown.enter="send()"
      />
      <el-button type="primary" :icon="Promotion" :disabled="busy" @click="send()" />
    </div>
  </div>
</template>

<style scoped>
.ops-divider {
  height: 1px;
  background: var(--el-border-color);
  margin: 0 -14px 8px;
  flex-shrink: 0;
}
.chat-dock {
  height: 100%;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-left: 1px solid var(--el-border-color-light);
  padding: 12px 14px;
  box-sizing: border-box;
  position: relative;
}
.resize-handle {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 6px;
  cursor: col-resize;
  z-index: 5;
}
.resize-handle:hover {
  background: rgba(64, 158, 255, 0.25);
}
.chat-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 700;
  font-size: 14px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.chat-header-right {
  display: flex;
  align-items: center;
  gap: 8px;
}
.chat-messages {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 10px 2px;
}
.chat-msg {
  display: flex;
}
.msg-user {
  justify-content: flex-end;
}
.msg-bot {
  justify-content: flex-start;
}
.bubble {
  max-width: 88%;
  padding: 8px 12px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
}
.msg-body {
  max-width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.widget-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
  max-width: 88%;
}
.widget-card {
  background: #fff;
  border: 1px solid var(--el-border-color-light);
  border-radius: 10px;
  padding: 8px 10px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
}
.click-table :deep(tr) {
  cursor: pointer;
}
.widget-title {
  font-size: 12px;
  font-weight: 700;
  color: #303133;
  margin-bottom: 4px;
}
.widget-facts {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: #606266;
  margin-top: 2px;
}
.widget-facts b {
  color: #303133;
}
.widget-table {
  margin-top: 6px;
}
.widget-link {
  margin-top: 4px;
  padding-left: 0;
}
.widget-labels {
  display: flex;
  gap: 4px;
  margin-top: 4px;
  flex-wrap: wrap;
}
.widget-actions {
  display: flex;
  gap: 8px;
  margin-top: 2px;
}
.sessions-panel {
  position: absolute;
  top: 44px;
  right: 10px;
  width: 300px;
  max-height: 300px;
  overflow-y: auto;
  z-index: 20;
  border: 1px solid var(--el-border-color-light);
  border-radius: 10px;
  background: #fff;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.15);
}
.sessions-empty {
  font-size: 12px;
  color: #909399;
  text-align: center;
  padding: 12px;
}
.sessions-list {
  display: flex;
  flex-direction: column;
}
.session-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px 10px;
  cursor: pointer;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.session-row:hover {
  background: #f0f7ff;
}
.session-main {
  flex: 1;
  min-width: 0;
}
.session-preview {
  font-size: 12px;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.session-meta {
  font-size: 11px;
  color: #909399;
  margin-top: 2px;
}
.msg-user .bubble {
  background: #409eff;
  color: #fff;
}
.msg-bot .bubble {
  background: #f4f4f5;
  color: #303133;
}
.degraded-tag {
  margin-top: 6px;
  font-size: 11px;
  color: #909399;
}
.typing {
  color: #909399;
}
.presets {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  margin: 8px 0;
  border-top: 1px solid var(--el-border-color-lighter);
  padding-top: 8px;
}
.chat-input {
  display: flex;
  gap: 8px;
}
</style>
