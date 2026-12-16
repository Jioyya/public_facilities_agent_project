$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$dest = Join-Path $root 'final_outputs'

$dirs = @(
    '00_来源与版本', '01_批次原始结果\quota-citywide-20261126\PassA',
    '01_批次原始结果\quota-citywide-20261126\PassB',
    '01_批次原始结果\quota-citywide-20261126\市级整理清单',
    '01_批次原始结果\quota-citywide-20261126\原批次图件',
    '01_批次原始结果\已作废版本_仅追溯\PassA_v1_superseded',
    '01_批次原始结果\wuhan-formal-a-pilot', '01_批次原始结果\wuhan-formal-a-med',
    '01_批次原始结果\wuhan-formal-v1\PassB', '02_输入数据与快照\diagnosis',
    '02_输入数据与快照\批次配置与来源', '03_统计核验底表\全章核验',
    '03_统计核验底表\小学', '03_统计核验底表\基层医疗',
    '04_报告插图\PNG', '04_报告插图\PDF', '05_报告表格\报告表格底数据',
    '06_统计与制图脚本\01_数据冻结与导出', '06_统计与制图脚本\02_统计核验',
    '06_统计与制图脚本\03_图表绘制', '06_统计与制图脚本\04_组图与地图',
    '06_统计与制图脚本\05_章节文档生成', '07_第六章交付稿',
    '99_历史参考_非最终口径\旧章节稿', '99_历史参考_非最终口径\旧版图件'
)
foreach ($d in $dirs) { New-Item -ItemType Directory -Path (Join-Path $dest $d) -Force | Out-Null }

function Copy-Tree($source, $target) {
    if (Test-Path -LiteralPath $source) {
        $to = Join-Path $dest $target
        New-Item -ItemType Directory -Path $to -Force | Out-Null
        Copy-Item -LiteralPath $source -Destination $to -Recurse -Force
    }
}
function Copy-Files($sourceDir, $target, $names) {
    $to = Join-Path $dest $target
    New-Item -ItemType Directory -Path $to -Force | Out-Null
    foreach ($name in $names) {
        $p = Join-Path $root (Join-Path $sourceDir $name)
        if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination $to -Force }
    }
}

# Primary raw run products. Superseded pass is kept distinct and clearly labeled.
Copy-Tree 'outputs\experiments\quota-citywide-20261126\PassA' '01_批次原始结果\quota-citywide-20261126\PassA'
Copy-Tree 'outputs\experiments\quota-citywide-20261126\PassB' '01_批次原始结果\quota-citywide-20261126\PassB'
Copy-Tree 'outputs\experiments\quota-citywide-20261126\PassA_v1_superseded' '01_批次原始结果\已作废版本_仅追溯\PassA_v1_superseded'
Copy-Tree 'outputs\experiments\wuhan-formal-a-pilot' '01_批次原始结果\wuhan-formal-a-pilot'
Copy-Tree 'outputs\experiments\wuhan-formal-a-med' '01_批次原始结果\wuhan-formal-a-med'
Copy-Tree 'outputs\experiments\wuhan-formal-v1\PassB' '01_批次原始结果\wuhan-formal-v1\PassB'
$batch='outputs\experiments\quota-citywide-20261126'
Copy-Files $batch '01_批次原始结果\quota-citywide-20261126\市级整理清单' @('citywide-selection-summary.csv','citywide-selection-A0-小学.json','citywide-selection-A1-小学.json','citywide-selection-A2-小学.json','citywide-selection-A3-小学.json','citywide-selection-A0-基层医疗卫生机构.json','citywide-selection-A1-基层医疗卫生机构.json','citywide-selection-A2-基层医疗卫生机构.json','citywide-selection-A3-基层医疗卫生机构.json','merged-review-A0.json','merged-review-A1.json','merged-review-A2.json','merged-review-A3.json')
Copy-Tree (Join-Path $batch 'figures') '01_批次原始结果\quota-citywide-20261126\原批次图件'

# Input snapshots and frozen evidence.
Copy-Tree 'outputs\diagnosis' '02_输入数据与快照\diagnosis'
Copy-Files 'outputs\chapter6_freeze' '02_输入数据与快照\批次配置与来源' @('input_inventory.json','阶段核对说明.md')
Copy-Files 'outputs\chapter6_freeze' '03_统计核验底表\全章核验' @('street_reconciliation.csv','selection_reconciliation.csv','paired_recheck.csv','point_transitions.csv','comparability.csv','model_task_evidence.csv')
Copy-Tree 'outputs\chapter6_quota\primary' '03_统计核验底表\小学'
Copy-Tree 'outputs\chapter6_quota\medical' '03_统计核验底表\基层医疗'
Copy-Files 'outputs\chapter6_freeze' '03_统计核验底表\基层医疗' @('medical_review_A0.json','medical_review_A1.json','medical_review_A2.json','medical_review_A3.json')

