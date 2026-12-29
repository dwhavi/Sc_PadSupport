"""작업 탭 자동 스캔 UI 검사. 합성 브라우저, 게임 입력 없음."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sc_pad_control as m
from playwright.sync_api import sync_playwright
D=Path(__file__).resolve().parents[1]
layout=m._resolved_deck_layout({},overrides={})
for i,b in enumerate(m._deck_buttons(layout)):
 if not b.get('sequence') and not b.get('blocked_reason'):b.update(keys='f'+str(i%12+1),unbound=False)
state=dict(running=False,pulses=0,interval_ms=5000,tracking='중앙 HUD 탐색 중');requests=[];errors=[]
with sync_playwright() as p:
 browser=p.chromium.launch();page=browser.new_page(viewport={'width':1280,'height':800})
 page.add_init_script("localStorage.setItem('sc_pair','123456')")
 page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  path=r.request.url.split('deck.test',1)[-1]
  if path=='/api/layout':data=layout
  elif path=='/api/mining-scan':
   if r.request.method=='POST':
    body=json.loads(r.request.post_data);requests.append(body);state.update(running=body['enabled'],interval_ms=body['interval_ms'],pulses=int(body['enabled']))
   data=state
  elif path.startswith('/api/'):data={'ok':True}
  else:return r.fulfill(content_type='text/html',body=(D/'control_deck.html').read_text())
  r.fulfill(content_type='application/json',body=json.dumps(data))
 page.route('http://deck.test/**',route);page.goto('http://deck.test/')
 page.wait_for_selector('#tabWork');page.locator('#tabWork').click()
 page.wait_for_selector('[data-id="mining-auto"]')
 assert page.locator('#miningLampText').text_content()=='OFF'
 assert page.locator('#miningInterval').input_value()=='5'
 assert not page.locator('#miningInterval').is_disabled()
 auto=page.locator('[data-id="mining-auto"]');auto.scroll_into_view_if_needed()
 auto.dispatch_event('pointerdown');page.wait_for_timeout(200)
 assert requests==[{'enabled':True,'interval_ms':5000}],requests
 assert page.locator('#miningInterval').is_disabled()
 assert page.locator('#miningLampText').text_content()=='ON'
 auto.dispatch_event('pointerdown');page.wait_for_timeout(200)
 assert requests[-1]['enabled']==False
 assert page.locator('#miningLampText').text_content()=='OFF'
 page.locator('#miningInterval').fill('8')
 auto.dispatch_event('pointerdown');page.wait_for_timeout(200)
 assert requests[-1]=={'enabled':True,'interval_ms':8000}
 page.reload();page.wait_for_timeout(1300)
 page.locator('#tabWork').click();page.wait_for_timeout(100)
 assert page.locator('#miningInterval').input_value()=='8'
 assert page.locator('.mining-on .scan-lamp').count()==1
 # 일반 비행 탭으로 가도 실행 중 중단 바는 고정 표시
 page.locator('#tabFlight').click();page.wait_for_timeout(100)
 assert page.locator('#miningStop').bounding_box()['y']<800
 page.locator('#miningStop').click();page.wait_for_timeout(200)
 assert not page.locator('#miningBar').is_visible()
 page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(100)
 assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
 assert not errors,errors
 browser.close()
print('mining UI v5: work-tab auto scan toggle, editable interval, reload restore, lamp, fixed stop across tabs, phone width, zero JS errors')
