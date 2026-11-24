import { defineStore } from 'pinia'

function loadNum(key: string, def: number): number {
  const v = localStorage.getItem(key)
  return v ? Number(v) || def : def
}

function clamp(v: number, lo: number, hi: number) {
  return Math.min(hi, Math.max(lo, v))
}

/** 界面布局状态：面板尺寸/位置（用户可拖拽）、底图与图层透明度、AI 开关、左栏一级 tab。 */
export type LeftTab = 'map' | 'toolbox' | 'about'
export type OpsTab = 'jobs'

export const useUiStore = defineStore('ui', {
  state: () => ({
    chatOpen: true, // AI 助手默认展开，点叉收起为圆钮入口
    chatWidth: loadNum('ui_chat_width', 360),
    basemapOpacity: 1, // 透明度每次刷新重置为默认
    leftTab: 'map' as LeftTab,
    opsCard: '' as '' | OpsTab, // 任务中心悬浮卡（登录用户，从用户菜单打开）

    // 左栏宽度（右缘拖拽调节）
    leftWidth: loadNum('ui_left_width', 340),

    // 街道详情卡片几何：宽高记忆；位置每次打开页面重置为默认并排位（拖拽仅当次会话有效）
    streetL: 354,
    streetT: 14,
    streetW: loadNum('ui_street_w', 300),
    streetH: 0, // 0 = 自动占满可用高度
    streetMoved: false, // 手动拖动过位置后，左栏宽度变化不再联动

    // 图层不透明度（每次刷新重置为默认）
    poiOpacity: 0.9,
    heatOpacity: 0.55,
    sitesOpacity: 0.85,
    fillOpacity: 0.72, // 指标分区设色不透明度

    // 指标设色方式：stepped=分区设色（默认），smooth=平滑渐变（热力式）
    colorSmooth: false,
  }),
  getters: {
    /** 街道卡片有效左缘：未手动拖动时位于左栏右侧（随左栏宽度联动） */
    streetLeftEff: (s) => (s.streetMoved ? s.streetL : s.leftWidth + 24),
  },
  actions: {
    openOps(tab: OpsTab) {
      this.opsCard = tab
    },
    closeOps() {
      this.opsCard = ''
    },
    setChatWidth(v: number) {
      this.chatWidth = clamp(v, 320, 640)
      localStorage.setItem('ui_chat_width', String(this.chatWidth))
    },
    setLeftWidth(v: number) {
      this.leftWidth = clamp(v, 260, 420)
      localStorage.setItem('ui_left_width', String(this.leftWidth))
      // 街道卡片未被手动拖动过时，跟随左栏宽度并排移动
      if (!this.streetMoved) this.streetL = this.leftWidth + 24
    },
    setStreetGeom(patch: { l?: number; t?: number; w?: number; h?: number }) {
      if (patch.l !== undefined) {
        this.streetL = clamp(patch.l, 292, 2000)
        this.streetMoved = true
      }
      if (patch.t !== undefined) {
        this.streetT = clamp(patch.t, 8, 2000)
        if (patch.l === undefined) this.streetMoved = true
      }
      if (patch.w !== undefined) {
        this.streetW = clamp(patch.w, 280, 520)
        localStorage.setItem('ui_street_w', String(this.streetW))
      }
      if (patch.h !== undefined) this.streetH = clamp(patch.h, 240, 2000)
    },
    setFillOpacity(v: number) {
      this.fillOpacity = clamp(v, 0.2, 1)
    },
    setColorSmooth(v: boolean) {
      this.colorSmooth = v
    },
    setPoiOpacity(v: number) {
      this.poiOpacity = clamp(v, 0.15, 1)
    },
    setHeatOpacity(v: number) {
      this.heatOpacity = clamp(v, 0.1, 0.9)
    },
    setSitesOpacity(v: number) {
      this.sitesOpacity = clamp(v, 0.15, 1)
    },
    setBasemapOpacity(v: number) {
      this.basemapOpacity = clamp(v, 0.2, 1)
    },
  },
})

/** 设施类型的视觉标识（emoji + 渐变主色），全站统一。 */
export const FACILITY_VISUALS: Record<string, { emoji: string; grad: string; color: string }> = {
  幼儿园: { emoji: '🧸', grad: 'linear-gradient(135deg,#ff9a44,#fc6076)', color: '#fc6076' },
  小学: { emoji: '🏫', grad: 'linear-gradient(135deg,#43e97b,#38f9d7)', color: '#2fbf71' },
  中学: { emoji: '🎓', grad: 'linear-gradient(135deg,#4facfe,#00f2fe)', color: '#3d8bfd' },
  基层医疗卫生机构: { emoji: '🏥', grad: 'linear-gradient(135deg,#f5576c,#f098fb)', color: '#e6556c' },
}

export const METRIC_VISUALS: Record<string, { emoji: string; color: string }> = {
  coverage_rate: { emoji: '📍', color: '#2fbf71' },
  accessibility_gini: { emoji: '⚖️', color: '#3d8bfd' },
  vulnerable_coverage: { emoji: '🛡️', color: '#b45bff' },
  cdi_4d: { emoji: '🩺', color: '#e6592f' },
}

/** 着色指标的计算口径说明（"?"弹窗内容）。 */
export const METRIC_FORMULAS: Record<string, { formula: string; detail: string }> = {
  coverage_rate: {
    formula: '覆盖率 = 服务半径内适龄人口 ÷ 街道适龄总人口',
    detail:
      '需求为 100m 人口格网适龄列（幼 age_b2 / 小 age_b3 / 中 age_b4 / 医 总人口），像素中心归属街道；' +
      '可达按行人路网距离 ≤ 服务半径计（服务半径由规则锚点解析：幼/小/中 500m、基层医疗 1000m）。',
  },
  accessibility_gini: {
    formula: '基尼系数 = 街道内各格网可达性分布的洛伦兹曲线面积 × 2',
    detail: '取值 0（完全均衡）～1（完全失衡）；越高说明设施在空间上越集中于少数格网。',
  },
  vulnerable_coverage: {
    formula: '脆弱人群覆盖率 = 服务范围内脆弱人口 ÷ 街道脆弱总人口',
    detail: '脆弱口径：教育设施为儿童（child 列），医疗为脆弱人群（vul_medical 列）。',
  },
  cdi_4d: {
    formula: 'CDI = 可达性/品质/规模三缺口与脆弱覆盖缺口的加权综合（0～1，越高问题越重）',
    detail: '首要短板取四维中缺口最大的维度；问题街道 Top10 即按 CDI 降序排列。',
  },
}
