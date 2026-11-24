<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Close } from '@element-plus/icons-vue'
import type { Feature } from 'geojson'
import { api, type ComputeResult, type JobView, type OptimizeResultRow } from '../api/client'
import { useAuthStore } from '../stores/auth'
import { useJobStore } from '../stores/job'
import { useMapStore } from '../stores/map'
import { useUiStore } from '../stores/ui'
import ChartBase from './charts/ChartBase.vue'
import ProvenanceBlock from './ProvenanceBlock.vue'

const auth = useAuthStore()
const mapStore = useMapStore()
const jobStore = useJobStore()
const uiStore = useUiStore()

// 与 AI 停靠列同宽同列：任务卡在停靠列顶部（登录入口正下方），下方为 AI 对话
const cardStyle = computed(() => ({
  width: uiStore.chatWidth + 'px',
}))

const jDetail = ref<JobView | null>(null)
const jResult = ref<ComputeResult | null>(null)
const jRows = ref<OptimizeResultRow[]>([])
const jLoading = ref(false)

const STATUS_TAG: Record<string, 'warning' | 'primary' | 'success' | 'danger' | 'info'> = {
  queued: 'warning', running: 'primary', done: 'success', failed: 'danger', cancelled: 'info',
}
const typeLabel: Record<string, string> = {
  optimize: '在线优化', loop: '闭环推演', negotiate: '四维协商', batch: '批量任务',
}

async function showJobDetail(job: JobView) {
  if (job.status !== 'done') return
  jDetail.value = job
  jResult.value = null
  jRows.value = []
  jLoading.value = true
  try {
    const resp = await api.getResult(job.id)
    jResult.value = resp
    if (resp.kind === 'optimize' && resp.rows?.length) {
      jRows.value = resp.rows
      mapStore.selectStreet(resp.rows[0].street)
      mapStore.streetViewMode = 'opt'
    } else if (resp.kind === 'loop') {
      const loop = resp.result as { street_name?: string } | undefined
      if (loop?.street_name) mapStore.selectStreet(loop.street_name)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '查询失败')
  } finally {
    jLoading.value = false
  }
}

async function cancelJob(job: JobView) {
  try {
    await api.cancelJob(job.id)
    ElMessage.success('已请求取消')
    void jobStore.refresh()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '取消失败')
  }
}

