# 正式实验执行日志（2026-11-15 启动）

全市 172 街道 × 4 类型，双配置消融。本文件是跨会话状态锚点——每阶段完成后更新勾选。

## 用户决策（2026-11-15）

1. **双配置消融**：baseline（全开关关=逐比特 v3 基线）→ agents（SYNPLAN_NEGOTIATION_ROUNDS=3 + SYNPLAN_DIAGNOSTIC_AGENTS=1）
2. **require-network 严格口径**：路网回退直线记 SKIP 不落指标（宁可缺行不留直线数字）
3. 立即启动（路网预构建 → baseline → agents → 仿真 → 消融表）

⚠️ DB 库表共享，agents 跑批会覆盖 baseline 库表行——**消融证据以各 run 目录 CSV 为准**（设计上 run 目录自包含）。

## run 目录

| 配置 | 目录 | 开关 |
|---|---|---|
| baseline | `experiments/run_20261115_baseline/` | 全默认（NEGOTIATION_ROUNDS=0, DIAGNOSTIC_AGENTS=0） |
| agents | `experiments/run_20261115_agents/` | NEGOTIATION_ROUNDS=3, DIAGNOSTIC_AGENTS=1 |

## 执行链与状态

- [x] ① 路网 GraphML 全量预构建——**完成 2026-11-15 17:14，172/172、28 min、0 失败**（graph_build_failures.txt 空）
- [x] ② baseline：rule-audit ✅（454 活跃绑定/160 消歧，run 目录自包含）→ **run_citywide 完成（2026-11-15，164.6 min，688/688 组合，SKIP 0，失败 0）**
- [x] ③ baseline 完成核验（2026-11-15）：
  - 诊断 688/688 行入库，**直线回退 0**（require-network 口径达成）；severity：critical 486 / high 115 / medium 49 / low 38
  - 优化 585 组合 × 3 方法 = 1755 行；**103 组合无优化行 = 设计语义"老城饱和街道不产生新增建议"**（8 条汉口/武昌老城街道×4 类全缺 + 71 组合散布；核验：99/103 覆盖率≥0.8、93 个 low severity、供给 15-47 个/街道、候选被密度约束滤光 excluded 8-15；边界案例宗关×幼儿园 cov 0.656/high）。诊断行仍完整，问题清单无遗漏
  - 核验脚本产物：outputs/check_missing_result.json、outputs/check_missing_cov.json
- [x] ④ agents：rule-audit ✅ → **run_citywide 完成（2026-11-15 20:1x → 11-16 凌晨，349.2 min，688/688 组合，SKIP 0，失败 0）**
- [x] ⑤ agents 完成核验（2026-11-16）：
  - **升级⑥全域验证通过：rules_nsga2 全部 275 行 audit 含 diagnostic_perception（100%）**；样本吴家山街道：三智能体 gap/severity/floor/step_factor 完整，诊断底线生效（覆盖 floor 0.811 > 现状 0.7983），severity 调制正确（high×0.75 / medium×1.0）
  - ⚠️ **发现并修复导出 bug**：run_citywide 收尾只导出批量 flush 后的残余优化行（两配置 CSV 均仅 24 行，应为 1755）；诊断 CSV 无此问题（全量列表）。修复：all_opt_rows 全量累积导出（scripts/run_citywide.py）。因 baseline DB 行已被 agents 覆盖，补救顺序：①先从当前 DB（=agents 状态）重导 1755 行入 agents 目录 ✅ ②后台重跑 baseline `--stages optimize`（任务 bw89s6j06，约 1.5-2h）恢复 baseline CSV。agents 的 DB 行被 baseline 重跑覆盖无碍——其 CSV 已自包含落袋
  - 跑批跨日说明：DB 按 updated_at=CURRENT_DATE 查会低估（11-15 晚+11-16 凌晨分摊），run 目录 CSV 为权威证据
  - 核验产物：outputs/check_agents_audit.json
- [x] ④⑤ 补救完成：baseline 重跑 `--stages optimize`（2026-11-16，exit 0）→ **baseline CSV 恢复 1755 行**（导出修复经实跑验证）；agents CSV 已先行落袋 1755 行。两个 run 目录证据均自包含 ✅
- [x] ⑥ 仿真完成（2026-11-16）：两配置典型 11 组合 × 3 轮各 33 行入库；三件产物（closed_loop_compare.csv / loop_audit.json / planner_top3.md）分别落两 run 目录/loop/
- [x] ⑦ 消融表完成：**experiments/ablation_20261115.md**（2026-11-16）。结论：
  - 表A 确定性验证 ✅：诊断 4 类型 CSV 两配置 md5 逐比特一致
  - 表B greedy/nsga2 ✅ 逐比特一致（协商界只进 Rules+NSGA-II，符合设计）
  - 表B rules_nsga2：585 组合中 6 个组合解变化——**明星案例蔡店街道×中学：cov 0.000→0.272（n_new 1→8）**（诊断感知+底线抬升迫使 NSGA-II 从"最少满足"转向真覆盖）；其余 5 个 ±0.001 量级微调
  - 表C 闭环 R2 持平（11 组合无差异）——典型组合不含蔡店中学，且其优化解两配置相同
  - 影响面小的原因（报告 6 章表述）：升级⑥仅在"临界不可行"街道起作用，多数街道协商界对 NSGA-II 最优解无约束力
