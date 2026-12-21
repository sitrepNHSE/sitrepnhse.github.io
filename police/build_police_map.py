#!/usr/bin/env python3
"""Build the data for the SRN police force map (police/ on sitrepnhse.github.io).

Inputs (downloaded into ./raw, both Open Government Licence v3.0):
  raw/links.geojson     National Highways Network Model (Public), layer 1 "Link" (carriageway links),
                        https://services-eu1.arcgis.com/mZXeBXkkZpekxjXT/arcgis/rest/services/Network_Model_Public_view2/FeatureServer/1
                        (paged download; see fetch_layer.py)
  raw/pfa2024_buc.geojson  ONS Police Force Areas (December 2024) Boundaries EW BUC (ultra generalised 500 m), used only
                        for drawing the outlines: https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/Police_Force_Areas_Dec_2024_EW_BUC/FeatureServer/0
  raw/pfa2024_bgc.geojson  ONS Police Force Areas (December 2024) Boundaries EW BGC (generalised 20 m, clipped to coast),
                        https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/Police_Force_Areas_Dec_2024_EW_BGC/FeatureServer/0

Method:
  * Links are split where they cross a police force area boundary (overlay intersection).
  * Links (or parts) outside every force polygon, e.g. estuary / river crossings below mean high water such as the
    Dartford Crossing, are given to the nearest force within 3 km.
  * Pieces are merged per road + force + link type into continuous segments, simplified (Douglas-Peucker) and
    written as WGS84 GeoJSON (5 d.p.).
  * Lengths are carriageway-km (each carriageway of a dual carriageway counted separately, slips included),
    measured in British National Grid before simplification.

Usage: python build_police_map.py   (run from the folder containing raw/; writes ./out)
"""
import json, os, re, zipfile
from xml.sax.saxutils import escape
import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, 'raw')
OUT = os.path.join(HERE, 'out')
os.makedirs(OUT, exist_ok=True)

FOCUS = {  # ONS name -> (display name, slug)
    'Kent': ('Kent Police', 'kent'),
    'Surrey': ('Surrey Police', 'surrey'),
    'Sussex': ('Sussex Police', 'sussex'),
    'Hampshire': ('Hampshire & Isle of Wight Constabulary', 'hampshire-isle-of-wight'),
    'Dorset': ('Dorset Police', 'dorset'),
    'Metropolitan Police': ('Metropolitan Police', 'metropolitan'),
}
TYPE = {'DC': 'Carriageway', 'SC': 'Carriageway', 'DL': 'Carriageway', 'EA': 'Carriageway',
        'SL': 'Slip road', 'L': 'Link road', 'R': 'Roundabout', 'SR': 'Service road'}
SIMPLIFY_M = 12
BOUNDARY_SIMPLIFY_M = 100
NEAR_M = 3000

links = gpd.read_file(os.path.join(RAW, 'links.geojson'))
links = links.set_crs(27700, allow_override=True) if links.total_bounds[2] > 1000 else links.to_crs(27700)
pfa = gpd.read_file(os.path.join(RAW, 'pfa2024_bgc.geojson'))  # used for clipping (accurate boundaries)
pfa_disp = gpd.read_file(os.path.join(RAW, 'pfa2024_buc.geojson'))  # ultra generalised (500 m), used only for the outlines drawn on the map
pfa = pfa.set_crs(27700, allow_override=True) if pfa.total_bounds[2] > 1000 else pfa.to_crs(27700)
pfa = pfa[['PFA24CD', 'PFA24NM', 'geometry']]

links = links[links.operationalstate == 'O'].copy()
links['road'] = links.roadname.fillna('').str.strip()
links.loc[links.road.str.lower().str.startswith('unclassified'), 'road'] = 'Unclassified link'
links['type'] = links.linkform.map(TYPE).fillna('Carriageway')
keep = ['objectid', 'road', 'type', 'geometry']

inside = gpd.overlay(links[keep], pfa, how='intersection', keep_geom_type=True)
outside = gpd.overlay(links[keep], pfa[['geometry']], how='difference', keep_geom_type=True)
near = gpd.sjoin_nearest(outside[keep], pfa, how='left', max_distance=NEAR_M, distance_col='dist')
near = near[~near.index.duplicated()]
near = near[near.PFA24NM.notna()].copy()
near['bridged'] = True
inside['bridged'] = False
parts = pd.concat([inside, near[keep + ['PFA24CD', 'PFA24NM', 'bridged']]], ignore_index=True)
parts = gpd.GeoDataFrame(parts, geometry='geometry', crs=27700)
parts = parts.explode(index_parts=False)
parts = parts[parts.geom_type == 'LineString']

