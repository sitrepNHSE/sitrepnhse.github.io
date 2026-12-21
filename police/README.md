# Police liaison map: National Highways roads by police force

Page: https://sitrepnhse.github.io/police/

Interactive map of the roads National Highways is responsible for (the Strategic Road Network in England),
with each stretch coloured by the police force area it lies in. Kent, Surrey, Sussex, Hampshire & Isle of Wight,
Dorset and the Metropolitan Police each have their own colour; roads in other forces are grey. City of London
Police is not shown: the National Highways network has no roads inside the City of London, and its area is drawn as part of the Metropolitan Police area.

* `index.html` - the map (Leaflet 1.9.4, OpenStreetMap basemap).
* `data/srn_by_force.geojson` - all SRN segments, split at police force boundaries (compact properties:
  `r` road, `f` force key or `other`, `n` force name when `other`, `t` type c/s/l/r/v, `km`, `b`=1 if a crossing outside the coastline boundary).
* `data/police_force_areas.geojson` - police force area outlines (ultra generalised).
* `data/downloads/` - per-force GeoJSON, KML and KMZ for Kent, Surrey, Sussex, Hampshire & Isle of Wight, Dorset,
  and Metropolitan, plus a combined file for all six.
* `build_police_map.py`, `fetch_layer.py` - how the data was produced (see below).

## Data sources and licences

| Data | Source | Licence |
| --- | --- | --- |
| Strategic Road Network geometry | National Highways Network Model (Public), Link layer: https://www.data.gov.uk/dataset/a15ee547-8503-4388-a670-ab352ab86f2a/network-model-public and https://opendata.nationalhighways.co.uk/maps/4b64217e40dc48ebb38315a9a95c96e5 (service: https://services-eu1.arcgis.com/mZXeBXkkZpekxjXT/arcgis/rest/services/Network_Model_Public_view2/FeatureServer/1) | Open Government Licence v3.0 |
| Police force areas | ONS Open Geography Portal, Police Force Areas (December 2024) Boundaries EW: BGC (generalised 20 m) for clipping, BUC (ultra generalised 500 m) for outlines. https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/Police_Force_Areas_Dec_2024_EW_BGC/FeatureServer and https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/Police_Force_Areas_Dec_2024_EW_BUC/FeatureServer | Open Government Licence v3.0 |
| Basemap | OpenStreetMap tiles | © OpenStreetMap contributors, ODbL |

December 2024 is the latest boundary release; the ONS Police Force Areas names and codes lists for December 2025
and December 2026 have the same codes and names for England and Wales.

## Rebuilding the data

    python3 fetch_layer.py 1 raw/links.geojson          # downloads the Network Model Link layer (paged)
    # download the two boundary files to raw/pfa2024_bgc.geojson and raw/pfa2024_buc.geojson (query?where=1=1&outFields=...&outSR=27700&f=geojson)
    python3 build_police_map.py                          # writes out/, then copy out/*.geojson and out/downloads to data/

Method: SRN links are split where they cross a police force boundary and each piece is assigned to the force it
lies in. Pieces outside every force polygon (mostly estuary and river crossings below mean high water, e.g. the
Dartford Crossing, about 24 km of carriageway in total) are assigned to the nearest force within 3 km. Pieces are
merged by road, force and link type, simplified to 12 m and written as WGS84 GeoJSON. Lengths are carriageway-km
measured in British National Grid: both carriageways of a dual carriageway count separately, and slip roads are included.

## Caveats

* Where a force boundary runs along a road, short stretches can be assigned to the neighbouring force.
* Boundaries are the ONS statistical boundaries; operational policing arrangements can differ locally.
* Unofficial personal project, not a National Highways or police service.
