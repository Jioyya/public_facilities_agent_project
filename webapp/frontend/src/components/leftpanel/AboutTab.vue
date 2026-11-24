<script setup lang="ts">
import { useAppStore } from '../../stores/app'

const appStore = useAppStore()
</script>

<template>
  <div class="tab-body about">
    <div class="sec-head">数据口径</div>
    <el-descriptions :column="1" size="small" border>
      <el-descriptions-item label="数据更新">{{ appStore.dataUpdated }}</el-descriptions-item>
      <el-descriptions-item label="设施类型">4 主口径：幼儿园 / 小学 / 中学（含初中+高中，诊断上卷）/ 基层医疗卫生机构</el-descriptions-item>
      <el-descriptions-item label="需求口径">100m 人口格网适龄列（幼 age_b2 / 小 age_b3 / 中 age_b4），像素中心归属街道</el-descriptions-item>
      <el-descriptions-item label="可达口径">行人路网距离（GraphML 路网 + 距离矩阵缓存），非直线距离</el-descriptions-item>
      <el-descriptions-item label="服务半径">幼/小/中 500m，基层医疗 1000m（规则锚点解析）</el-descriptions-item>
      <el-descriptions-item label="覆盖判定">二值覆盖 + 高斯衰减两套口径，指标内核与冻结包逐行一致</el-descriptions-item>
    </el-descriptions>

    <div class="sec-head">优化方法</div>
    <el-descriptions :column="1" size="small" border>
      <el-descriptions-item label="Greedy">贪心逐点选取，速度最快</el-descriptions-item>
      <el-descriptions-item label="NSGA-II">多目标进化（pop40/gen60），输出 Pareto 前沿</el-descriptions-item>
      <el-descriptions-item label="规则+NSGA-II">规则约束（政策条款→约束合并）注入 NSGA-II，推荐口径</el-descriptions-item>
      <el-descriptions-item label="仿真闭环">R0 基线 → R1 居民分配(E2SFCA)修正适应度 → R2 容量约束反馈</el-descriptions-item>
    </el-descriptions>

    <div class="sec-head">平台信息</div>
    <el-descriptions :column="1" size="small" border>
      <el-descriptions-item label="数据版本">{{ appStore.dataVersion }}</el-descriptions-item>
      <el-descriptions-item label="诊断结果">172 街道 × 4 类型，CDI 四维诊断指数</el-descriptions-item>
      <el-descriptions-item label="提交额度">访客 3 次/日，登录用户 20 次/日</el-descriptions-item>
      <el-descriptions-item label="演示模式">
        <el-tooltip
          placement="top"
          content="面向结题汇报的安全开关：在 .env 设 WEBAPP_DEMO_MODE=1 后重启服务即开启——地图/检索/问答照常可用（静态数据固化，断开数据库也能演示），但在线优化、批跑、规则入库等会改动数据或消耗计算资源的端点全部禁用，AI 降级为确定性问答。当前状态见下方标签。"
        >
          <span style="cursor: help; text-decoration: underline dotted">
            {{ appStore.demoMode ? '已开启（静态数据固化，计算端点禁用）' : '未开启（全功能可用）' }}
          </span>
        </el-tooltip>
      </el-descriptions-item>
    </el-descriptions>
  </div>
</template>

<style scoped>
@import './tab-shared.css';
</style>
