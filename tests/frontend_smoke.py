"""v5 덱 브라우저 회귀 검사. 입력 호출은 가로채며 게임으로 보내지 않는다."""
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc_pad_control as m
from playwright.sync_api import sync_playwright
D=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
 xml=Path(tmp)/'test.xml'
 xml.write_text('<ActionMaps><actionmap name="seat_general"><action name="v_set_mining_mode"><rebind input="kb1_lalt+m"/></action></actionmap><actionmap name="spaceship_radar"><action name="v_invoke_ping"><rebind input="kb1_tab"/></action></actionmap><actionmap name="spaceship_power"><action name="v_engineering_assignment_weapons_increase"><rebind input="kb1_f5"/></action></actionmap></ActionMaps>')
 layout=[m._resolved_deck_layout({'actionmaps_path':str(xml)})]
 b=p.chromium.launch(headless=True)
 page=b.new_page(viewport={'width':1280,'height':800})
 page.add_init_script("localStorage.setItem('sc_pair','123456')")
 requests=[]; errors=[]; auth=[200]
 page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  url=r.request.url
  if '/api/layout' in url:return r.fulfill(status=200,content_type='application/json',body=json.dumps(layout[0]))
  if '/api/auth' in url:return r.fulfill(status=auth[0],content_type='application/json',body='{"ok":true}')
  if '/api/telemetry' in url:return r.fulfill(status=200,content_type='application/json',body=json.dumps({'ok':True,'connected':True,'version':1,'state':{'vehicle_name':'MISC 프로스펙터','vehicle_class_name':'MISC_Prospector','ship_slug':'prospector','mode':'COMBAT','suggested_page':'ship','shield_level':0.9,'shield_faces':[0.9],'gear':'VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED','lights':True,'power':{'powerplants':True,'engines':True,'weapons':True,'shield_generators':True},'annunciators':{'pwr':'ANNUNCIATOR_STATE_NOMINAL'},'weapons':[],'countermeasures':[]}}))
  if '/api/ship-image/' in url:return r.fulfill(status=200,content_type='image/webp',body=(D/'ships/prospector-top.webp').read_bytes())
  if '/api/' in url:
   requests.append((url,json.loads(r.request.post_data or '{}')))
   return r.fulfill(status=200,content_type='application/json',body='{"ok":true}')
  return r.fulfill(status=200,content_type='text/html',body=(D/'control_deck.html').read_text())
 page.route('http://deck.test/**',route)
 page.goto('http://deck.test/');page.wait_for_selector('#flightPanel button')
 # v5 구성: 스트립 + 상시 뷰어 + 2탭, 휠 없음
 assert page.locator('#tabs button').count()==2
 assert page.locator('#tabFlight').text_content()=='일반 비행'
 assert page.locator('#shipViewer').is_visible()
 assert page.locator('#tlmStrip').is_visible()
 assert page.locator('.wheel').count()==0
 page.wait_for_function("document.getElementById('tlmShip').textContent.includes('프로스펙터')")
 assert page.locator('#flightPanel [data-id="gear"]').evaluate("e=>e.classList.contains('on')")
 # 일반 비행 첫 버튼은 랜딩 요청, v5 placeholder는 잠금
 first=page.locator('#flightPanel .grid button').first
 assert first.get_attribute('data-id')=='atc'
 assert page.locator('[data-id="v5-coupled"]').is_disabled()
 # 작업 탭: 전력 배분 −/+와 채굴 버튼
 page.locator('#tabWork').click();page.wait_for_timeout(50)
 assert page.locator('#workPanel').is_visible()
 assert not page.locator('#flightPanel').is_visible()
 assert page.locator('#tlmAuto').text_content()=='수동'
 page.locator('[data-id="weapons-increase"]').click();page.wait_for_timeout(50)
 assert [x[1] for x in requests if '/api/input' in x[0]]==[{'type':'press','key':'f5','ms':0}],requests
 requests.clear()
 page.locator('[data-id="mining-mode"]').dispatch_event('pointerdown');page.wait_for_timeout(80)
 assert [x[1]['type'] for x in requests if '/api/input' in x[0]]==['press'],requests
 requests.clear()
 h=page.locator('[data-id="ping"]');h.scroll_into_view_if_needed();box=h.bounding_box()
 page.mouse.move(box['x']+10,box['y']+10);page.mouse.down();page.wait_for_timeout(50)
 page.evaluate('releaseAll()');page.mouse.up();page.wait_for_timeout(80)
 assert [x[1]['type'] for x in requests if '/api/input' in x[0]]==['down','up'],requests
 # 탭 왕복해도 리스너가 쌓이지 않는다 (렌더 1회)
 for i in range(10):
  page.locator('#tabFlight').click();page.locator('#tabWork').click()
 assert page.evaluate('S.releases.length')<=30
 # XML 없으면 ESC만 활성
 layout[0]=m._resolved_deck_layout({})
 page.reload();page.wait_for_selector('#flightPanel button')
 enabled=page.evaluate("[...document.querySelectorAll('.btn:not(:disabled)')].map(e=>e.dataset.id)")
 assert set(x for x in enabled if x)<={'escape','mining-auto'},enabled  # None=오버레이 도구
 auth[0]=401;page.reload();page.wait_for_selector('#pairOverlay.show')
 page.locator('#pairCode').fill('123456')
 auth[0]=500;page.locator('#pairGo').click();page.wait_for_timeout(80)
 assert page.locator('#pairOverlay').evaluate("e=>e.classList.contains('show')")
 auth[0]=200;page.locator('#pairGo').click();page.wait_for_timeout(80)
 assert not page.locator('#pairOverlay').evaluate("e=>e.classList.contains('show')")
 assert not errors,errors
 print('frontend v5 checks: strip/viewer/2 tabs, no wheel, telemetry ON state, power -/+ tap, mining tap/hold, bounded listeners, no-XML fail closed, pairing; JS errors: 0')
 b.close()
