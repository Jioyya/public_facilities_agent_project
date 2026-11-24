<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import type { Feature } from 'geojson'
import { api, type ComputeResult, type DiagnosisSearchRow, type JobView, type OptimizeResultRow } from '../../api/client'
import { staticData } from '../../api/data'
import { useAppStore } from '../../stores/app'
import { useAuthStore } from '../../stores/auth'
import { useJobStore } from '../../stores/job'
import { useMapStore, SEVERITY_TAG } from '../../stores/map'
import ProvenanceBlock from '../ProvenanceBlock.vue'

const appStore = useAppStore()
const auth = useAuthStore()
const mapStore = useMapStore()
const jobStore = useJobStore()

const TOOL_NAV = [
  { key: 'search', label: '条件检索' },
  { key: 'optimize', label: '提交优化' },
  { key: 'rules', label: '规则工具' },
]
const active = ref('search')

const SEVERITIES = ['critical', 'high', 'medium', 'low']

// ============ 条件检索 ============
const sForm = reactive({
  street_like: '', county: '', severity: [] as string[],
  min_coverage: undefined as number | undefined, max_coverage: undefined as number | undefined,
  order_by: 'cdi_4d',
})
const sRows = ref<DiagnosisSearchRow[]>([])
const sTotal = ref(0)
const sLoading = ref(false)
const sSearched = ref(false)

async function doSearch() {
  sLoading.value = true
  try {
    const resp = await api.searchDiagnosis({
      street_like: sForm.street_like || undefined, county: sForm.county || undefined,
      type: mapStore.ftype,
      severity: sForm.severity.join(',') || undefined,
      min_coverage: sForm.min_coverage, max_coverage: sForm.max_coverage,
      order_by: sForm.order_by,
      order: sForm.order_by === 'severity_overall' ? 'asc' : 'desc', limit: 500,
    })
    sRows.value = resp.rows
    sTotal.value = resp.total
    sSearched.value = true
  } catch {
    const payload = await staticData.diagnosis()
    const all: DiagnosisSearchRow[] = (payload.types[mapStore.ftype] ?? []) as DiagnosisSearchRow[]
    sRows.value = all
      .filter((r) => !sForm.county || r.county === sForm.county)
      .filter((r) => !sForm.street_like || r.street_name.includes(sForm.street_like))
      .filter((r) => sForm.severity.length === 0 || sForm.severity.includes(r.severity_overall))
      .filter((r) => sForm.min_coverage === undefined || r.coverage_rate >= sForm.min_coverage)
      .filter((r) => sForm.max_coverage === undefined || r.coverage_rate <= sForm.max_coverage)
      .sort((a, b) => b.cdi_4d - a.cdi_4d)
      .slice(0, 500)
    sTotal.value = sRows.value.length
    sSearched.value = true
    ElMessage.warning('后端不可达，已使用本地静态数据过滤')
  } finally {
    sLoading.value = false
  }
}

function locateSearch(row: DiagnosisSearchRow) {
  mapStore.selectStreet(row.street_name)
}

function exportCsv() {
  if (!sRows.value.length) return
  if (!auth.isLoggedIn) {
    ElMessage.warning('导出 CSV 需要登录（右上角登录/注册）')
    return
  }
  const headers = ['街道', '区县', '设施类型', '情景', '总人口', '适龄人口', '设施总数',
    '覆盖率', '平均耗时(min)', '基尼', '脆弱覆盖', '可达缺口', '品质缺口', '规模缺口',
    '底线违规', 'CDI四维', '首要短板', '严重度']
  const lines = [headers.join(',')]
  for (const r of sRows.value) {
    lines.push([r.street_name, r.county, r.facility_type, r.scenario_type, r.total_pop, r.child_pop,
      r.facility_count, r.coverage_rate, r.avg_travel_time_min, r.accessibility_gini,
      r.vulnerable_coverage, r.access_gap, r.quality_gap, r.scale_gap, r.bottomline_count,
      r.cdi_4d, r.primary_dimension, r.severity_overall].join(','))
  }
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `诊断检索_${sRows.value.length}行.csv`
  a.click()
  URL.revokeObjectURL(a.href)
}

