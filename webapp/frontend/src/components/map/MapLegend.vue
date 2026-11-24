<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Setting, Close } from '@element-plus/icons-vue'
import { useMapStore, METRICS } from '../../stores/map'
import { useUiStore, FACILITY_VISUALS } from '../../stores/ui'
import { useAuthStore } from '../../stores/auth'
import ChartBase from '../charts/ChartBase.vue'

const mapStore = useMapStore()
const uiStore = useUiStore()
const auth = useAuthStore()
const mode = ref<'band' | 'bars'>('bars')
const showSettings = ref(false)

// 点击面板与其他区域时自动关闭设置悬浮面板
function onDocClick(e: MouseEvent) {
  const t = e.target as HTMLElement
  if (showSettings.value && !t.closest('.settings-float') && !t.closest('.settings-btn')) {
    showSettings.value = false
  }
}
onMounted(() => document.addEventListener('mousedown', onDocClick))
onUnmounted(() => document.removeEventListener('mousedown', onDocClick))
const poiColor = computed(() => FACILITY_VISUALS[mapStore.ftype]?.color ?? '#909399')

const metricLabel = computed(() => METRICS[mapStore.metric].label)
const legendStops = computed(() => METRICS[mapStore.metric].stops)
const metricBadHigh = computed(() => METRICS[mapStore.metric].bad === 'high')

// 指标分布直方图数据（172 街道当前指标值）
const histOption = computed(() => {
  const vals: number[] = []
  for (const row of mapStore.diagnosisByStreet.values()) {
    const v = (row as unknown as Record<string, number>)[mapStore.metric]
    if (typeof v === 'number' && v >= 0) vals.push(v)
  }
  if (!vals.length) return {}
  const nbins = 10
  const max = Math.max(...vals)
  const min = Math.min(...vals)
  const w = (max - min) / nbins || 1
  const counts = new Array(nbins).fill(0)
  for (const v of vals) {
    counts[Math.min(nbins - 1, Math.floor((v - min) / w))]++
  }
  const stops = legendStops.value
  const colorAt = (t: number) => {
    let best = stops[0]
    let dist = Infinity
    for (const [sv, sc] of stops) {
      const d = Math.abs(sv - t)
      if (d < dist) { dist = d; best = [sv, sc] }
    }
    return best[1]
  }
  return {
    grid: { left: 8, right: 8, top: 12, bottom: 18, containLabel: false },
    xAxis: { show: false, type: 'category', data: counts.map((_, i) => i) },
    yAxis: { show: false, type: 'value' },
    series: [{
      type: 'bar',
      data: counts.map((c, i) => ({
        value: c,
        itemStyle: { color: colorAt(min + (i + 0.5) * w), borderRadius: [2, 2, 0, 0] },
      })),
      barWidth: '92%',
    }],
    tooltip: {
      trigger: 'axis',
      formatter: (ps: { name: string; value: number }[]) => {
        const i = Number(ps[0].name)
        return `${metricLabel.value} ${(min + i * w).toFixed(2)}~${(min + (i + 1) * w).toFixed(2)}：${ps[0].value} 街道`
      },
    },
  }
})
</script>

