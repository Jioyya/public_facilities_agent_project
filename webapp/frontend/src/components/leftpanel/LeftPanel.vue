<script setup lang="ts">
import { useUiStore, type LeftTab } from '../../stores/ui'
import MapAnalysisTab from './MapAnalysisTab.vue'
import ToolboxTab from './ToolboxTab.vue'
import AboutTab from './AboutTab.vue'

const uiStore = useUiStore()

const TABS: { key: LeftTab; icon: string; label: string }[] = [
  { key: 'map', icon: '📊', label: '总览' },
  { key: 'toolbox', icon: '🛠️', label: '工具箱' },
  { key: 'about', icon: 'ℹ️', label: '关于' },
]

// 右缘拖拽调节宽度
let dragState: { startX: number; startW: number } | null = null
function startResize(e: MouseEvent) {
  dragState = { startX: e.clientX, startW: uiStore.leftWidth }
  const move = (ev: MouseEvent) => {
    if (!dragState) return
    uiStore.setLeftWidth(dragState.startW + (ev.clientX - dragState.startX))
  }
  const up = () => {
    dragState = null
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}
</script>

<template>
  <el-card
    class="left-panel"
    :style="{ width: uiStore.leftWidth + 'px' }"
    shadow="always"
    :body-style="{ padding: '0', height: '100%', display: 'flex', flexDirection: 'column' }"
  >
    <div class="resize-handle" @mousedown="startResize" />
    <!-- 一级功能栏 -->
    <div class="tab-rail">
      <button
        v-for="t in TABS"
        :key="t.key"
        class="rail-item"
        :class="{ active: uiStore.leftTab === t.key }"
        @click="uiStore.leftTab = t.key"
      >
        <span class="rail-icon">{{ t.icon }}</span>
        <span class="rail-label">{{ t.label }}</span>
      </button>
    </div>
    <!-- 二级内容区 -->
    <div class="tab-content">
      <MapAnalysisTab v-if="uiStore.leftTab === 'map'" />
      <ToolboxTab v-else-if="uiStore.leftTab === 'toolbox'" />
      <AboutTab v-else />
    </div>
  </el-card>
</template>

<style scoped>
.left-panel {
  position: absolute;
  top: 14px;
  left: 14px;
  bottom: 14px;
  width: 288px;
  z-index: 10;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.96);
  backdrop-filter: blur(6px);
  font-size: 12px;
}
.resize-handle {
  position: absolute;
  right: -3px;
  top: 0;
  bottom: 0;
  width: 6px;
  cursor: col-resize;
  z-index: 5;
}
.resize-handle:hover {
  background: rgba(64, 158, 255, 0.25);
}
.tab-rail {
  display: flex;
  border-bottom: 1px solid var(--el-border-color-light);
  background: linear-gradient(180deg, #f8fbff, #f2f7ff);
  flex-shrink: 0;
}
.rail-item {
  flex: 1;
  border: none;
  background: transparent;
  padding: 12px 2px 10px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  border-bottom: 3px solid transparent;
  transition: all 0.15s;
}
.rail-item:hover {
  background: rgba(64, 158, 255, 0.06);
}
.rail-item.active {
  border-bottom-color: #409eff;
  background: #fff;
}
.rail-icon {
  font-size: 22px;
}
.rail-label {
  font-size: 13px;
  font-weight: 700;
  color: #606266;
}
.rail-item.active .rail-label {
  color: #409eff;
}
.rail-sub {
  font-size: 9px;
  color: #909399;
  max-width: 56px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tab-content {
  flex: 1;
  overflow-y: auto;
  padding: 4px 14px 14px;
  min-height: 0;
}
</style>
