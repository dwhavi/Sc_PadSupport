"""v5 고정 그리드 + LAUNCH 시퀀스 브라우저 검사 (구 휠 테스트 대체)."""
import sys,json,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sc_pad_control as m
from playwright.sync_api import sync_playwright
D=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
 raw=json.loads((D/'deck_layout.json').read_text())
 actions={b.get('action') for b in m._deck_buttons(raw) if b.get('action') and not b.get('blocked_reason')}
 for b in m._deck_buttons(raw):
  actions.update(st['action'] for st in b.get('sequence',[]))
 maps={}
 for i,a in enumerate(sorted(actions)):
  am,ac=a.split('.',1);key='space' if a.endswith('.v_strafe_up') else ['rctrl','ralt','lctrl+lshift','rctrl+rshift','lalt+lshift'][i//12]+'+f'+str(i%12+1)
  if a=='spaceship_power.v_power_toggle':key='u'
  if a=='spaceship_power.v_power_toggle_thrusters':key='i'
  maps.setdefault(am,[]).append(f'<action name="{ac}"><rebind input="kb1_{key}"/></action>')
 xml=Path(tmp)/'synthetic.xml';xml.write_text('<ActionMaps>'+''.join(f'<actionmap name="{am}">'+''.join(v)+'</actionmap>' for am,v in maps.items())+'</ActionMaps>')
 layout=m._resolved_deck_layout({'actionmaps_path':str(xml)},overrides={})
 state={'running':False,'step':0,'total':3,'label':'LAUNCH','button_id':'launch-seq'};req=[];input_calls=[];errors=[]
 browser=p.chromium.launch();page=browser.new_page(viewport={'width':1280,'height':800})
 page.add_init_script("localStorage.setItem('sc_pair','123456')")
 page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  path=r.request.url.split('deck.test',1)[-1]
  if path=='/api/layout':data=layout
  elif path=='/api/key-settings':data=layout
  elif path=='/api/sequence' and r.request.method=='GET':data=state
  elif path=='/api/sequence':
   req.append(json.loads(r.request.post_data));state.update(running=True,step=1);data={'ok':True}
  elif path=='/api/sequence-cancel':state.update(running=False,msg='취소했습니다');data={'ok':True}
  elif path=='/api/input':input_calls.append(json.loads(r.request.post_data));data={'ok':True}
  elif path.startswith('/api/'):data={'ok':True}
  else:return r.fulfill(content_type='text/html',body=(D/'control_deck.html').read_text())
  r.fulfill(content_type='application/json',body=json.dumps(data))
 page.route('http://deck.test/**',route);page.goto('http://deck.test/')
 page.wait_for_selector('#flightPanel button')
 assert page.locator('.wheel').count()==0
 # 전원 버튼은 일반 비행 탭 그리드에 있다 (구 휠 양쪽 아크 대체)
 page.locator('#flightPanel [data-id="power-all"]').click();page.wait_for_timeout(300)
 page.locator('#flightPanel [data-id="power-engine"]').click();page.wait_for_timeout(400)
 assert [x['key'] for x in input_calls]==['u','i'],input_calls
 seq=page.locator('[data-id="launch-seq"]');seq.scroll_into_view_if_needed()
 seq.click();page.wait_for_timeout(500)
 assert page.locator('#seqBar').is_visible();assert len(req)==1
 page.locator('#seqCancel').click();page.wait_for_timeout(500)
 assert not page.locator('#seqBar').is_visible()
 page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(100)
 assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
 page.locator('#settingsOpen').click();page.locator('#keySection').select_option('1')
 page.locator('[data-setting-id="launch-seq"]').click()
 assert page.locator('#seqSteps input[data-step]').count()==3
 assert not page.locator('#keyMain').is_visible()
 assert not errors,errors
 browser.close()
print('v5 grid browser checks: no wheel, power buttons in grid, single sequence, fixed cancel, phone width, delay editor, 0 JS errors')
