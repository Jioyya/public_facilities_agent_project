"""Export case street and buffer geometries in GeoJSON for reuse."""
import json
import sys
from pathlib import Path
import geopandas as gpd
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from synplan.db.postgis_client import PostGISClient
from synplan.reporting.cartography import MAP_CRS
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'outputs/第六章_限额实验修订工作稿/典型街道四联图'
with PostGISClient() as client:
    for folder in sorted(x for x in OUT.iterdir() if x.is_dir()):
        cfg=json.loads((folder/'map_config.json').read_text(encoding='utf8'))
        g=client.gdf('SELECT district_name AS street_name, geom FROM data.data_boundaries WHERE district_name=%s',[cfg['街道']]).to_crs(MAP_CRS)
        geom=g.geometry.union_all()
        layer=gpd.GeoDataFrame({'范围':['街道边界','规则服务半径几何外扩','供给查询几何外扩'],'距离米':[0,cfg['规则服务半径米'],cfg['供给查询缓冲米']]},geometry=[geom,geom.buffer(cfg['规则服务半径米']),geom.buffer(cfg['供给查询缓冲米'])],crs=MAP_CRS).to_crs('EPSG:4326')
        (folder/'buffers.geojson').write_text(layer.to_json(ensure_ascii=False),encoding='utf8')
print('已导出7个案例的街道和缓冲区图层')