<template>
  <div class="map-legend-anchor">
    <!-- 设色/透明度调节：按钮弹出悬浮面板，不占图例卡空间 -->
    <transition name="fade">
      <div v-if="showSettings" class="settings-float">
        <div class="settings-head">
          <span>显示调节</span>
          <el-button text circle size="small" @click="showSettings = false"><el-icon><Close /></el-icon></el-button>
        </div>
        <div class="slider-row">
          <span>设色方式</span>
          <el-switch
            :model-value="uiStore.colorSmooth"
            size="small"
            active-text="平滑热力"
            inactive-text="分区设色"
            style="--el-switch-on-color:#b45bff"
            @update:model-value="uiStore.setColorSmooth($event as boolean)"
          />
        </div>
        <div class="slider-row">
          <span>分区设色</span>
          <el-slider :model-value="uiStore.fillOpacity * 100" size="small" style="flex: 1"
            @update:model-value="uiStore.setFillOpacity(($event as number) / 100)" />
        </div>
        <div class="slider-row">
          <span>底图</span>
          <el-slider :model-value="uiStore.basemapOpacity * 100" size="small" style="flex: 1"
            @update:model-value="uiStore.setBasemapOpacity(($event as number) / 100)" />
        </div>
        <div v-if="mapStore.showPoi && auth.isLoggedIn" class="slider-row">
          <span>现有设施</span>
          <el-slider :model-value="uiStore.poiOpacity * 100" size="small" style="flex: 1"
            @update:model-value="uiStore.setPoiOpacity(($event as number) / 100)" />
        </div>
        <div v-if="mapStore.showSites && auth.isLoggedIn" class="slider-row">
          <span>新增选址点</span>
          <el-slider :model-value="uiStore.sitesOpacity * 100" size="small" style="flex: 1"
            @update:model-value="uiStore.setSitesOpacity(($event as number) / 100)" />
        </div>
        <div v-if="mapStore.showHeat" class="slider-row">
          <span>人口热力</span>
          <el-slider :model-value="uiStore.heatOpacity * 100" size="small" style="flex: 1"
            @update:model-value="uiStore.setHeatOpacity(($event as number) / 100)" />
        </div>
      </div>
    </transition>

    <div class="map-legend">
      <div class="legend-head">
        <span class="legend-title">{{ mapStore.ftype }} · {{ metricLabel }}</span>
        <div class="legend-head-right">
          <div class="legend-mode">
            <button :class="{ on: mode === 'band' }" @click="mode = 'band'">色带</button>
            <button :class="{ on: mode === 'bars' }" @click="mode = 'bars'">柱状图</button>
          </div>
          <el-tooltip content="设色方式与透明度调节" placement="top">
            <button class="settings-btn" :class="{ on: showSettings }" @click="showSettings = !showSettings">
              <el-icon :size="13"><Setting /></el-icon>
            </button>
          </el-tooltip>
        </div>
      </div>

      <template v-if="mode === 'band'">
        <div class="legend-bar">
          <span v-for="[v, color] in legendStops" :key="v" class="legend-seg" :style="{ background: color }" />
        </div>
        <div class="legend-ends">
          <span>{{ metricBadHigh ? '均衡' : '低' }}</span>
          <span>{{ metricBadHigh ? '失衡' : '高' }}</span>
        </div>
      </template>
      <template v-else>
        <ChartBase :option="histOption" height="60px" width="190px" />
        <div class="legend-ends">
          <span>{{ metricBadHigh ? '均衡' : '低' }}</span>
          <span>{{ metricBadHigh ? '失衡' : '高' }}</span>
        </div>
      </template>

      <!-- 地图要素点符号说明（选中街道时放大突出） -->
      <div class="legend-points" :class="{ enlarged: !!mapStore.selectedStreet }">
        <span v-if="mapStore.showPoi && auth.isLoggedIn" class="lp-item">
          <span class="lp-dot poi" :style="{ background: poiColor }" />现有设施
        </span>
        <span v-if="mapStore.showSites && auth.isLoggedIn" class="lp-item">
          <span class="lp-dot site" />新增选址点
        </span>
        <span v-if="mapStore.showWebSites && auth.isLoggedIn" class="lp-item">
          <span class="lp-dot web" />Web 实验点
        </span>
        <span class="lp-item">
          <span class="lp-line" />选中街道
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.map-legend-anchor {
  position: absolute;
  right: 58px; /* 与右下角缩放控件并排 */
  bottom: 14px;
  z-index: 10;
}
.map-legend {
  background: rgba(255, 255, 255, 0.94);
  border-radius: 8px;
  padding: 8px 12px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
  font-size: 11px;
}
.legend-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 4px;
}
.legend-title {
  font-size: 12px;
  font-weight: 600;
}
.legend-head-right {
  display: flex;
  align-items: center;
  gap: 6px;
}
.legend-mode {
  display: flex;
  gap: 2px;
}
.legend-mode button {
  border: none;
  background: transparent;
  font-size: 11px;
  color: #909399;
  padding: 1px 6px;
  border-radius: 4px;
  cursor: pointer;
}
.legend-mode button.on {
  background: #409eff;
  color: #fff;
}
.settings-btn {
  border: none;
  background: transparent;
  color: #909399;
  padding: 2px;
  cursor: pointer;
  border-radius: 4px;
  display: inline-flex;
}
.settings-btn:hover,
.settings-btn.on {
  background: #ecf5ff;
  color: #409eff;
}
.legend-bar {
  display: flex;
  height: 10px;
  width: 200px;
  border-radius: 3px;
  overflow: hidden;
}
.legend-seg {
  flex: 1;
}
.legend-ends {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: #606266;
}
.legend-points {
  display: flex;
  gap: 12px;
  margin-top: 6px;
  padding-top: 5px;
  border-top: 1px dashed var(--el-border-color-lighter);
  flex-wrap: wrap;
  align-items: center;
}
.lp-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: #606266;
  transition: all 0.2s;
}
.lp-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 1.5px solid #fff;
  box-shadow: 0 0 3px rgba(0, 0, 0, 0.35);
  transition: all 0.2s;
}
.lp-dot.site {
  background: #1a6fff;
  width: 13px;
  height: 13px;
}
.lp-dot.web {
  background: #e6a23c;
  width: 13px;
  height: 13px;
}
.lp-line {
  width: 14px;
  height: 0;
  border-top: 3px solid #00c2ff;
  box-shadow: 0 0 3px rgba(26, 92, 255, 0.6);
  display: inline-block;
}
.legend-points.enlarged .lp-dot {
  width: 18px;
  height: 18px;
}
.legend-points.enlarged .lp-line {
  width: 20px;
  border-top-width: 5px;
}
.legend-points.enlarged .lp-item {
  font-size: 12px;
  font-weight: 700;
}
.settings-float {
  position: absolute;
  bottom: calc(100% + 8px);
  right: 0;
  width: 250px;
  background: #fff;
  border-radius: 10px;
  box-shadow: 0 6px 24px rgba(0, 0, 0, 0.18);
  padding: 10px 12px;
  z-index: 20;
}
.settings-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  font-weight: 700;
  margin-bottom: 6px;
}
.slider-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: #606266;
  margin-bottom: 2px;
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.15s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