// ============ 提交优化 ============
const OPT_METHODS = [
  { key: 'greedy', label: '贪心 Greedy' },
  { key: 'nsga2', label: 'NSGA-II' },
  { key: 'rules_nsga2', label: '规则+NSGA-II（推荐）' },
]
const oForm = reactive({ county: '', street: '', methods: ['rules_nsga2', 'nsga2'] as string[] })
watch(() => mapStore.selectedStreet, (s) => { if (s) { oForm.county = ''; oForm.street = s } }, { immediate: true })

const streetOptions = computed(() => {
  const pool = oForm.county
    ? appStore.streets.filter((s) => s.county === oForm.county)
    : appStore.streets
  return pool.map((s) => s.street)
})

watch(oForm, () => {
  if (oForm.street && oForm.county) {
    if (!streetOptions.value.includes(oForm.street)) oForm.street = ''
  }
})

const oSubmitting = ref(false)
const oJob = ref<JobView | null>(null)
const oJobId = ref('')
const oRows = ref<OptimizeResultRow[]>([])
const oRowsJobId = ref('')
const quota = ref<{ kind: string; used: number; limit: number; remaining: number } | null>(null)
const guestQuotaLine = computed(() =>
  quota.value ? `今日额度：${quota.value.used}/${quota.value.limit} 次` : '')

async function refreshQuota() {
  try { quota.value = await api.getQuota() } catch { quota.value = null }
}
watch(active, (v) => {
  if (v === 'optimize') { void refreshQuota(); void resumeLatestDone() }
  if (v === 'rules') void loadThemes()
})

// 读取任务结果（连续失败 3 次后提示并放弃）
let resultFailCount = 0
async function loadOptResult(jobId: string): Promise<boolean> {
  try {
    const resp: ComputeResult = await api.getResult(jobId)
    oRows.value = resp.rows ?? []
    oRowsJobId.value = jobId
    resultFailCount = 0
    return oRows.value.length > 0
  } catch {
    resultFailCount++
    if (resultFailCount >= 3) {
      ElMessage.error('结果读取失败，请在任务中心查看')
      return true
    }
    return false
  }
}

// 切 tab 回来时恢复最近一次已完成优化的结果展示
async function resumeLatestDone() {
  if (oRows.value.length || (oJob.value && ['queued', 'running'].includes(oJob.value.status))) return
  await jobStore.refresh()
  const done = jobStore.jobs.find((j) => j.type === 'optimize' && j.status === 'done')
  if (done) {
    oJob.value = done
    oJobId.value = done.id
    await loadOptResult(done.id)
  }
}
onMounted(() => { void resumeLatestDone() })

async function submitOptimize() {
  if (!oForm.street) { ElMessage.warning('请选择街道'); return }
  if (!oForm.methods.length) { ElMessage.warning('至少选择一种求解方法'); return }
  oSubmitting.value = true
  try {
    const resp = await api.submitOptimize(oForm.street, mapStore.ftype, oForm.methods)
    void refreshQuota()
    oJobId.value = resp.job_id
    oRows.value = []
    resultFailCount = 0
    oJob.value = { id: resp.job_id, type: 'optimize', status: 'queued', progress: 0, total: 4,
      stage: '排队中', error: null, username: null, params: {}, created_at: '', finished_at: null }
    ElMessage.success(`任务已提交（${resp.job_id}）`)
    pollOptimize(resp.job_id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '提交失败')
  } finally {
    oSubmitting.value = false
  }
}