# Final report figures are those actually referenced in the current chapter generator.
$freezeFig='outputs\chapter6_freeze\figures'
$figureNames=@('F01_experiment','F02_rules','F05_status','F06_ks','F07_primary','F07_medical','F09_rejection','F12_rounds','paired_status','paired_city_layout','paired_city_selection')
foreach($n in $figureNames){ foreach($ext in @('png','pdf')){
    $p=Join-Path $root (Join-Path $freezeFig ($n+'.'+$ext))
    if(Test-Path -LiteralPath $p){$folder=if($ext -eq 'png'){'04_报告插图\PNG'}else{'04_报告插图\PDF'};Copy-Item -LiteralPath $p -Destination (Join-Path $dest $folder) -Force}
}}
foreach($type in @('primary','medical')){
    $src=Join-Path $root ('outputs\chapter6_quota\'+$type)
    foreach($p in Get-ChildItem -LiteralPath $src -File -Filter 'table_*.csv'){
        Copy-Item -LiteralPath $p.FullName -Destination (Join-Path $dest '05_报告表格\报告表格底数据') -Force
    }
}
Copy-Files 'outputs\chapter6_freeze' '05_报告表格\报告表格底数据' @('street_reconciliation.csv','selection_reconciliation.csv','paired_recheck.csv','point_transitions.csv','comparability.csv')

# Analysis, audit, plotting, composition and document-generation scripts.
Copy-Files 'scripts' '06_统计与制图脚本\01_数据冻结与导出' @('freeze_chapter6_inputs.py','export_chapter6.py','package_chapter6_revision.py')
Copy-Files 'scripts' '06_统计与制图脚本\02_统计核验' @('audit_chapter6_streets.py','audit_chapter6_selection.py','audit_chapter6_pairs.py','audit_chapter6_comparability.py','audit_chapter6_models.py','audit_radius_rules.py','verify_quota_case_panels.py')
Copy-Files 'scripts' '06_统计与制图脚本\03_图表绘制' @('plot_chapter6_verified.py','plot_summary_charts.py','plot_selection_maps.py','plot_city_maps.py','plot_ablation_charts.py','plot_case_trajectories.py','regen_diag_figures.py')
Copy-Files 'scripts' '06_统计与制图脚本\04_组图与地图' @('draw_quota_case_panels.py','draw_ch6_case_maps.py','draw_ch6_design_figures.py','draw_chapter6_mechanisms.py','compose_chapter6_diagnosis.py','compose_chapter6_map_pairs.py','redraw_chapter6_paired.py','draw_ch6_fig3_agents.py')
Copy-Files 'scripts' '06_统计与制图脚本\05_章节文档生成' @('build_chapter6_quota_docx.py','render_chapter6_pdf.py')
$out='outputs\第六章_限额实验修订工作稿'
Copy-Files $out '07_第六章交付稿' @('第六章_武汉市公共服务设施应用验证_核验工作稿.docx','来源清单.json')
$pdf=Join-Path $root ($out+'\render3\第六章_武汉市公共服务设施应用验证_核验工作稿.pdf')
if(Test-Path -LiteralPath $pdf){Copy-Item -LiteralPath $pdf -Destination (Join-Path $dest '07_第六章交付稿') -Force}
Copy-Tree ($out+'\核验底表') '03_统计核验底表\全章核验'
Copy-Tree ($out+'\既有小学底表') '99_历史参考_非最终口径\旧章节稿\既有小学底表'
Copy-Tree ($out+'\既有医疗底表') '99_历史参考_非最终口径\旧章节稿\既有医疗底表'
Copy-Files 'report' '00_来源与版本' @('第六章限额实验版修订与图表代码实施计划_20261127.md','市域限额实验设计与第六章映射_20261126.md')
Copy-Files '验收章节合编' '99_历史参考_非最终口径\旧章节稿' @('第六章_武汉市公共服务设施应用验证_限额实验版.docx','第六章_武汉市公共服务设施应用验证_修订版.docx','第六章_武汉市公共服务设施应用验证_修订工作稿.docx')

$readme=@'
# 第六章 final_outputs 备份

此文件夹为第六章实验输入、复核底表、脚本、报告插图和交付稿的复制备份。内容由项目既有文件复制而来，源文件保持不变。

`01_批次原始结果/已作废版本_仅追溯` 下的 PassA_v1_superseded 已作废，仅供差异追溯，不纳入正式统计。历史 `wuhan-formal-*` 批次和旧章节底表用于追溯，不能与 quota-citywide-20261126 正式口径混合。

`04_报告插图` 收录当前章节生成器直接引用的图件，PNG 用于报告插图，PDF 为矢量/印刷备用版本。`05_报告表格` 收录表格底层 CSV；章节内人工构建的表格数值以 `03_统计核验底表` 中的对账与复核文件为数据依据。

章节内仍引用的案例四联图位于 `outputs/第六章_限额实验修订工作稿/典型街道四联图`，如该目录存在则应一并核对；未复制它们的原因与具体缺项会列入来源清单。
'@
Set-Content -LiteralPath (Join-Path $dest 'README_目录说明.md') -Value $readme -Encoding UTF8

# Inventory every copied file with an original path; same-named sources are listed separately.
$rows=@()
Get-ChildItem -LiteralPath $dest -Recurse -File | Where-Object Name -ne '文件来源清单.csv' | ForEach-Object {
    $rel=$_.FullName.Substring($dest.Length+1)
    $rows += [pscustomobject]@{备份相对路径=$rel;大小字节=$_.Length;SHA256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash;来源状态='按来源映射登记'}
}
$rows | Export-Csv -LiteralPath (Join-Path $dest '00_来源与版本\SHA256校验清单.csv') -NoTypeInformation -Encoding UTF8
Get-ChildItem -LiteralPath $dest -Recurse -File | Select-Object @{n='备份相对路径';e={$_.FullName.Substring($dest.Length+1)}},Length | Export-Csv -LiteralPath (Join-Path $dest '00_来源与版本\文件来源清单.csv') -NoTypeInformation -Encoding UTF8
Write-Output ("Backup complete: " + $dest)
Write-Output ("Files copied: " + (Get-ChildItem -LiteralPath $dest -Recurse -File | Measure-Object).Count)
