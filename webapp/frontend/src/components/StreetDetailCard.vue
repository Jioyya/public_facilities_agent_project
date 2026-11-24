<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Close } from '@element-plus/icons-vue'
import { useAppStore } from '../stores/app'
import { useAuthStore } from '../stores/auth'
import { useMapStore, SEVERITY_TAG } from '../stores/map'
import { useUiStore } from '../stores/ui'
import type { RuleAuditItem, RuleDetail } from '../api/client'
import { staticData, type LoopRow, type OptimizationRow } from '../api/data'
import ChartBase from './charts/ChartBase.vue'

const appStore = useAppStore()
const auth = useAuthStore()
const mapStore = useMapStore()
const uiStore = useUiStore()
const close = () => mapStore.selectStreet(null)

// 视图模式：默认诊断结果（执行优化/查看选址点后自动切到优化结果）
const viewMode = computed({
  get: () => mapStore.streetViewMode,
  set: (v: 'diag' | 'opt') => (mapStore.streetViewMode = v),
})

// ---- 卡片几何拖拽：头部移动 / 左缘调宽 / 底缘调高 ----
let moveState: { sx: number; sy: number; sl: number; st: number } | null = null
function startMove(e: MouseEvent) {
  if ((e.target as HTMLElement).closest('button')) return
  moveState = { sx: e.clientX, sy: e.clientY, sl: uiStore.streetLeftEff, st: uiStore.streetT }
  const move = (ev: MouseEvent) => {
    if (!moveState) return
    uiStore.setStreetGeom({
      l: moveState.sl + (ev.clientX - moveState.sx),
      t: moveState.st + (ev.clientY - moveState.sy),
    })
  }
  const up = () => {
    moveState = null
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}

let wState: { sx: number; sw: number } | null = null
function startResizeW(e: MouseEvent) {
  e.stopPropagation()
  wState = { sx: e.clientX, sw: uiStore.streetW }
  const move = (ev: MouseEvent) => {
    if (!wState) return
    uiStore.setStreetGeom({ w: wState.sw - (ev.clientX - wState.sx) })
  }
  const up = () => {
    wState = null
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}

let hState: { sy: number; sh: number } | null = null
function startResizeH(e: MouseEvent) {
  e.stopPropagation()
  if (uiStore.streetH === 0) {
    // 从自动高度切换为固定高度：以当前可视高度为基准
    uiStore.setStreetGeom({ h: window.innerHeight - uiStore.streetT - 60 })
  }
  hState = { sy: e.clientY, sh: uiStore.streetH || 600 }
  const move = (ev: MouseEvent) => {
    if (!hState) return
    uiStore.setStreetGeom({ h: hState.sh + (ev.clientY - hState.sy) })
  }
  const up = () => {
    hState = null
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}

const cardStyle = computed(() => ({
  left: uiStore.streetLeftEff + 'px',
  top: uiStore.streetT + 'px',
  width: uiStore.streetW + 'px',
  height: uiStore.streetH > 0 ? uiStore.streetH + 'px' : 'auto',
  maxHeight: `calc(100vh - ${uiStore.streetT + 20}px)`,
}))

const optRows = ref<OptimizationRow[]>([])
const loopRows = ref<LoopRow[]>([])
let optLoaded = false

async function ensureOptLoop() {
  if (!optLoaded) {
    const [opt, loop] = await Promise.all([staticData.optimization(), staticData.loop()])
    optRows.value = opt.rows
    loopRows.value = loop.rows
    optLoaded = true
  }
}

watch(() => mapStore.selectedStreet, (s) => { if (s) void ensureOptLoop() }, { immediate: true })

// ---- 规则引用溯源（后端可用时从库表取，含原始文本段落） ----
const ruleAudit = ref<RuleAuditItem[]>([])
const rulesDetail = ref<Record<string, RuleDetail>>({})
const showProvenance = ref(false)
const SOURCE_LABEL: Record<string, string> = {
  rule_binding: '规则库绑定（政策条款→约束）',
  diagnostic_relative: '诊断相对基准（非规则库条目）',
  rule_priorities: '规则优先级配置',
}

async function fetchProvenance(street: string, ftype: string) {
  ruleAudit.value = []
  rulesDetail.value = {}
  if (!appStore.backendOk) return
  try {
    const resp = await fetch(
      `/api/optimization/${encodeURIComponent(street)}/${encodeURIComponent(ftype)}`,
    )
    if (!resp.ok) return
    const data = await resp.json()
    const rulesRow = (data.rows ?? []).find((r: { method: string }) => r.method === 'rules_nsga2')
    if (rulesRow) {
      ruleAudit.value = rulesRow.rule_audit ?? []
      rulesDetail.value = rulesRow.rules ?? {}
    }
  } catch { /* 静态兜底：不展示溯源 */ }
}

watch(
  () => [mapStore.selectedStreet, mapStore.ftype],
  ([s, t]) => {
    if (s && t) void fetchProvenance(s as string, t as string)
  },
  { immediate: true },
)

const row = computed(() => mapStore.selectedRow)
const methodRows = computed(() =>
  optRows.value.filter(
    (r) => r.street_name === mapStore.selectedStreet && r.facility_type === mapStore.ftype,
  ),
)
const loopSeries = computed(() =>
  loopRows.value.filter(
    (r) => r.street_name === mapStore.selectedStreet && r.facility_type === mapStore.ftype,
  ),
)
const gapItems = computed(() => {
  if (!row.value) return []
  const r = row.value
  return [
    { label: '可达性缺口', value: r.access_gap },
    { label: '品质缺口', value: r.quality_gap },
    { label: '规模缺口', value: r.scale_gap },
  ]
})

// 严重度配色：值越差底色越红（goodWhenLow=false 时值越大越好，如脆弱覆盖）
function sevStyle(v: number, goodWhenLow = true) {
  const t = Math.max(0, Math.min(1, goodWhenLow ? v : 1 - v))
  const bg = t < 0.2 ? '#e8f8ee' : t < 0.4 ? '#f0f9e8' : t < 0.6 ? '#fef9e0' : t < 0.8 ? '#fdeadc' : '#fdecea'
  const c = t < 0.2 ? '#1d9f5c' : t < 0.4 ? '#5aa348' : t < 0.6 ? '#b88230' : t < 0.8 ? '#e0762f' : '#d64541'
  return { background: bg, color: c }
}

const radarOption = computed(() => {
  const r = row.value
  if (!r) return {}
  return {
    radar: {
      indicator: [
        { name: '可达性', max: 1 }, { name: '品质', max: 1 },
        { name: '规模', max: 1 }, { name: '脆弱覆盖', max: 1 },
      ],
      radius: '62%',
    },
    series: [{
      type: 'radar',
      data: [{
        value: [
          Math.max(0, 1 - r.access_gap),
          Math.max(0, 1 - r.quality_gap),
          Math.max(0, 1 - r.scale_gap),
          r.vulnerable_coverage,
        ],
      }],
      areaStyle: { opacity: 0.25 },
    }],
    tooltip: {},
  }
})

const beforeAfterOption = computed(() => {
  const rows = methodRows.value
  if (!rows.length) return {}
  return {
    grid: { left: 46, right: 14, top: 26, bottom: 36 },
    legend: { top: 0, textStyle: { fontSize: 11 } },
    xAxis: { type: 'category', data: rows.map((r) => r.method), axisLabel: { fontSize: 10 } },
    yAxis: { type: 'value', max: 1 },
    series: [
      { name: '优化前覆盖', type: 'bar', data: rows.map((r) => r.before_coverage), itemStyle: { color: '#909399' } },
      { name: '优化后覆盖', type: 'bar', data: rows.map((r) => r.after_coverage), itemStyle: { color: '#409eff' } },
    ],
    tooltip: { trigger: 'axis' },
  }
})

const loopOption = computed(() => {
  const rows = loopSeries.value
  if (!rows.length) return {}
  return {
    grid: { left: 42, right: 14, top: 26, bottom: 26 },
    legend: { top: 0, textStyle: { fontSize: 11 } },
    xAxis: { type: 'category', data: rows.map((r) => r.round_id) },
    yAxis: { type: 'value', max: 1 },
    series: [
      { name: '名义覆盖', type: 'line', data: rows.map((r) => r.coverage), smooth: true },
      { name: '有效覆盖(E2SFCA)', type: 'line', data: rows.map((r) => r.effective_coverage), smooth: true },
    ],
    tooltip: { trigger: 'axis' },
  }
})

// 优化结果卡展示的方法跟随新增选址点图层当前选中的方法
const activeMethodRow = computed(() =>
  methodRows.value.find((r) => r.method === mapStore.siteMethod) ?? methodRows.value[0] ?? null,
)

const siteCount = computed(() => {
  const r = methodRows.value.find((x) => x.method === mapStore.siteMethod)
  return r?.n_new ?? null
})
</script>

<template>
  <el-card
    v-if="mapStore.selectedStreet"
    class="street-card"
    :style="cardStyle"
    shadow="always"
    :body-style="{ padding: '12px 14px' }"
  >
    <div class="resize-w" @mousedown="startResizeW" />
    <div class="resize-h" @mousedown="startResizeH" />
    <div class="street-head" @mousedown="startMove">
      <span class="street-name">{{ mapStore.selectedStreet }}</span>
      <el-tag v-if="row" :type="SEVERITY_TAG[row.severity_overall] ?? 'info'" size="small" round>
        {{ row.severity_overall }}
      </el-tag>
      <span class="drag-hint">按住拖动</span>
      <el-button text circle size="small" style="margin-left: auto" @click="close">
        <el-icon><Close /></el-icon>
      </el-button>
    </div>
    <div class="county-line" v-if="row">{{ row.county }} · 诊断类型：{{ mapStore.ftype }}</div>

    <!-- 视图切换：诊断结果 / 优化结果（默认诊断） -->
    <div class="view-switch">
      <button :class="{ on: viewMode === 'diag' }" @click="viewMode = 'diag'">诊断结果</button>
      <button :class="{ on: viewMode === 'opt' }" @click="viewMode = 'opt'">优化结果</button>
    </div>

    <el-empty v-if="!row" description="该街道暂无诊断数据" :image-size="60" />
    <template v-else>
      <!-- 诊断结果视图 -->
      <template v-if="viewMode === 'diag'">
        <div class="metric-grid">
          <div class="metric-cell">
            <div class="metric-val">{{ (row.coverage_rate * 100).toFixed(1) }}%</div>
            <div class="metric-label">覆盖率</div>
          </div>
          <div class="metric-cell">
            <div class="metric-val">{{ row.accessibility_gini.toFixed(2) }}</div>
            <div class="metric-label">基尼系数</div>
          </div>
          <div class="metric-cell">
            <div class="metric-val">{{ (row.vulnerable_coverage * 100).toFixed(1) }}%</div>
            <div class="metric-label">脆弱覆盖</div>
          </div>
          <div class="metric-cell">
            <div class="metric-val">{{ row.avg_travel_time_min.toFixed(1) }} 分</div>
            <div class="metric-label">平均耗时</div>
          </div>
        </div>

        <el-descriptions :column="2" size="small" border class="gap-table">
          <el-descriptions-item v-for="g in gapItems" :key="g.label" :label="g.label">
            <span class="sev-chip" :style="sevStyle(g.value)">{{ g.value.toFixed(3) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="CDI 四维">
            <span class="sev-chip" :style="sevStyle(row.cdi_4d)">{{ row.cdi_4d.toFixed(3) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="首要短板">{{ row.primary_dimension }}</el-descriptions-item>
        </el-descriptions>

        <div class="sec-head">四维品质画像</div>
        <ChartBase :option="radarOption" height="180px" />

        <div class="sec-head">仿真闭环 R0→R2</div>
        <ChartBase v-if="loopSeries.length" :option="loopOption" height="180px" />
        <el-empty v-else description="无闭环仿真记录" :image-size="50" />
      </template>

      <!-- 优化结果视图 -->
      <template v-else>
        <el-alert
          v-if="!auth.isLoggedIn"
          type="info" :closable="false" style="margin-bottom: 10px"
          title="登录后可查看该街道的优化结果与规则引用溯源"
        />
        <el-card v-if="auth.isLoggedIn" class="opt-card" shadow="never">
          <div class="opt-card-title">优化结果卡 · {{ mapStore.ftype }} · 覆盖率/基尼/脆弱覆盖（优化前后）</div>
          <div class="opt-method-line">
            方法：
            <el-tag size="small" type="primary">{{ activeMethodRow?.method ?? '—' }}</el-tag>
            <el-tag size="small" type="info" style="margin-left: 4px">{{ mapStore.ftype }}</el-tag>
            <el-tag v-if="siteCount !== null" size="small" type="success" style="margin-left: 4px">
              新增 {{ siteCount }} 处
            </el-tag>
          </div>
          <ChartBase v-if="methodRows.length" :option="beforeAfterOption" height="170px" />
          <el-empty v-else description="该街道此类型无基线优化记录" :image-size="50" />

          <div v-if="ruleAudit.length" class="prov-block">
            <el-link type="primary" :underline="false" style="font-size: 12px" @click="showProvenance = !showProvenance">
              {{ showProvenance ? '收起' : '展开' }}规则引用溯源（{{ ruleAudit.length }} 项约束来源）
            </el-link>
            <div v-show="showProvenance" class="prov-list">
              <div v-for="(a, ai) in ruleAudit" :key="ai" class="prov-item">
                <div class="prov-line">
                  <el-tag size="small" :type="a.rule_id && a.rule_id !== '4_rules_applied' ? 'success' : 'info'">
                    {{ SOURCE_LABEL[a.source ?? ''] ?? (a.source ?? '未知来源') }}
                  </el-tag>
                  <span class="prov-metric">{{ a.target }} = {{ typeof a.value === 'number' ? a.value : JSON.stringify(a.value) }}</span>
                </div>
                <div v-if="a.rule_id && rulesDetail[a.rule_id]" class="prov-rule">
                  <div class="prov-rule-name">
                    {{ rulesDetail[a.rule_id].rule_name }}
                    <span class="prov-rule-req">{{ rulesDetail[a.rule_id].requirement_expr }} {{ rulesDetail[a.rule_id].unit }}</span>
                  </div>
                  <div class="prov-source">
                    出处：{{ rulesDetail[a.rule_id].source_title }}（{{ rulesDetail[a.rule_id].source_document_code }}）
                  </div>
                  <blockquote class="prov-quote">原文段落：{{ rulesDetail[a.rule_id].source_text }}</blockquote>
                </div>
                <div v-else-if="a.rule_id === '4_rules_applied'" class="prov-note">
                  规则优先级偏移被应用到求解目标
                </div>
              </div>
            </div>
          </div>
          <div v-else class="prov-none">规则引用溯源需后端连接（当前仅展示静态基线数值）</div>
        </el-card>
        <div class="opt-hint">新增选址点请在左侧工具箱执行优化后上图，或在图例中开启相应图层</div>
      </template>
    </template>
  </el-card>
</template>

<style scoped>
.street-card {
  position: absolute;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  z-index: 10;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.96);
  backdrop-filter: blur(6px);
  font-size: 12px;
}
.street-card :deep(.el-card__body) {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
.resize-w {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 6px;
  cursor: col-resize;
  z-index: 5;
}
.resize-w:hover {
  background: rgba(64, 158, 255, 0.25);
}
.resize-h {
  position: absolute;
  bottom: -3px;
  left: 0;
  right: 0;
  height: 6px;
  cursor: row-resize;
  z-index: 5;
}
.resize-h:hover {
  background: rgba(64, 158, 255, 0.25);
}
.drag-hint {
  font-size: 10px;
  color: #c0c4cc;
  margin-left: 6px;
}
.street-head {
  cursor: move;
  user-select: none;
}
.street-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.street-name {
  font-size: 15px;
  font-weight: 700;
}
.county-line {
  font-size: 12px;
  color: #909399;
  margin: 4px 0 10px;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  margin-bottom: 10px;
}
.metric-cell {
  text-align: center;
  background: #f5f7fa;
  border-radius: 6px;
  padding: 7px 2px;
}
.metric-val {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}
.metric-label {
  font-size: 11px;
  color: #909399;
  margin-top: 2px;
}
.gap-table {
  margin-bottom: 12px;
}
.sev-chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-weight: 600;
}
.view-switch {
  display: flex;
  gap: 0;
  border: 1.5px solid #409eff;
  border-radius: 8px;
  overflow: hidden;
  margin-bottom: 10px;
}
.view-switch button {
  flex: 1;
  border: none;
  background: #fff;
  padding: 6px 0;
  font-size: 12px;
  font-weight: 600;
  color: #606266;
  cursor: pointer;
  transition: all 0.15s;
}
.view-switch button.on {
  background: #409eff;
  color: #fff;
}
.opt-hint {
  font-size: 11px;
  color: #909399;
  margin-top: 10px;
}
.sec-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 700;
  color: #303133;
  margin: 14px 0 6px;
}
.sec-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.opt-card {
  border: 1.5px solid #d9ecff;
  border-radius: 10px;
  margin-top: 4px;
}
.opt-card :deep(.el-card__body) {
  padding: 10px 12px;
}
.opt-card-title {
  font-size: 13px;
  font-weight: 700;
  color: #303133;
  margin-bottom: 6px;
}
.opt-method-line {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #606266;
  margin-bottom: 6px;
}
.prov-block {
  margin-top: 8px;
  border-top: 1px dashed var(--el-border-color-lighter);
  padding-top: 6px;
}
.prov-list {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.prov-item {
  background: #fafcff;
  border-radius: 6px;
  padding: 6px 8px;
}
.prov-line {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}
.prov-metric {
  color: #303133;
}
.prov-rule {
  margin-top: 4px;
}
.prov-rule-name {
  font-size: 12px;
  font-weight: 600;
  color: #2f6fdb;
}
.prov-rule-req {
  font-weight: 400;
  color: #606266;
  margin-left: 6px;
}
.prov-source {
  font-size: 11px;
  color: #909399;
  margin-top: 2px;
}
.prov-quote {
  margin: 4px 0 0;
  padding: 4px 8px;
  border-left: 3px solid #d9ecff;
  background: #fff;
  font-size: 11px;
  color: #606266;
  line-height: 1.6;
}
.prov-note {
  font-size: 11px;
  color: #909399;
  margin-top: 2px;
}
.prov-none {
  font-size: 11px;
  color: #c0c4cc;
  margin-top: 8px;
}
</style>
