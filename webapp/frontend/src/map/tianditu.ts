import type { StyleSpecification } from 'maplibre-gl'

/** 天地图 XYZ 瓦片样式（CGCS2000≈WGS84，与项目数据同系无偏移）。 */
export function tiandituStyle(key: string): StyleSpecification {
  const subdomains = ['t0', 't1', 't2', 't3', 't4', 't5', 't6', 't7']
  const url = (layer: string) =>
    subdomains.map(
      (s) =>
        `https://${s}.tianditu.gov.cn/${layer}_w/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0` +
        `&LAYER=${layer}&STYLE=default&TILEMATRIXSET=w&FORMAT=tiles` +
        `&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&tk=${key}`,
    )

  return {
    version: 8,
    glyphs: 'https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf',
    sources: {
      'tdt-vec': {
        type: 'raster',
        tiles: url('vec'),
        tileSize: 256,
        maxzoom: 18,
      },
      'tdt-cva': {
        type: 'raster',
        tiles: url('cva'),
        tileSize: 256,
        maxzoom: 18,
      },
    },
    layers: [
      { id: 'tdt-vec', type: 'raster', source: 'tdt-vec', paint: { 'raster-opacity': 1 } },
      { id: 'tdt-cva', type: 'raster', source: 'tdt-cva', paint: { 'raster-opacity': 0.9 } },
    ],
  }
}

export const WUHAN_CENTER: [number, number] = [114.305, 30.593]
export const WUHAN_ZOOM = 8.6