function showJobSites() {
  const features: Feature[] = []
  for (const r of jRows.value) {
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

const percent = (v: number | null | undefined) =>
  v === null || v === undefined ? '-' : `${(v * 100).toFixed(1)}%`

const loopRounds = (): Record<string, unknown>[] => {
  const r = jResult.value?.result as { rounds?: Record<string, unknown>[] } | undefined
  return r?.rounds ?? []
}
const loopOption = () => {
  const rounds = loopRounds()
  if (!rounds.length) return {}
  return {
    grid: { left: 40, right: 12, top: 24, bottom: 24 },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    xAxis: { type: 'category', data: rounds.map((r) => r.round_id) },
    yAxis: { type: 'value', max: 1 },
    series: [
      { name: '名义覆盖', type: 'line', data: rounds.map((r) => r.coverage), smooth: true, color: '#909399' },
      { name: '有效覆盖', type: 'line', data: rounds.map((r) => r.effective_coverage), smooth: true, color: '#409eff' },
    ],
    tooltip: { trigger: 'axis' },
  }
}

watch(() => uiStore.opsCard, (v) => { if (v === 'jobs') void jobStore.refresh() }, { immediate: true })
</script>

<template>
  <transition name="slide-ops">
    <el-card
      v-if="uiStore.opsCard === 'jobs'"
      class="ops-card"
      :style="cardStyle"
      shadow="always"
      :body-style="{ padding: '12px', height: '100%', display: 'flex', flexDirection: 'column' }"
    >
      <template #header>
        <div class="ops-header">
          <span class="ops-title">任务中心</span>
          <el-button text circle size="small" @click="uiStore.closeOps()"><el-icon><Close /></el-icon></el-button>
        </div>
      </template>

      <div class="ops-body">
        <el-alert v-if="!auth.isLoggedIn" type="info" :closable="false" show-icon
          title="任务列表需要登录后查看" style="margin-bottom: 10px" />
        <template v-else>
          <el-table :data="jobStore.jobs" size="small" v-loading="!jobStore.loaded">
            <el-table-column label="类型" width="76">
              <template #default="{ row }">{{ typeLabel[row.type] ?? row.type }}</template>
            </el-table-column>
            <el-table-column label="对象" min-width="120">
              <template #default="{ row }">
                {{ row.params.street ?? `${(row.params.streets ?? []).length} 街道` }}
                {{ row.params.facility_type ?? (row.params.types ?? []).join('/') }}
              </template>
            </el-table-column>
            <el-table-column label="状态" width="82" align="center">
              <template #default="{ row }">
                <el-tag :type="STATUS_TAG[row.status] ?? 'info'" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="88" align="center">
              <template #default="{ row }">
                <el-button v-if="['queued', 'running'].includes(row.status)"
                  text type="danger" size="small" @click="cancelJob(row)">取消</el-button>
                <el-button v-else-if="row.status === 'done'" text type="primary" size="small"
                  @click="showJobDetail(row)">详情</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="jobStore.loaded && !jobStore.jobs.length" description="暂无任务" :image-size="50" />

          <template v-if="jDetail">
            <div class="sec-head">{{ typeLabel[jDetail.type] ?? '' }} · {{ jDetail.id }}
              <el-tag :type="STATUS_TAG[jDetail.status]" size="small">{{ jDetail.status }}</el-tag>
            </div>
            <div v-loading="jLoading">
              <template v-if="jResult?.kind === 'optimize' && jRows.length">
                <div class="street-line">
                  优化结果：{{ jRows[0].street }} · {{ jRows[0].facility_type }} · 覆盖率/基尼（已定位，地图联动）
                </div>
                <el-table :data="jRows" size="small">
                  <el-table-column label="方法" width="100">
                    <template #default="{ row }">
                      <el-tag size="small" :type="row.method === 'rules_nsga2' ? 'success' : 'info'">{{ row.method }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="n_new" label="新增" width="50" align="right" />
                  <el-table-column label="覆盖率（前→后）">
                    <template #default="{ row }">{{ percent(row.before_coverage) }} → {{ percent(row.after_coverage) }}</template>
                  </el-table-column>
                  <el-table-column label="基尼（前→后）" width="105" align="right">
                    <template #default="{ row }">{{ row.before_gini?.toFixed(2) }} → {{ row.after_gini?.toFixed(2) }}</template>
                  </el-table-column>
                </el-table>
                <ProvenanceBlock
                  :rule-audit="jRows.find((r) => r.method === 'rules_nsga2')?.rule_audit ?? []"
                  :rules="jRows.find((r) => r.method === 'rules_nsga2')?.rules ?? {}"
                />
                <el-button type="success" plain size="small" style="width: 100%; margin-top: 8px" @click="showJobSites">
                  在地图上查看选址点
                </el-button>
              </template>
              <template v-else-if="jResult?.kind === 'loop' && loopRounds().length">
                <ChartBase :option="loopOption()" height="170px" />
              </template>
              <template v-else-if="jResult?.kind === 'batch'">
                <el-descriptions :column="2" size="small" border>
                  <el-descriptions-item label="完成组合">
                    {{ (jResult.result as Record<string, unknown>)?.completed ?? '-' }} / {{ jDetail.total }}
                  </el-descriptions-item>
                  <el-descriptions-item label="保存行数">
                    {{ (jResult.result as Record<string, unknown>)?.n_rows_saved ?? '-' }}
                  </el-descriptions-item>
                </el-descriptions>
              </template>
            </div>
          </template>
        </template>
      </div>
    </el-card>
  </transition>
</template>

<style scoped>
.ops-card {
  position: absolute;
  top: 0; /* 停靠列顶部（登录入口正下方），AI 对话排在其下 */
  right: 0;
  max-height: 292px;
  z-index: 25;
  border-radius: 0;
  border-bottom: 1px solid var(--el-border-color);
  background: #fff;
  font-size: 12px;
}
.slide-ops-enter-active,
.slide-ops-leave-active {
  transition: transform 0.25s ease, opacity 0.25s ease;
}
.slide-ops-enter-from,
.slide-ops-leave-to {
  transform: translateX(40px);
  opacity: 0;
}
.ops-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.ops-title {
  font-weight: 700;
  font-size: 14px;
}
.ops-body {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.sec-head {
  font-size: 13px;
  font-weight: 700;
  color: #303133;
  margin: 12px 0 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.street-line {
  font-size: 12px;
  color: #606266;
  margin-bottom: 6px;
}
</style>