rows = []
for (road, force, code, typ, brg), grp in parts.groupby(['road', 'PFA24NM', 'PFA24CD', 'type', 'bridged']):
    km = grp.length.sum() / 1000
    merged = linemerge(MultiLineString(list(grp.geometry.values))) if len(grp) > 1 else grp.geometry.iloc[0]
    geoms = [merged] if merged.geom_type == 'LineString' else list(merged.geoms)
    bridged = bool(brg)
    for gm in geoms:
        rows.append(dict(road=road, force=force, code=code, type=typ, bridged=bridged, geometry=gm, _gkm=km))
seg = gpd.GeoDataFrame(rows, geometry='geometry', crs=27700)
seg['km'] = (seg.length / 1000).round(2)
# distribute nothing: km is per piece
seg['focus'] = seg.force.isin(FOCUS)
seg['force_name'] = seg.force.map(lambda f: FOCUS[f][0] if f in FOCUS else f + ' Police')
seg.loc[seg.force == 'Hampshire', 'force_name'] = FOCUS['Hampshire'][0]
seg['geometry'] = seg.geometry.simplify(SIMPLIFY_M, preserve_topology=False)
seg = seg.sort_values(['focus', 'force', 'road'], ascending=[False, True, True]).reset_index(drop=True)

def road_key(r):
    m = re.match(r'([MA])(\d+)', r or '')
    return (0 if m and m.group(1) == 'M' else 1, int(m.group(2)) if m else 999, r)

def to_wgs(g):
    g = g.to_crs(4326).copy()
    def rnd(geom):
        if geom.geom_type == 'LineString':
            return LineString([(round(x, 5), round(y, 5)) for x, y in geom.coords])
        return geom
    g['geometry'] = g.geometry.apply(rnd)
    return g

cols = ['road', 'force_name', 'force', 'code', 'type', 'km', 'focus', 'bridged', 'geometry']
wgs = to_wgs(seg[cols].rename(columns={'force_name': 'force', 'force': 'ons_force'}))
compact = wgs.copy()
compact['f'] = compact.ons_force.map(lambda f: FOCUS[f][1] if f in FOCUS else 'other')
compact['tt'] = compact['type'].map({'Carriageway': 'c', 'Slip road': 's', 'Link road': 'l', 'Roundabout': 'r', 'Service road': 'v'})
def write_compact(gdf, path):
    feats = []
    for _, r in gdf.iterrows():
        props = {'r': r.road, 'f': r.f, 't': r.tt, 'km': r.km}
        if r.f == 'other': props['n'] = r.force
        if r.bridged: props['b'] = 1
        feats.append({'type': 'Feature', 'properties': props,
                      'geometry': {'type': 'LineString', 'coordinates': [[x, y] for x, y in r.geometry.coords]}})
    json.dump({'type': 'FeatureCollection', 'features': feats}, open(path, 'w'), separators=(',', ':'))
write_compact(compact, os.path.join(OUT, 'srn_by_force.geojson'))

# boundaries (generalised further for display)
b = pfa_disp[['PFA24CD', 'PFA24NM', 'geometry']].copy()
b = b.set_crs(27700, allow_override=True) if b.total_bounds[2] > 1000 else b.to_crs(27700)
b['force'] = b.PFA24NM.map(lambda f: FOCUS[f][0] if f in FOCUS else f + ' Police')
b.loc[b.PFA24NM == 'Hampshire', 'force'] = FOCUS['Hampshire'][0]
b['focus'] = b.PFA24NM.isin(FOCUS)
# City of London Police is not shown (no National Highways roads there): draw its area as part of the Met
_city = b.PFA24NM == 'London, City of'
_met = b.PFA24NM == 'Metropolitan Police'
if _city.any() and _met.any():
    from shapely.ops import unary_union
    b.loc[_met, 'geometry'] = [unary_union([b.loc[_met, 'geometry'].iloc[0], b.loc[_city, 'geometry'].iloc[0]])]
    b = b[~_city]
