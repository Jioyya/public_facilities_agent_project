# 结题成果包（结题_202612）

生成日期：2026-11-19｜课题：《多源空间数据与AI协同驱动国土空间品质提升与优化关键技术》
（湖北省空间规划研究院开放课题，2026-07 ~ 2026-12）

## 分册结构（对照考核要求③：技术方法 + 示范应用成套材料）

| 分册 | 内容 | 对应考核 |
| --- | --- | --- |
| 01_数据说明 | 数据字典（实测行数）、口径说明、缺口清单 | ③数据说明 |
| 02_问题清单 | 4 类四维诊断、Top50 问题清单、服务合规矩阵、历史对照、诊断报告示例 | ③问题清单/评价结果 |
| 03_专题图件 | 18 张 PNG（300dpi，无障碍配色） | ③专题图件 |
| 04_优化建议 | 11 组合优化建议（规则引用）、选址 GeoJSON、闭环对比表 | ③优化建议 |
| 05_技术验证 | 消融矩阵、规则绑定审计、路网复核、闭环审计、复现说明 | 技术方法验证 |

## 一键复现

```bash
python -m synplan selfcheck
python -m synplan rule-audit
python -m synplan standards
python -m synplan edu-import            # 多源教育 POI 已导入 22877 处；替换数据: --file <路径>（幂等）
python -m synplan diagnose
python -m synplan optimize
python -m synplan simulate
python -m synplan deliver --with-figures
```

## 自然语言交互（NL 层）

```bash
python -m synplan ask "纸坊街道小学覆盖率怎么样"
python -m synplan ask "哪些街道医疗问题最严重"
python -m synplan ask "小学 access_time 的规则标准是什么"
```

模板化输出（数字/规则名/条款号程序化填充），LLM 增强可选（`LLM_PROVIDER`，
mock 保底不联网），阈值与数字仅来自规则库与计算结果，模型不生成任何数值。
