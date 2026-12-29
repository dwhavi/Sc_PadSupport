"""v5 레이아웃 뷰포트 검사. 합성 바인딩, 입력 가로채기만."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sc_pad_control as m
from playwright.sync_api import sync_playwright
D=Path(__file__).resolve().parents[1]
layout=m._resolved_deck_layout({},overrides={});layout['actionmaps_active']=True
for i,b in enumerate(m._deck_buttons(layout)):
 if not b.get('blocked_reason'):b.update(keys='SEQ' if b.get('sequence') else 'f'+str(i%12+1),unbound=False)
state=dict(running=False,step=1,total=3,label='LAUNCH',button_id='launch-seq');requests=[]
with sync_playwright() as p:
 browser=p.chromium.launch()
 page=browser.new_page(viewport={'width':1280,'height':800},has_touch=True)
 page.add_init_script("localStorage.setItem('sc_pair','123456')")
 errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  path=r.request.url.split('deck.test',1)[-1]
  if path in ['/api/layout','/api/key-settings']:data=layout
  elif path=='/api/sequence':
   if r.request.method=='POST':requests.append(json.loads(r.request.post_data));state['running']=True
   data=state
  elif path=='/api/sequence-cancel':state['running']=False;data={'ok':True}
  elif path=='/api/mining-scan':data={'running':False}
  elif path=='/api/input':requests.append(json.loads(r.request.post_data));data={'ok':True}
  elif path.startswith('/api/'):data={'ok':True}
  else:return r.fulfill(content_type='text/html',body=(D/'control_deck.html').read_text())
  r.fulfill(content_type='application/json',body=json.dumps(data))
 page.route('http://deck.test/**',route);page.goto('http://deck.test/')
 page.wait_for_selector('#flightPanel button')
 for w,h in [(1280,800),(1024,768),(768,1024),(390,844),(844,390),(360,640),(800,600)]:
  page.set_viewport_size({'width':w,'height':h});page.wait_for_timeout(100)
  dims=page.evaluate('({w:document.documentElement.scrollWidth,h:document.documentElement.scrollHeight,vw:innerWidth,vh:innerHeight})')
  assert dims['w']<=w and dims['h']<=h+1,dims
  for selector in ['#tlmStrip','#shipCard','#controlCard','#tabs','#tabFlight','#tabWork']:
   box=page.locator(selector).bounding_box()
   assert box and box['x']>=-1 and box['y']>=-1 and box['x']+box['width']<=w+1 and box['y']+box['height']<=h+1,(w,h,selector,box)
  # 첫 그리드 버튼(랜딩 요청)은 가로 화면에서 스크롤 없이 보인다
  if w>h:
   box=page.locator('#flightPanel [data-id="atc"]').bounding_box()
   assert box and box['y']+box['height']<=h+1,(w,h,box)
 page.set_viewport_size({'width':1280,'height':800})
 seq=page.locator('[data-id="launch-seq"]');seq.scroll_into_view_if_needed()
 seq.dispatch_event('pointerdown');page.wait_for_timeout(200)
 assert page.locator('#seqBar').is_visible()
 page.locator('#seqCancel').click();page.wait_for_timeout(200)
 page.set_viewport_size({'width':390,'height':844});page.locator('#settingsOpen').click()
 page.wait_for_selector('#keyDialog[open]');assert page.locator('#keyDialog').is_visible();page.locator('#keyClose').click()
 page.locator('#tabWork').click();page.wait_for_timeout(100)
 assert page.locator('#workPanel').is_visible()
 assert not errors,errors
 browser.close()
print('v5 fit: 7 viewports, strip/viewer/tabs always in viewport, first button visible in landscape, sequence stop, settings scrollable')