async function pollOptimize(jobId: string) {
  let doneAttempts = 0
  for (;;) {
    await new Promise((r) => setTimeout(r, 2500))
    if (oJobId.value !== jobId) return
    try {
      const j = await api.getJob(jobId)
      oJob.value = j
      jobStore.refresh()
      if (j.status === 'done') {
        const got = await loadOptResult(jobId)
        if (got) {
          // 完成后地图跳转到优化街道 + 街道卡片切换到优化结果
          if (oRows.value.length) {
            mapStore.selectStreet(oRows.value[0].street)
            mapStore.streetViewMode = 'opt'
          }
          return
        }
        if (++doneAttempts >= 5) {
          ElMessage.error('结果读取失败，请在任务中心查看')
          return
        }
      }
      if (j.status === 'failed' || j.status === 'cancelled') return
    } catch { /* 网络抖动重试 */ }
  }
}

const percent = (v: number | null | undefined) =>
  v === null || v === undefined ? '-' : `${(v * 100).toFixed(1)}%`

function showOptOnMap() {
  mapStore.streetViewMode = 'opt'
  const features: Feature[] = []
  for (const r of oRows.value) {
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
  ElMessage.success(`已上图 ${features.length} 个 web 实验选址点`)
}

// ============ 规则工具 ============
const rTab = ref('browse')
const rForm = reactive({ type_level3: '', theme: '', review_status: '' })
interface RuleRow {
  rule_id: string; rule_name: string; metric_name: string; requirement_expr: string
  unit: string; evaluation_scope: string; review_status: string; source_document_code: string
}
const ruleRows = ref<RuleRow[]>([])
const ruleTotal = ref(0)
const rBrowsing = ref(false)
const themes = ref<{ theme: string; n_rules: number }[]>([])

async function loadThemes() {
  if (themes.value.length) return
  try {
    const resp = await fetch('/api/rules/themes')
    const data = await resp.json()
    themes.value = data.themes ?? []
  } catch { /* 忽略 */ }
}

async function browseRules() {
  rBrowsing.value = true
  try {
    const qs = new URLSearchParams()
    if (rForm.type_level3) qs.set('type_level3', rForm.type_level3)
    if (rForm.theme) qs.set('metric', rForm.theme)
    if (rForm.review_status) qs.set('review_status', rForm.review_status)
    qs.set('limit', '200')
    const resp = await fetch(`/api/rules?${qs.toString()}`)
    const data = await resp.json()
    ruleRows.value = data.rows ?? []
    ruleTotal.value = data.total ?? 0
  } catch {
    ElMessage.error('规则库查询失败')
  } finally {
    rBrowsing.value = false
  }
}

const iForm = reactive({ title: '', text: '' })
interface Clause { idx: number; text: string; status: string }
const draftClauses = ref<Clause[]>([])
const draftId = ref<number | null>(null)
const iLoading = ref(false)

async function ingest() {
  if (!auth.isLoggedIn) { ElMessage.warning('政策文本入库需要登录'); return }
  if (!iForm.title || !iForm.text) { ElMessage.warning('请填写标题与政策文本'); return }
  iLoading.value = true
  try {
    const resp = await fetch('/api/rules/ingest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${auth.token}` },
      body: JSON.stringify({ title: iForm.title, text: iForm.text }),
    })
    const data = await resp.json()
    if (!resp.ok) throw new Error(data.detail ?? '入库失败')
    draftId.value = data.draft_id
    draftClauses.value = data.clauses
    ElMessage.success(`已切分 ${data.n_clauses} 条条款，请逐条标注`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '入库失败')
  } finally {
    iLoading.value = false
  }
}

async function saveAnnotation() {
  if (!draftId.value) return
  try {
    const resp = await fetch(`/api/rules/drafts/${draftId.value}/annotate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${auth.token}` },
      body: JSON.stringify({ clauses: draftClauses.value }),
    })
    const data = await resp.json()
    if (!resp.ok) throw new Error(data.detail ?? '保存失败')
    ElMessage.success(`已保存：${data.n_approved} 条标记可用`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  }
}

const setStatus = (i: number, s: string) => { draftClauses.value[i].status = s }
</script>

