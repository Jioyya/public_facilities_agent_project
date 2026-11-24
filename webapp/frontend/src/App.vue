<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAppStore } from './stores/app'
import { useAuthStore } from './stores/auth'
import { useJobStore } from './stores/job'
import { useMapStore } from './stores/map'
import { useUiStore, FACILITY_VISUALS } from './stores/ui'
import type { FacilityTypeKey } from './api/data'
import AuthDialog from './components/AuthDialog.vue'
import MapView from './components/map/MapView.vue'
import MapLegend from './components/map/MapLegend.vue'
import LeftPanel from './components/leftpanel/LeftPanel.vue'
import StreetDetailCard from './components/StreetDetailCard.vue'
import RightOpsCard from './components/RightOpsCard.vue'
import ChatPanel from './components/ChatPanel.vue'

const appStore = useAppStore()
const auth = useAuthStore()
const mapStore = useMapStore()
const jobStore = useJobStore()
const uiStore = useUiStore()
const showAuth = ref(false)
const quickStreet = ref('')

// 顶栏快速跳转：街道名模糊匹配（数据源=库内街道清单，禁止自由输入不存在的名字）
function queryStreet(qs: string, cb: (results: { value: string; county: string }[]) => void) {
  const q = qs.trim()
  const pool = appStore.streets
  const hits = q
    ? pool.filter((s) => s.street.includes(q)).slice(0, 10)
    : pool.slice(0, 10)
  cb(hits.map((s) => ({ value: s.street, county: s.county })))
}

function jumpStreet(item: { value: string }) {
  mapStore.selectStreet(item.value)
}

onMounted(async () => {
  await Promise.all([appStore.ensureReady(), auth.bootstrap()])
  if (!appStore.backendOk) {
    ElMessage.warning('后端服务未连接：地图浏览可用（静态数据），检索与计算功能不可用')
  } else if (auth.isLoggedIn) {
    jobStore.ensurePolling()
  }
})

const FTYPES = Object.keys(FACILITY_VISUALS) as FacilityTypeKey[]

function switchType(t: FacilityTypeKey) {
  const changed = mapStore.ftype !== t
  void mapStore.setType(t)
  if (changed && t === '中学') {
    ElMessage({
      message: '中学口径含初中/高中（诊断上卷）；POI 层可按学段细分显示',
      type: 'info',
      duration: 5000,
      showClose: true,
    })
  }
}

function handleUserCommand(cmd: string) {
  if (cmd === 'logout') {
    auth.logout()
    ElMessage.success('已退出登录')
  } else if (cmd === 'jobs') {
    uiStore.openOps('jobs')
  }
}
</script>

<template>
  <div class="app-shell">
    <el-header class="topbar" height="var(--header-h)">
      <div class="brand">
        <span class="logo-mark">🏙️</span>
        <span class="title">武汉市公共服务设施布局优化平台</span>
        <el-tag v-if="appStore.dataUpdated" size="small" type="info" effect="plain">
          数据更新 {{ appStore.dataUpdated }}
        </el-tag>
        <el-tag v-if="appStore.demoMode" size="small" type="warning">演示模式</el-tag>
      </div>
      <div class="ftype-topbar">
        <span class="ftype-topbar-label">设施类型</span>
        <el-select
          :model-value="mapStore.ftype"
          size="default"
          style="width: 150px"
          @update:model-value="switchType($event as FacilityTypeKey)"
        >
          <el-option v-for="t in FTYPES" :key="t" :value="t" :label="`${FACILITY_VISUALS[t].emoji} ${t}`" />
        </el-select>
      </div>
      <div class="spacer" />
      <div class="search-area">
        <el-autocomplete
          v-model="quickStreet"
          :fetch-suggestions="queryStreet"
          placeholder="输入街道名快速定位"
          clearable
          size="default"
          style="width: 200px"
          @select="jumpStreet"
        />
      </div>
      <div class="user-area">
        <template v-if="auth.isLoggedIn">
          <el-dropdown @command="handleUserCommand">
            <span class="user-chip">
              <el-icon><User /></el-icon>
              {{ auth.user?.username }}
              <el-badge v-if="jobStore.badge" :value="jobStore.badge" type="primary" style="margin-left: 4px" />
              <el-tag v-if="auth.isAdmin" size="small" type="danger" effect="plain">admin</el-tag>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="jobs">
                  <el-icon><List /></el-icon>任务中心
                  <el-tag v-if="jobStore.activeCount" size="small" type="primary" style="margin-left: 6px">
                    {{ jobStore.activeCount }} 运行中
                  </el-tag>
                </el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </template>
        <template v-else>
          <el-button type="primary" plain size="small" @click="showAuth = true">登录 / 注册</el-button>
        </template>
      </div>
    </el-header>

    <div class="workspace">
      <div class="map-stage">
        <MapView />
        <LeftPanel />
        <StreetDetailCard />
        <MapLegend />

        <!-- AI 助手开关（地图右上角；对话为右侧停靠列） -->
        <el-button
          v-if="!uiStore.chatOpen"
          class="chat-fab"
          type="primary"
          circle
          size="large"
          @click="uiStore.chatOpen = true"
        >
          <el-icon :size="22"><ChatDotRound /></el-icon>
        </el-button>
      </div>

      <!-- 任务中心：与 AI 停靠列同列（其上方），关闭后 AI 恢复全高 -->
      <RightOpsCard />
      <ChatPanel />
    </div>

    <AuthDialog v-model="showAuth" />
  </div>
</template>

<style scoped>
.ftype-topbar {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ftype-topbar-label {
  font-size: 12px;
  color: #909399;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 12px;
  border-bottom: none;
  background: linear-gradient(90deg, #f8fbff 0%, #eef6ff 60%, #eef3ff 100%);
  box-shadow: 0 2px 8px rgba(64, 158, 255, 0.12);
  z-index: 20;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
}
.logo-mark {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: linear-gradient(135deg, #4facfe, #00f2fe);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  box-shadow: 0 2px 8px rgba(79, 172, 254, 0.4);
}
.title {
  font-size: 17px;
  font-weight: 700;
  background: linear-gradient(90deg, #1f5dd6, #2fbf71);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
.spacer {
  flex: 1;
}
.search-area {
  display: flex;
  align-items: center;
  gap: 10px;
}
.user-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.map-legend {
  position: absolute;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  background: rgba(255, 255, 255, 0.92);
  border-radius: 6px;
  padding: 8px 14px;
  z-index: 10;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
}
.legend-title {
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 4px;
}
.legend-bar {
  display: flex;
  height: 10px;
  width: 220px;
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
</style>
