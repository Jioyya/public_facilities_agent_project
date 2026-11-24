<script setup lang="ts">
import { onMounted } from 'vue'
import { QuestionFilled } from '@element-plus/icons-vue'
import { useAuthStore } from '../../stores/auth'
import { useMapStore, METRICS, SEVERITY_TAG } from '../../stores/map'
import { METRIC_VISUALS, METRIC_FORMULAS } from '../../stores/ui'
import type { MetricKey, MethodKey } from '../../api/data'

const mapStore = useMapStore()
const auth = useAuthStore()

const METRIC_ITEMS = (Object.keys(METRICS) as MetricKey[]).map((k) => ({
  key: k,
  label: METRICS[k].label,
  ...METRIC_VISUALS[k],
}))
const METHODS: { key: MethodKey; label: string }[] = [
  { key: 'greedy', label: '贪心 Greedy' },
  { key: 'nsga2', label: 'NSGA-II' },
  { key: 'rules_nsga2', label: '规则+NSGA-II（推荐）' },
]

const rankColor = (i: number) =>
  i === 0 ? '#f56c6c' : i === 1 ? '#ff8c42' : i === 2 ? '#ffb400' : '#909399'

onMounted(() => {
  void mapStore.ensureDiagnosis()
  void mapStore.ensureKpiTop()
})
</script>

<template>
  <div class="tab-body">
    <div class="sec-head">着色指标</div>
    <div class="metric-list">
      <div
        v-for="m in METRIC_ITEMS"
        :key="m.key"
        class="metric-item"
        :class="{ active: mapStore.metric === m.key }"
        :style="mapStore.metric === m.key ? { borderColor: m.color, background: m.color + '14' } : {}"
        @click="mapStore.metric = m.key"
      >
        <span class="metric-emoji">{{ m.emoji }}</span>
        <span class="metric-label">{{ m.label }}</span>
        <el-popover placement="left" :width="300" trigger="click">
          <template #reference>
            <el-button text size="small" class="formula-btn" :icon="QuestionFilled" circle @click.stop />
          </template>
          <div class="formula-box">
            <div class="formula-title">{{ m.label }} · 计算口径</div>
            <div class="formula-main">{{ METRIC_FORMULAS[m.key].formula }}</div>
            <div class="formula-detail">{{ METRIC_FORMULAS[m.key].detail }}</div>
          </div>
        </el-popover>
        <span v-if="mapStore.metric === m.key" class="metric-check" :style="{ color: m.color }">✓</span>
      </div>
    </div>

    <div class="sec-head">图层</div>
    <div class="layer-toggles">
      <el-tooltip content="登录后可查看新增选址点" :disabled="auth.isLoggedIn" placement="top">
        <div class="toggle-row">
          <span class="toggle-label">新增选址点</span>
          <el-switch v-model="mapStore.showSites" size="small" :disabled="!auth.isLoggedIn" />
        </div>
      </el-tooltip>
      <div v-if="mapStore.showSites && auth.isLoggedIn" class="method-row">
        <el-select v-model="mapStore.siteMethod" size="small" style="width: 100%">
          <el-option v-for="m in METHODS" :key="m.key" :value="m.key" :label="m.label" />
        </el-select>
      </div>
      <div class="toggle-row">
        <span class="toggle-label">现有设施 POI</span>
        <el-switch v-model="mapStore.showPoi" size="small" />
      </div>
      <div class="toggle-row">
        <span class="toggle-label">人口热力</span>
        <el-switch v-model="mapStore.showHeat" size="small" />
      </div>
      <el-tooltip v-if="mapStore.webSiteFeatures.length" content="登录后可查看 Web 实验点" :disabled="auth.isLoggedIn" placement="top">
        <div class="toggle-row">
          <span class="toggle-label">Web 实验点</span>
          <el-switch v-model="mapStore.showWebSites" size="small" :disabled="!auth.isLoggedIn" />
        </div>
      </el-tooltip>
    </div>

    <template v-if="mapStore.kpi">
      <div class="sec-head">
        
        全市概览 · {{ mapStore.ftype }}
      </div>
      <div class="kpi-grid">
        <div class="kpi-cell" style="background: linear-gradient(135deg,#e8f9ee,#d1f5e0)">
          <div class="kpi-val" style="color:#1d9f5c">{{ (mapStore.kpi.avg_coverage * 100).toFixed(1) }}%</div>
          <div class="kpi-label">平均覆盖</div>
        </div>
        <div class="kpi-cell" style="background: linear-gradient(135deg,#e8f1ff,#d6e6ff)">
          <div class="kpi-val" style="color:#2f6fdb">{{ mapStore.kpi.avg_gini.toFixed(2) }}</div>
          <div class="kpi-label">平均基尼</div>
        </div>
        <div class="kpi-cell" style="background: linear-gradient(135deg,#f3ecff,#e6d9ff)">
          <div class="kpi-val" style="color:#7c3aed">{{ mapStore.kpi.avg_cdi_4d.toFixed(2) }}</div>
          <div class="kpi-label">平均 CDI</div>
        </div>
        <div class="kpi-cell" style="background: linear-gradient(135deg,#ffeceb,#ffd9d6)">
          <div class="kpi-val" style="color:#e6452f">{{ mapStore.kpi.severity_counts.critical ?? 0 }}</div>
          <div class="kpi-label">危急街道</div>
        </div>
      </div>
    </template>

    <div class="sec-head">
      问题街道 Top10
      <el-tooltip placement="top" content="排序依据：CDI 四维诊断指数（可达性/品质/规模/脆弱覆盖综合）降序">
        <el-icon style="color:#909399;cursor:help"><QuestionFilled /></el-icon>
      </el-tooltip>
    </div>
    <div class="top-list">
      <div
        v-for="(p, i) in mapStore.topProblems"
        :key="p.street"
        class="top-item"
        @click="mapStore.selectStreet(p.street)"
      >
        <span class="rank-badge" :style="{ background: rankColor(i) }">{{ i + 1 }}</span>
        <span class="name">{{ p.street }}</span>
        <el-tag :type="SEVERITY_TAG[p.severity_overall] ?? 'info'" size="small" effect="light" round>
          {{ p.severity_overall }}
        </el-tag>
        <span class="cdi">CDI {{ p.cdi_4d.toFixed(2) }}</span>
      </div>
      <el-empty v-if="!mapStore.topProblems.length" description="加载中…" :image-size="40" />
    </div>
  </div>
</template>

<style scoped>
@import './tab-shared.css';
</style>
