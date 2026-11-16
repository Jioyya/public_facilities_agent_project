# engine/ — 核心引擎

本目录包含核心计算引擎，供诊断、优化、协商三个阶段复用。

## 文件说明

| 文件 | 功能 | 供哪一阶段使用 |
|------|------|----------------|
| `spatial_metrics.py` | 标准化空间指标计算（Coverage/Gini/Density/缺口分析） | 诊断 + 优化验证 |
| `rule_standard_resolver.py` | 规则标准解析器：从 rules_norm/rules_constraints 检索标准，无规则时调 LLM 补全 | 诊断 |
| `diagnostic_engine.py` | 统一诊断引擎：单街道/批量诊断、优化后复验 | 诊断 + 验证 |
| `spatial_engine.py` | 空间优化引擎：OSMnx网络距离、NSGA2/贪心优化、Pareto搜索 | 优化 |
| `spatial_optimizer.py` | 优化器实现：贪心局部搜索、遗传算法、NSGA-II | 优化（被 spatial_engine 调用） |
| `network_accessibility.py` | 网络可达性计算：E2SFCA、高斯衰减、Dijkstra | 优化（被 spatial_engine 调用） |
| `metrics.py` | 基础Gini系数（兼容层） | 通用 |

## 设计原则

1. **工具化复用**：`spatial_metrics.py` 被诊断阶段（直线距离）和优化验证阶段（网络距离）共用同一接口
2. **规则驱动**：`rule_standard_resolver.py` 实现"先查规则库，再调LLM"的分级策略
3. **可审计性**：LLM 生成的标准留痕缓存（prompt/response/rule_ids）；落库经 `_table_exists` 守卫，目标表缺省时只留日志不落库

## 调用关系

```
diagnostic_engine.py
    ├── rule_standard_resolver.py  (获取标准)
    └── spatial_metrics.py         (计算指标)

spatial_engine.py
    ├── spatial_optimizer.py       (执行优化)
    ├── network_accessibility.py   (精确可达性)
    └── diagnostic_engine.py       (优化后验证)
```