- [ ] ⑧ 跑后刷新（待用户在场）：报告 8 章示范应用数字、4.2 教育 POI 段、18 图件重出、deliver 收编
- [x] 补充实验 1（2026-11-18）：**分层消融（表E）**——6 处变化 100% 落于 critical/high 层（critical 4/475、high 2/85、medium/low 0）；定性：1 底线修复（蔡店）+1 精简权衡（邾城省 2 设施）+4 噪声级；greedy/nsga2 全层逐比特零。详见 ablation_20261115.md 表E
- [x] 补充实验 2（2026-11-18）：**critical 面板闭环**——36 组合 × 3 轮 × 2 配置全绿（8.6+8.2 min，零失败）。R2：上升 1 / 持平 35 / **下降 0**；唯一差异=蔡店街道/中学（R0→R2 全程 eff 0→0.2724 穿透）；面板假设"重症普遍更优"未证实（1/36 咬合），结构性原因=协商界与静态界同源（diagnostic_relative 回退）——**此为绑定扩容升级的直接量化动机**。详见 ablation_20261115.md 表F
- [x] 补充实验 3（2026-11-18）：**协商协议参数响应面（表G）**——36 组合 × 8 参数点全绿（28.2 min，DB 1755→1755 零落库）。三发现：①咬合率全参数 singing 恒定 2/36（δ/floor/severity 均不调制）——"参数没调对"证伪，锁定锚点层根因；②**有效步长剂量-响应**：≤0.05→龙泉噪声、0.125→法泗噪声、≥0.20→谌家矶真实干预，阈值≈0.2；③floor 零影响——"约束激活即饱和"机制。severity 调制=反过度建设阀门
- [x] 补充实验 4（2026-11-18/19）：**半径通道扩容三臂消融（表H）**——67 条 service_radius 审计→三道质量闸→锚点表（幼500/小500/中500/医1000，医学修复 9B55 密度条款误胜缺陷）→方案R 实施（`resolve_radius` + 第四维智能体「支撑能力-半径」+ violation 第4参 + `SYNPLAN_RADIUS_CHANNEL` 默认关）。**三臂：基线 / gen1 2/36 (5.6%) / gen2 19/36 (52.8%)——分歧空间打开 9.4×**；增量 17/36 新咬合干净分层（gen1 两处原样保留）；分类=3 零覆盖突破（江夏梁子湖×3）+4 实质提升（武钢小学 +12.9pp 等）+1 精简增效（桐湖小学 n6→4 cov 持平）+9 微调（广域微降换半径合规）。谌家矶干预在默认配置即达成（表G 交叉印证第二压力轴）。73/73 测试全绿、DB 零落库。详见 ablation_20261115.md 表H
- [x] 补充实验 5（2026-11-19）：**半径通道全市验证（表H'）**——585 组合（688−103 老城饱和）`--stages optimize --require-network --no-persist`，157.1 min、SKIP 0、失败 0、DB 1755→1755 零落库。**三臂：gen1 6/585 (1.0%) → gen2 327/585 (55.9%)，增量 325，gen1 咬合 6 全保留丢失 0**。按类型：小学 64.7%/中学 61.3%/医疗 56.5%/幼 38.8%。Δcov 净正 133 : 净负 48 : 中性 146（≈2.8:1:3），中位 0（半数为纯重排）。**最大提升集中中心城区中学**（五里墩 n5→8 +43.8pp、杨园 +33.8pp、白沙洲 +32.1pp）；**最大代价 9 处 >5pp**（青山镇/中学 −11.1pp 广域覆盖换 500m 合规）。零覆盖突破 4（蔡店+江夏梁子湖×3，基线 gini≡0 伪值）。**老城 103 饱和组合仍 0 行（键集合 585 完全一致）**。面板↔全市 36/36 逐比特一致=通道生效+跨进程确定性。详见 ablation_20261115.md 表H'
- [ ] 第二代决策（待用户）：~~绑定扩容~~/~~参数响应面~~/~~半径通道扩容~~/~~全市验证~~ 全部完成。剩余：转⑧报告刷新（表E/F/G/H/H' 齐备）/ 中学锚点复核（500m 征求意见稿 vs GB50180 1000m，`RADIUS_MANUAL_OVERRIDE_M` 一行可切）/ 决策"半径通道是否进默认配置"

## 已知前提

- 跑批修复已验证：诊断行逐组合即时落库（原每 10 批量导致 optimize 读空/旧 diag）
- LLM 不参与跑批数值（run_citywide 全确定性；.env 的 GLM 只影响 ask 润色，与本实验无关）
- 舒安×小学等 W2 旧行将被本次跑批自然刷新
- 全程 seed=42；开关默认关与基线逐比特一致（73/73 测试断言）
