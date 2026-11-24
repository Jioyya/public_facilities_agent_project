<script setup lang="ts">
import { ref } from 'vue'
import type { RuleAuditItem, RuleDetail } from '../api/client'

const props = defineProps<{
  ruleAudit: RuleAuditItem[]
  rules: Record<string, RuleDetail>
}>()

const show = ref(false)
const SOURCE_LABEL: Record<string, string> = {
  rule_binding: '规则库绑定（政策条款→约束）',
  diagnostic_relative: '诊断相对基准（非规则库条目）',
  rule_priorities: '规则优先级配置',
}
</script>

<template>
  <div v-if="ruleAudit.length" class="prov-block">
    <el-link type="primary" :underline="false" style="font-size: 12px" @click="show = !show">
      {{ show ? '收起' : '展开' }}规则引用溯源（{{ ruleAudit.length }} 项约束来源）
    </el-link>
    <div v-show="show" class="prov-list">
      <div v-for="(a, ai) in ruleAudit" :key="ai" class="prov-item">
        <div class="prov-line">
          <el-tag size="small" :type="a.rule_id && a.rule_id !== '4_rules_applied' ? 'success' : 'info'">
            {{ SOURCE_LABEL[a.source ?? ''] ?? (a.source ?? '未知来源') }}
          </el-tag>
          <span class="prov-metric">{{ a.target }} = {{ typeof a.value === 'number' ? a.value : JSON.stringify(a.value) }}</span>
        </div>
        <div v-if="a.rule_id && rules[a.rule_id]" class="prov-rule">
          <div class="prov-rule-name">
            {{ rules[a.rule_id].rule_name }}
            <span class="prov-rule-req">{{ rules[a.rule_id].requirement_expr }} {{ rules[a.rule_id].unit }}</span>
          </div>
          <div class="prov-source">
            出处：{{ rules[a.rule_id].source_title }}（{{ rules[a.rule_id].source_document_code }}）
          </div>
          <blockquote class="prov-quote">原文段落：{{ rules[a.rule_id].source_text }}</blockquote>
        </div>
        <div v-else-if="a.rule_id === '4_rules_applied'" class="prov-note">
          共 4 条规则优先级偏移被应用到求解目标
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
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
</style>
