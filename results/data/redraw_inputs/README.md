# 独立重绘空间输入

正式点位和轮次来自experiments/outputs/quota-citywide-20261126/PassA、PassB及PassA/audit.jsonl；未重新运行协商或优化。边界、人口、供给通过当前配置数据库只读导出为data/redraw_inputs中的独立快照，不宣称该快照等同历史数据库冻结。

批次子目录中：boundaries.geojson为172街道边界；街道拼音_设施_population.json保存人口点坐标及需求字段；supply.json保存1250米供给查询范围内的现状设施及街道内/外标记；spatial_sources.json记录导出说明。空间快照不含报告图片、旧输出图片或模型密钥。点位不来自这里，而来自experiments正式结果。

25/26默认复用快照；--refresh-spatial-inputs显式从数据库只读刷新，可能改变空间上下文和图片字节，应核对版本。天地图瓦片仍使用project/cache中的离线缓存，缺失可用边界底图；不自动请求网络。

README仅保留到三级：results为第一级，fig/tab/data/draw为第二级，其下目录为第三级。更深层文件的说明统一汇总到上级README和逐文件复现清单。