b['geometry'] = b.geometry.simplify(BOUNDARY_SIMPLIFY_M, preserve_topology=True)
b = b.to_crs(4326)[['force', 'PFA24NM', 'focus', 'geometry']].rename(columns={'PFA24NM': 'ons_force'})
bf = []
for _, r in b.iterrows():
    from shapely.geometry import mapping
    def rc(c):
        return [rc(x) for x in c] if isinstance(c, (list, tuple)) and c and isinstance(c[0], (list, tuple)) else [round(c[0], 4), round(c[1], 4)]
    gm = mapping(r.geometry); gm = {'type': gm['type'], 'coordinates': rc(gm['coordinates'])}
    bf.append({'type': 'Feature', 'properties': {'force': r.force, 'ons_force': r.ons_force, 'focus': bool(r.focus)}, 'geometry': gm})
json.dump({'type': 'FeatureCollection', 'features': bf}, open(os.path.join(OUT, 'police_force_areas.geojson'), 'w'), separators=(',', ':'))

# per-force downloads
dl = os.path.join(OUT, 'downloads'); os.makedirs(dl, exist_ok=True)

def kml_coords(geom):
    return ' '.join(f'{x:.5f},{y:.5f}' for x, y in geom.coords)

def write_kml(gdf, name, path):
    pm = []
    for _, r in gdf.iterrows():
        geoms = [r.geometry] if r.geometry.geom_type == 'LineString' else list(r.geometry.geoms)
        lines = ''.join(f'<LineString><tessellate>1</tessellate><coordinates>{kml_coords(g)}</coordinates></LineString>' for g in geoms)
        if len(geoms) > 1: lines = f'<MultiGeometry>{lines}</MultiGeometry>'
        pm.append(f'<Placemark><name>{escape(r.road)}</name><description>{escape(r.road)} - {escape(r.force)} ({escape(r.type)}, {r.km} km)</description>'
                  f'<styleUrl>#srn</styleUrl><ExtendedData>'
                  f'<Data name="road"><value>{escape(r.road)}</value></Data><Data name="police_force"><value>{escape(r.force)}</value></Data>'
                  f'<Data name="type"><value>{escape(r.type)}</value></Data><Data name="carriageway_km"><value>{r.km}</value></Data>'
                  f'</ExtendedData>{lines}</Placemark>')
    doc = ('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           f'<name>{escape(name)}</name>'
           '<Style id="srn"><LineStyle><color>ff0000ff</color><width>4</width></LineStyle></Style>'
           + ''.join(pm) + '</Document></kml>\n')
    open(path, 'w').write(doc)

summary = []
for ons, (disp, slug) in FOCUS.items():
    sub = wgs[wgs.ons_force == ons].drop(columns=['focus'])
    gj = os.path.join(dl, f'srn_{slug}.geojson')
    sub.to_file(gj, driver='GeoJSON', COORDINATE_PRECISION=5)
    kl = os.path.join(dl, f'srn_{slug}.kml')
    write_kml(sub, f'National Highways roads in {disp}', kl)
    summary.append(dict(force=disp, slug=slug, segments=len(sub), roads=sorted(sub.road.unique(), key=road_key)))

allf = wgs[wgs.focus].drop(columns=['focus'])
allf.to_file(os.path.join(dl, 'srn_six_forces.geojson'), driver='GeoJSON', COORDINATE_PRECISION=5)
write_kml(allf, 'National Highways roads by police force (Kent, Surrey, Sussex, Hampshire & IoW, Dorset, Metropolitan)',
          os.path.join(dl, 'srn_six_forces.kml'))
for base in [f'srn_{s}' for _, s in FOCUS.values()] + ['srn_six_forces']:
    with zipfile.ZipFile(os.path.join(dl, base + '.kmz'), 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(dl, base + '.kml'), base + '.kml')

# stats: carriageway-km per force from unsimplified parts
st = parts.assign(km=parts.length / 1000).groupby('PFA24NM').agg(carriageway_km=('km', 'sum'))
st['segments'] = seg.groupby('force').size()
st['roads'] = seg.groupby('force').road.nunique()
st = st.sort_values('carriageway_km', ascending=False).round(1)
st.to_csv(os.path.join(OUT, 'stats_by_force.csv'))
json.dump(summary, open(os.path.join(OUT, 'focus_summary.json'), 'w'), indent=1)
print(st.to_string())
print('bridged km', round(parts[parts.bridged].length.sum() / 1000, 2), 'segments', len(seg))
for s in summary: print(s['force'], s['segments'], ' '.join(s['roads']))