<template>
  <div class="tab-body">
    <!-- 访客：仅展示 POI 与热力，工具需登录 -->
    <el-alert
      v-if="!auth.isLoggedIn"
      type="warning" :closable="false" show-icon style="margin-bottom: 10px"
      title="未登录访客仅可浏览地图（现有设施 POI 与人口热力）"
      description="条件检索、在线优化、规则工具与优化结果展示需登录后使用（右上角登录/注册）。"
    />
    <div class="toolbox-layout">
      <nav class="tool-nav">
        <button
          v-for="t in TOOL_NAV"
          :key="t.key"
          class="tool-nav-btn"
          :class="{ active: active === t.key }"
          :disabled="!auth.isLoggedIn"
          @click="active = t.key"
        >
          {{ t.label }}
        </button>
      </nav>
      <div class="tool-content">
        <div v-if="!auth.isLoggedIn" class="guest-mask">
          <el-empty description="登录后解锁全部工具" :image-size="60" />
        </div>

        <!-- 条件检索 -->
        <div v-else-if="active === 'search'">
          <el-form inline size="small">
            <el-form-item label="类型">
              <el-tag size="small" type="primary">{{ mapStore.ftype }}（顶栏可切换）</el-tag>
            </el-form-item>
            <el-form-item label="街道关键词">
              <el-input v-model="sForm.street_like" placeholder="如：蔡甸" clearable style="width: 130px" />
            </el-form-item>
            <el-form-item label="区县">
              <el-select v-model="sForm.county" placeholder="全部" clearable style="width: 110px">
                <el-option v-for="c in appStore.counties" :key="c.county" :value="c.county" :label="`${c.county} (${c.n_streets})`" />
              </el-select>
            </el-form-item>
            <el-form-item label="严重度">
              <el-select v-model="sForm.severity" multiple collapse-tags placeholder="全部" clearable style="width: 140px">
                <el-option v-for="s in SEVERITIES" :key="s" :value="s" :label="s" />
              </el-select>
            </el-form-item>
            <el-form-item label="覆盖率区间">
              <el-input-number v-model="sForm.min_coverage" :min="0" :max="1" :step="0.1" style="width: 85px" :controls="false" />
              <span style="margin: 0 4px">-</span>
              <el-input-number v-model="sForm.max_coverage" :min="0" :max="1" :step="0.1" style="width: 85px" :controls="false" />
            </el-form-item>
            <el-form-item label="排序">
              <el-select v-model="sForm.order_by" style="width: 130px">
                <el-option value="cdi_4d" label="CDI 四维（降）" />
                <el-option value="coverage_rate" label="覆盖率（降）" />
                <el-option value="accessibility_gini" label="基尼（降）" />
                <el-option value="severity_overall" label="严重度" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="sLoading" @click="doSearch">查询</el-button>
              <el-button :icon="Download" :disabled="!sRows.length" @click="exportCsv">导出 CSV</el-button>
            </el-form-item>
          </el-form>
          <div v-if="sSearched" class="result-meta">
            共 <b>{{ sTotal }}</b> 条{{ sTotal > sRows.length ? `（显示前 ${sRows.length} 条）` : '' }}，点击行定位街道
          </div>
          <el-table :data="sRows" v-loading="sLoading" size="small" height="340" @row-click="locateSearch" class="click-table">
            <el-table-column prop="street_name" label="街道" min-width="100" show-overflow-tooltip />
            <el-table-column prop="county" label="区县" width="80" />
            <el-table-column label="覆盖" width="62" align="right">
              <template #default="{ row }">{{ (row.coverage_rate * 100).toFixed(1) }}%</template>
            </el-table-column>
            <el-table-column label="基尼" width="58" align="right">
              <template #default="{ row }">{{ row.accessibility_gini.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="CDI" width="58" align="right">
              <template #default="{ row }">{{ row.cdi_4d.toFixed(3) }}</template>
            </el-table-column>
            <el-table-column label="严重度" width="82" align="center">
              <template #default="{ row }">
                <el-tag :type="SEVERITY_TAG[row.severity_overall] ?? 'info'" size="small">{{ row.severity_overall }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <!-- 提交优化 -->
        <div v-else-if="active === 'optimize'">
          <div class="type-line">
            当前设施类型：<el-tag size="small" type="primary">{{ mapStore.ftype }}</el-tag>
            <span class="type-note">（顶栏可切换）</span>
          </div>
          <el-form label-position="top" size="small">
            <el-form-item label="区县（筛选街道）">
              <el-select v-model="oForm.county" placeholder="全部区县" clearable filterable style="width: 100%">
                <el-option v-for="c in appStore.counties" :key="c.county" :value="c.county" :label="`${c.county} (${c.n_streets})`" />
              </el-select>
            </el-form-item>
            <el-form-item label="街道">
              <el-select v-model="oForm.street" filterable placeholder="下拉选择或在地图上点击街道" style="width: 100%">
                <el-option v-for="s in streetOptions" :key="s" :value="s" :label="s" />
              </el-select>
            </el-form-item>
            <el-form-item label="求解方法">
              <el-checkbox-group v-model="oForm.methods">
                <el-checkbox v-for="m in OPT_METHODS" :key="m.key" :value="m.key">{{ m.label }}</el-checkbox>
              </el-checkbox-group>
            </el-form-item>
            <el-button type="primary" :loading="oSubmitting" style="width: 100%" @click="submitOptimize">
              运行优化（约 15-40 秒）
            </el-button>
          </el-form>
          <div v-if="quota" class="quota-line">{{ guestQuotaLine }}</div>

          <template v-if="oJob">
            <el-progress
              style="margin-top: 10px"
              :percentage="oJob.total ? Math.round((oJob.progress / oJob.total) * 100) : 0"
              :status="oJob.status === 'failed' ? 'exception' : oJob.status === 'done' ? 'success' : undefined"
            />
            <div class="stage-line">
              {{ oJob.status === 'done' ? '已完成，结果如下' : (oJob.stage || oJob.status) + '…' }}
            </div>
          </template>

          <template v-if="oRows.length">
            <div class="result-title">
              优化结果：{{ oRows[0].street }} · {{ mapStore.ftype }} · 覆盖率/基尼/脆弱覆盖（优化前后）
            </div>
            <el-table :data="oRows" size="small" style="margin-top: 6px">
              <el-table-column label="方法" width="100">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.method === 'rules_nsga2' ? 'success' : 'info'">{{ row.method }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="n_new" label="新增" width="50" align="right" />
              <el-table-column label="覆盖率（前→后）">
                <template #default="{ row }">{{ percent(row.before_coverage) }} → {{ percent(row.after_coverage) }}</template>
              </el-table-column>
            </el-table>
            <ProvenanceBlock
              :rule-audit="oRows.find((r) => r.method === 'rules_nsga2')?.rule_audit ?? []"
              :rules="oRows.find((r) => r.method === 'rules_nsga2')?.rules ?? {}"
            />
            <el-button type="success" plain size="small" style="width: 100%; margin-top: 8px" @click="showOptOnMap">
              web 实验选址点上图
            </el-button>
          </template>
        </div>

        <!-- 规则工具 -->
        <div v-else-if="active === 'rules'">
          <el-tabs v-model="rTab">
            <el-tab-pane label="规则库浏览" name="browse">
              <el-form inline size="small">
                <el-form-item label="学段/对象">
                  <el-select v-model="rForm.type_level3" placeholder="全部" clearable style="width: 100px">
                    <el-option v-for="t in ['幼儿园', '小学', '初中', '高中', '医疗', '社区', '设施']" :key="t" :value="t" />
                  </el-select>
                </el-form-item>
                <el-form-item label="查询主题">
                  <el-select v-model="rForm.theme" placeholder="全部主题" clearable filterable style="width: 150px">
                    <el-option v-for="t in themes" :key="t.theme" :value="t.theme" :label="`${t.theme} (${t.n_rules})`" />
                  </el-select>
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :loading="rBrowsing" @click="browseRules">查询</el-button>
                </el-form-item>
              </el-form>
              <div class="result-meta">共 {{ ruleTotal }} 条规则（按主题筛选，含定量与非定量条款）</div>
              <el-table :data="ruleRows" size="small" height="300">
                <el-table-column prop="rule_name" label="规则名" min-width="130" show-overflow-tooltip />
                <el-table-column prop="metric_name" label="主题" width="105" show-overflow-tooltip />
                <el-table-column prop="requirement_expr" label="要求" width="95" />
                <el-table-column prop="evaluation_scope" label="对象" width="95" show-overflow-tooltip />
                <el-table-column prop="review_status" label="审核" width="78" align="center" />
                <el-table-column prop="source_document_code" label="出处" width="100" show-overflow-tooltip />
              </el-table>
            </el-tab-pane>
            <el-tab-pane label="政策文本入库" name="ingest">
              <el-form label-position="top" size="small">
                <el-form-item label="文件/章节标题">
                  <el-input v-model="iForm.title" placeholder="如《XX 市配套标准》第 4 章" />
                </el-form-item>
                <el-form-item label="政策文本">
                  <el-input v-model="iForm.text" type="textarea" :rows="5" placeholder="粘贴条款原文，按句读切分为草稿…" />
                </el-form-item>
                <el-button type="primary" :loading="iLoading" @click="ingest">切分并存为草稿</el-button>
              </el-form>
              <template v-if="draftClauses.length">
                <div class="sec-head">条款标注（草稿 #{{ draftId }}）</div>
                <div v-for="(c, i) in draftClauses" :key="c.idx" class="clause-row">
                  <div class="clause-text">{{ c.idx + 1 }}. {{ c.text }}</div>
                  <div class="clause-actions">
                    <el-button size="small" :type="c.status === 'approved' ? 'success' : 'default'" @click="setStatus(i, 'approved')">可用</el-button>
                    <el-button size="small" :type="c.status === 'rejected' ? 'danger' : 'default'" @click="setStatus(i, 'rejected')">排除</el-button>
                  </div>
                </div>
                <el-button type="primary" size="small" style="width: 100%; margin-top: 8px" @click="saveAnnotation">保存标注</el-button>
              </template>
            </el-tab-pane>
          </el-tabs>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
@import './tab-shared.css';
.toolbox-layout {
  display: flex;
  gap: 10px;
  align-items: stretch;
  min-height: 220px;
}
.tool-nav {
  width: 74px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  border-right: 1px solid var(--el-border-color-lighter);
  padding-right: 8px;
}
.tool-nav-btn {
  border: none;
  background: transparent;
  text-align: left;
  font-size: 12px;
  color: #606266;
  padding: 8px;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.15s;
}
.tool-nav-btn:hover:not(:disabled) {
  background: #f5f7fa;
  color: #303133;
}
.tool-nav-btn.active {
  background: #409eff;
  color: #fff;
  font-weight: 600;
}
.tool-nav-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.tool-content {
  flex: 1;
  min-width: 0;
}
.guest-mask {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
.type-line {
  font-size: 12px;
  color: #606266;
  margin-bottom: 10px;
}
.type-note {
  color: #c0c4cc;
}
.quota-line {
  font-size: 12px;
  margin-top: 8px;
  color: #909399;
}
.stage-line {
  font-size: 12px;
  color: #909399;
  margin: 4px 0 8px;
}
.result-title {
  font-size: 12px;
  font-weight: 700;
  color: #303133;
  margin-top: 8px;
}
.result-meta {
  font-size: 12px;
  color: #909399;
  margin: 4px 0 8px;
}
.click-table :deep(tr) {
  cursor: pointer;
}
.clause-row {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 6px;
  background: #fafafa;
  margin-bottom: 5px;
}
.clause-text {
  font-size: 12px;
  line-height: 1.5;
  flex: 1;
}
.clause-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
</style>
