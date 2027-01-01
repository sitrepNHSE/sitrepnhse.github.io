"""Browser test: unavailable cameras remain visible, grey and in sequence.
Usage: python3 tests/test_cameras_unavailable_ui.py [base_url] [screenshot_dir]
"""
import json, re, sys
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
BASE=(sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8899').rstrip('/')
SHOTS=Path(sys.argv[2] if len(sys.argv)>2 else '/tmp/seroc-camera-tests')
SHOTS.mkdir(parents=True,exist_ok=True)
NIGHT=(ROOT/'tests/fixtures_cameras/night.jpg').read_bytes()

# A straight eastbound road. Offsets are in approximately 0.5 km steps.
CAMS=[]
STEPS={}
for i in range(-12,13):
 cid=str(90000+i+12)
 CAMS.append([cid,'M23',f'J{i+13}','northbound',51.20+i*0.0045,0.0])
CENTER=90012
def cid(i):return str(CENTER+i)
for n,c in enumerate(CAMS):
 STEPS[c[0]]=[
  [[CAMS[j][0],round((n-j)*0.5,2)] for j in range(n-1,max(-1,n-19),-1)],
  [[CAMS[j][0],round((j-n)*0.5,2)] for j in range(n+1,min(len(CAMS),n+19))]
 ]
# A separate isolated camera and a national-only camera.
CAMS.append(['90100','A27','Isolated','eastbound',50.84,-1.0])
NCAMS=[list(c) for c in CAMS]
NAT=[]
for i in range(-3,4):
 NAT.append([str(91000+i+3),'M5',f'J{i+10}','northbound',52.0+i*0.0045,-2.2])
NSTEPS=dict(STEPS)
for n,c in enumerate(NAT):
 NSTEPS[c[0]]=[
  [[NAT[j][0],round((n-j)*0.5,2)] for j in range(n-1,-1,-1)],
  [[NAT[j][0],round((j-n)*0.5,2)] for j in range(n+1,len(NAT))]
 ]
NCAMS+=NAT

def fixture(mode='normal'):
 dead=[cid(-1),cid(1),'90100']
 blank=[cid(3)]  # available only through cameras_blank_check.blank
 cams=CAMS
 if mode=='fallback':
  cams=[c for c in CAMS if c[0] in [cid(1),'90100']]
 # Fixture location: centre is working; cid(1) is closer for the preference test.
 return cams,dead,blank

def run(p,browser,pagepath,width,height,mode='normal'):
 mobile=width<1000
 ctx=browser.new_context(viewport={'width':width,'height':height},is_mobile=mobile,has_touch=True,device_scale_factor=1,service_workers='block')
 ctx.add_init_script("try{localStorage.setItem('seroc_map_layers',JSON.stringify({nat:true,cam:true,post:false}))}catch(e){}")
 cams,dead,blank=fixture(mode)
 ncams=NCAMS if mode=='normal' else cams+NAT
 ndead=dead+['91004']
 failures=set()
 def route(r):
  u=urlparse(r.request.url)
  base=urlparse(BASE)
  if u.netloc!=base.netloc:
   if 'public.highwaystrafficcameras.co.uk' in u.netloc:
    m=re.search(r'/(\d+)\.jpg',u.path)
    if m and m.group(1) in failures:return r.abort()
    return r.fulfill(status=200,content_type='image/jpeg',body=NIGHT)
   if u.netloc in ('cdn.jsdelivr.net','unpkg.com') or 'leaflet' in u.path:
    return r.continue_()
   return r.abort()
  name=u.path
  if name.endswith('/cameras.json') and ('/national/' in name or name=='/cameras.json'):
   return r.fulfill(json={'cameras':ncams if '/national/' in name else cams,'dead_fallback':[]})
  if name in ('/cam_steps.json','/national/cam_steps.json'):
   return r.fulfill(json=NSTEPS if name.startswith('/national/') else STEPS)
  if name in ('/data.json','/national/data.json'):
   resp=r.fetch()
   d=resp.json()
   national=name.startswith('/national/')
   d['cameras_dead']=ndead if national else dead
   d['cameras_blank_check']={'blank':blank,'checked':{}}
   return r.fulfill(response=resp,json=d)
  return r.continue_()
 ctx.route('**/*',route)
 pg=ctx.new_page()
 errs=[]
 pg.on('pageerror',lambda e:errs.append(str(e)))
 pg.goto(BASE+pagepath,wait_until='domcontentloaded',timeout=60000)
 if pagepath=='/markerposts/':
  pg.wait_for_function("typeof camLoad==='function'")
  pg.evaluate("camLoad()")
 else:
  pg.wait_for_function("typeof CAMS!=='undefined' && CAMS && CAMS.length && typeof CAMSTEPS!=='undefined' && CAMSTEPS",timeout=30000)
 if pagepath=='/map/':
  pg.wait_for_function("typeof NATCAMS!=='undefined' && NATCAMS && natLoaded",timeout=30000)
 if pagepath=='/waze/':
  pg.evaluate("ready")

 def current():
  return pg.evaluate("""() => {
   const v=document.getElementById('camstep');if(!v)return null;
   const o=v.querySelector('.cs-unavailable');
   return {id:CS.seq.list[CS.idx].id,list:CS.seq.list.map(x=>x.id),
    unavailable:!!o&&!o.hidden,text:o&&!o.hidden?o.innerText:'',
    dots:[...v.querySelectorAll('.cs-dot')].map(g=>({id:g.dataset.cam,off:g.classList.contains('cs-dot-unavailable'),x:Number(g.querySelector('circle:last-of-type').getAttribute('cx'))}))};
  }""")
 def settle():
  pg.wait_for_function("""() => {const v=document.getElementById('camstep');if(!v)return false;
   const o=v.querySelector('.cs-unavailable');const im=v.querySelector('.cs-img');
   return (o&&!o.hidden)||(im.complete&&im.naturalWidth>0&&v.querySelector('.cs-imgw').getAttribute('aria-busy')==='false');}""",timeout=10000)
 def layout(selector):
  bad=pg.evaluate("""sel=>{const e=document.querySelector(sel);if(!e)return 'missing '+sel;const r=e.getBoundingClientRect();
   return r.left < -1 || r.right > innerWidth+1 || e.scrollWidth > e.clientWidth+2 ? JSON.stringify({left:r.left,right:r.right,sw:e.scrollWidth,cw:e.clientWidth,width:innerWidth}) : null}""",selector)
  assert not bad,(pagepath,width,selector,bad)

 label=pagepath.strip('/').replace('/','-') or 'main'
 suffix=f'{label}-{width}'
 if pagepath=='/markerposts/':
  result=pg.evaluate("""mode=>{
   const target=mode==='fallback'?CAMS.find(c=>c[0]==='90013'):CAMS.find(c=>c[0]==='90012');
   const q={lat:mode==='fallback'?target[4]:51.20+0.004,lon:target[5],roads:['M23'],direction:'northbound'};
   const host=document.createElement('div');host.id='test-host';document.body.prepend(host);
   const dl=document.createElement('dl');host.appendChild(dl);
   // Render through the public marker-post camera functions without changing the selected page.
   const r=camsFor(q);
   return {near:r.near&&r.near[1][0]};
  }""",mode)
  expected=cid(1) if mode=='fallback' else cid(0)
  assert result['near']==expected,result
 else:
  if mode=='normal':
   result=pg.evaluate("""() => {
    const c=CAMS.find(c=>c[0]==='90012');
    return {dead:[...CAMDEAD],ids:CAMS.map(c=>c[0])};
   }""")
   assert cid(3) in result['dead']
   o={'road':'M23','roads':['M23'],'direction':'northbound','lat':51.20+0.004,'lon':0.0}
   if pagepath in ('/map/','/waze/'):
    o['_anchorCam']=cid(0)
   pg.evaluate("""o=>{csOpen(o,null,'90012')}""",o)
  else:
   o={'road':'A27','roads':['A27'],'direction':'eastbound','lat':50.84,'lon':-1.0}
   if pagepath=='/waze/':o['_anchorCam']='90100'
   pg.evaluate("""o=>{csOpen(o,null,'90100')}""",o)
  pg.wait_for_selector('#camstep')
  settle()
  s=current()

  if mode=='normal':
   assert s['id']==cid(0),s
   assert not s['unavailable'],s
   expected=[cid(i) for i in range(-9,11)]
   assert s['list']==expected,(s['list'],expected)
   assert [d['id'] for d in s['dots']]==expected
   assert [d['id'] for d in s['dots'] if d['off']]==[cid(-1),cid(1),cid(3)]
   xs=[d['x'] for d in s['dots']]
   assert all(a<b for a,b in zip(xs,xs[1:])),xs
   pg.locator('#camstep .cs-next').click()
   settle()
   s=current()
   assert s['id']==cid(1) and s['unavailable'] and s['text']=='Camera unavailable',s
   layout('#camstep .cs-panel')
   if pagepath=='/':pg.screenshot(path=str(SHOTS/f'{suffix}-viewer.png'))
   pg.locator('#camstep .cs-refresh').click()
   assert current()['id']==cid(1) and current()['unavailable']
   pg.locator('#camstep .cs-next').click();settle()
   s=current()
   assert s['id']==cid(2) and not s['unavailable'],s
   pg.locator('#camstep .cs-next').click();settle()
   assert current()['id']==cid(3) and current()['unavailable']
   pg.locator('#camstep .cs-prev').click();settle()
   pg.locator('#camstep .cs-prev').click();settle()
   assert current()['id']==cid(1) and current()['unavailable']
   pg.locator('#camstep .cs-prev').click();settle()
   pg.locator('#camstep .cs-prev').click();settle()
   assert current()['id']==cid(-1) and current()['unavailable']

   # A failed image keeps its place and can be retried.
   failures.add(cid(4))
   pg.evaluate("""() => {CS.idx=CS.seq.list.findIndex(x=>x.id==='90016');csShow()}""")
   settle()
   s=current()
   assert s['id']==cid(4) and s['unavailable'] and s['list']==expected,s
   failures.clear()
   pg.locator('#camstep .cs-refresh').click()
   pg.wait_for_function("() => {const o=document.querySelector('#camstep .cs-unavailable');return o&&o.hidden}")
   pg.evaluate("csClose()")
  else:
   assert s['id']=='90100' and s['unavailable'],s
   pg.evaluate("csClose()")

  if pagepath=='/map/':
   def details(road,lat,lon,direction):
    return pg.evaluate("""o=>{showDetails(o,'lane');const b=[...sheet.querySelectorAll('button')].find(b=>b.textContent.startsWith('Nearest camera'));return b?{text:b.textContent,off:b.classList.contains('cam-unavailable')}:null}""",{'road':road,'lat':lat,'lon':lon,'direction':direction})
   if mode=='fallback':
    d=details('M23',51.2045,0,'northbound')
    assert d and d['off'],d
   else:
    d=details('M23',51.204,0,'northbound')
    assert d and not d['off'],d
   pg.locator('#sheet button',has_text='Nearest camera').click()
   pg.wait_for_selector('#camstep');settle()
   # The incident direction can select another working camera; verify availability of the opened camera.
   assert current()['unavailable']==(mode=='fallback'),current()
   pg.evaluate("csClose()")
   d=details('A27',50.84,-1,'eastbound')
   assert d and d['off'],d
   pg.locator('#sheet button',has_text='Nearest camera').click()
   pg.wait_for_selector('#camstep');settle()
   assert current()['id']=='90100' and current()['unavailable']
   pg.evaluate("csClose();closeSheet()")
  elif pagepath!='/waze/':
   # Use an incident closer to the unavailable camera than to the working one.
   card=pg.evaluate("""mode=>{
    const o=mode==='fallback'?{road:'M23',direction:'northbound',lat:CAMS.find(c=>c[0]==='90013')[4],lon:0}
      :{road:'M23',direction:'northbound',lat:51.204,lon:0};
    const ul=document.createElement('ul');ul.id='test-cards';
    ul.style.cssText='position:fixed;z-index:5000;left:8px;top:70px;right:8px;background:#0f1822;padding:8px;list-style:none;overflow:auto';
    document.body.appendChild(ul);
    function add(o){const li=document.createElement('li');const a=document.createElement('a');a.className='tt';a.textContent='Test incident';li.appendChild(a);ul.appendChild(li);camLink(li,o);if(typeof addCamThumb==='function')addCamThumb(li,o);return li}
    const li=add(o);
    const off=add({road:'A27',direction:'eastbound',lat:50.84,lon:-1});
    const none=add({road:'A1',direction:'northbound',lat:55,lon:-3});
    const id=e=>e?(e.getAttribute('href')||'').split('/').pop().replace('.html',''):null;
    return {near:id(li.querySelector('a.cambtn.near')),nearOff:!!li.querySelector('a.cambtn.near.cam-unavailable'),
      thumb:id(li.querySelector('a.camthumb-btn')),thumbOff:!!li.querySelector('a.camthumb-btn.cam-unavailable'),
      only:id(off.querySelector('a.cambtn.near')),onlyOff:!!off.querySelector('a.cambtn.near.cam-unavailable'),
      onlyThumb:!!off.querySelector('a.camthumb-btn.cam-unavailable'),onlyText:off.innerText,
      none:none.querySelectorAll('a.cambtn,a.camthumb-btn').length,anchor:csAnchor(o)&&csAnchor(o)[0]};
   }""",mode)
   if mode=='normal':
    assert card['near']==cid(0) and not card['nearOff'] and card['anchor']==cid(0),card
   else:
    assert card['near']==cid(1) and card['nearOff'] and card['anchor']==cid(1),card
   assert card['only']=='90100' and card['onlyOff'],card
   assert card['none']==0,card
   if pagepath!='/map/':
    assert card['thumb']==card['near'] and card['onlyThumb'],card
    assert 'Camera unavailable' in card['onlyText'],card
    if mode=='normal' and pagepath=='/':
     pg.screenshot(path=str(SHOTS/f'{suffix}-cards.png'))
    failures.add('90100')
    pg.evaluate("""() => {const im=document.querySelector('#test-cards .camthumb-btn.cam-unavailable img');im.src=im.dataset.baseSrc+'?t=fail'}""")
    pg.wait_for_timeout(200)
    assert pg.locator('#test-cards .camthumb-btn.cam-unavailable').count()>0
   pg.locator('#test-cards > li').nth(1).locator('a.cambtn.near').click()
   pg.wait_for_selector('#camstep');settle()
   assert current()['id']=='90100' and current()['unavailable'],current()
   pg.evaluate("csClose();document.getElementById('test-cards').remove()")
  else:
   w=pg.evaluate("""mode=>{
    const near=nearestCams(51.204,0,'M23');
    const isolated=nearestCams(50.84,-1,'A27');
    return {near:near.map(t=>t[1][0]),isolated:isolated.map(t=>t[1][0]),
      markers:camLayer.getLayers().length,grey:document.querySelectorAll('#semap .cam-ico.cam-unavailable').length};
   }""",mode)
   if mode=='normal':
    assert w['near'][0]==cid(0),w
   else:
    assert w['near']==[cid(1)],w
   assert w['isolated']==['90100'],w
   assert w['markers']==len(cams),w
   pg.evaluate("semap.fire('click',{latlng:L.latLng(50.84,-1)})")
   pg.wait_for_selector('#result .camb.cam-unavailable')
   pg.locator('#result .camb.cam-unavailable').click()
   pg.wait_for_selector('#camstep');settle()
   assert current()['id']=='90100' and current()['unavailable']
   pg.evaluate("csClose()")

 if pagepath=='/map/' and mode=='normal':
  total=pg.evaluate("counts.cam")
  assert total==len(ncams),(total,len(ncams))
  assert pg.evaluate("counts.camUnavailable")==len(set(dead+blank+ndead))
  pg.locator('#layersBtn').click()
  panel=pg.locator('#layers').inner_text()
  assert 'unavailable' in panel,panel
  layout('#layers')
  pg.locator('#layersBtn').click()

  def tap_camera(camera):
   pg.evaluate("""id=>{csClose();closeSheet();map.setView(NATCAMS.concat(CAMS).find(c=>c[0]===id).slice(4,6),18,{animate:false})}""",camera)
   pg.wait_for_timeout(250)
   pg.evaluate("""id=>{document.querySelectorAll('[data-test-cam]').forEach(e=>e.removeAttribute('data-test-cam'));
     groups.cam.eachLayer(m=>{if(m._camId===id&&m._icon)m._icon.setAttribute('data-test-cam',id)})}""",camera)
   loc=pg.locator(f'[data-test-cam="{camera}"]')
   assert loc.count()==1,camera
   loc.evaluate("e=>e.dispatchEvent(new MouseEvent('click',{bubbles:true}))")

  tap_camera('90100')
  assert pg.locator('#camstep').count()==0
  assert 'Unavailable' in pg.locator('#sheet').inner_text()
  assert pg.locator('[data-test-cam="90100"] .cam-unavailable').count()==1
  layout('#sheet')
  pg.screenshot(path=str(SHOTS/f'{suffix}-map-popup.png'))
  pg.get_by_role('button',name='Open camera view',exact=True).click()
  pg.wait_for_selector('#camstep');settle()
  assert current()['id']=='90100' and current()['unavailable']

  tap_camera('91004')
  assert 'Unavailable' in pg.locator('#sheet').inner_text()
  pg.get_by_role('button',name='Open camera view',exact=True).click()
  pg.wait_for_selector('#camstep');settle()
  assert current()['id']=='91004' and current()['unavailable']
  pg.locator('#camstep .cs-prev').click();settle()
  assert current()['id']=='91003' and not current()['unavailable']

  tap_camera(cid(0))
  pg.wait_for_selector('#camstep');settle()
  assert current()['id']==cid(0) and not current()['unavailable']
  pg.evaluate("csClose()")

 assert not errs,(pagepath,width,errs)
 print('PASS',pagepath,width,mode,flush=True)
 ctx.close()

with sync_playwright() as p:
 browser=p.chromium.launch()
 for width,height in ([(390,844)] if __import__('os').environ.get('QUICK') else [(390,844),(320,568),(820,1180)]):
  for pagepath in ['/','/national/','/planned/','/waze/','/map/','/markerposts/']:
   run(p,browser,pagepath,width,height)
  for pagepath in ['/','/national/','/planned/','/waze/','/map/','/markerposts/']:
   run(p,browser,pagepath,width,height,'fallback')
 browser.close()
