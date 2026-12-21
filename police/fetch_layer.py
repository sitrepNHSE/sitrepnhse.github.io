import json, sys, urllib.request, urllib.parse
S='https://services-eu1.arcgis.com/mZXeBXkkZpekxjXT/arcgis/rest/services/Network_Model_Public_view2/FeatureServer'
L=sys.argv[1]; out=sys.argv[2]
feats=[]; off=0
while True:
    q=urllib.parse.urlencode(dict(where='1=1',outFields='*',returnGeometry='true',f='geojson',outSR='27700',geometryPrecision='1',resultOffset=off,resultRecordCount=2000,orderByFields='objectid'))
    d=json.load(urllib.request.urlopen(f'{S}/{L}/query?{q}', timeout=120))
    fs=d.get('features',[])
    if not fs: break
    feats+=fs; off+=len(fs)
    if len(fs)<2000 and not d.get('properties',{}).get('exceededTransferLimit'): break
json.dump({'type':'FeatureCollection','features':feats}, open(out,'w'))
print(L,len(feats))
