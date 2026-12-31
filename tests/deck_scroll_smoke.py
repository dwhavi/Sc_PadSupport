"""Deck panel scroll regression: drag on buttons scrolls, tap still inputs.

태블릿 터치 기준. 버튼 위 드래그는 스크롤만 되고 입력이 나가면 안 되며,
짧은 탭은 기존대로 입력이 나가야 한다. 우측 커스텀 핸들도 끌 수 있어야 한다.
"""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc_pad_control as m
from playwright.sync_api import sync_playwright
D = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
    xml = Path(tmp) / 'test.xml'
    xml.write_text(
        '<ActionMaps>'
        '<actionmap name="spaceship_movement">'
        '<action name="v_atc_request"><rebind input="kb1_lalt+n"/></action>'
        '<action name="v_toggle_landing_system"><rebind input="kb1_n"/></action>'
        '<action name="v_vtol_toggle"><rebind input="kb1_k"/></action>'
        '</actionmap>'
        '<actionmap name="spaceship_radar">'
        '<action name="v_invoke_ping"><rebind input="kb1_tab"/></action>'
        '</actionmap></ActionMaps>')
    layout = m._resolved_deck_layout({'actionmaps_path': str(xml)})
    browser = p.chromium.launch()
    context = browser.new_context(viewport={'width': 1280, 'height': 800},
                                  has_touch=True, is_mobile=True)
    page = context.new_page()
    errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script("localStorage.setItem('sc_pair','123456')")
    requests = []
    def route(r):
        path = r.request.url.split('deck.test', 1)[-1]
        if path in ['/api/layout', '/api/key-settings']:
            data = layout
        elif path == '/api/sequence':
            data = {'running': False}
        elif path.startswith('/api/telemetry'):
            data = {'ok': True, 'connected': False, 'state': {}}
        elif path.startswith('/api/'):
            requests.append((path, json.loads(r.request.post_data or '{}')))
            data = {'ok': True}
        else:
            return r.fulfill(content_type='text/html',
                             body=(D / 'control_deck.html').read_text())
        r.fulfill(content_type='application/json', body=json.dumps(data))
    page.route('http://deck.test/**', route)
    page.goto('http://deck.test/')
    page.wait_for_selector('#flightPanel button')
    page.wait_for_timeout(300)
    session = context.new_cdp_session(page)

    def touch(kind, x, y):
        pts = [] if kind == 'touchEnd' else [{'x': x, 'y': y}]
        session.send('Input.dispatchTouchEvent',
                     {'type': kind, 'touchPoints': pts})

    def swipe(x, y, dy):
        touch('touchStart', x, y)
        for i in range(1, 13):
            touch('touchMove', x, y + dy * i / 12)
            page.wait_for_timeout(25)
        touch('touchEnd', x, y + dy)
        page.wait_for_timeout(500)

    def tap(x, y, hold_ms=60):
        touch('touchStart', x, y)
        page.wait_for_timeout(hold_ms)
        touch('touchEnd', x, y)
        page.wait_for_timeout(300)

    def inputs():
        return [b for path, b in requests if path == '/api/input']

    # 스크롤바 핸들이 보이고 잡을 수 있는 너비인지
    bar = page.locator('#deckScrollbar')
    assert bar.is_visible(), 'custom scrollbar must be visible'
    assert bar.bounding_box()['width'] >= 26, bar.bounding_box()
    assert page.locator('#deckScrollThumb').bounding_box()['height'] >= 56
    btn_touch = page.locator('#flightPanel .btn').first.evaluate(
        "e=>getComputedStyle(e).touchAction")
    assert btn_touch == 'pan-y', btn_touch

    # 일반 비행: 활성 버튼 위에서 드래그하면 스크롤만 되고 입력 없음
    panel = page.locator('#flightPanel')
    assert panel.evaluate('e=>e.scrollHeight>e.clientHeight+100')
    atc = page.locator('#flightPanel [data-id="atc"]')
    box = atc.bounding_box()
    assert box and not atc.is_disabled()
    swipe(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2, -260)
    assert panel.evaluate('e=>e.scrollTop') > 60, 'drag on button must scroll'
    assert inputs() == [], f'scroll drag must not send input: {inputs()}'

    # 짧은 탭은 기존대로 입력 전송
    gear = page.locator('#flightPanel [data-id="gear"]')
    gear.scroll_into_view_if_needed(); page.wait_for_timeout(200)
    box = gear.bounding_box()
    tap(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    assert [b['type'] for b in inputs()] == ['press'], inputs()
    requests.clear()

    # 핸들을 끌면 스크롤 위치가 따라간다
    panel.evaluate('e=>{e.scrollTop=0}')
    page.wait_for_timeout(200)
    thumb = page.locator('#deckScrollThumb').bounding_box()
    swipe(thumb['x'] + thumb['width'] / 2,
          thumb['y'] + thumb['height'] / 2, 140)
    assert panel.evaluate('e=>e.scrollTop') > 100, 'thumb drag must scroll'
    assert inputs() == [], inputs()

    # 작업 탭: 버튼 드래그 스크롤 + 홀드 버튼 탭/길게 누르기
    page.locator('#tabWork').click(); page.wait_for_timeout(300)
    work = page.locator('#workPanel')
    assert work.is_visible() and bar.is_visible()
    vtol = page.locator('#workPanel [data-id="vtol"]')
    vtol.scroll_into_view_if_needed(); page.wait_for_timeout(200)
    box = vtol.bounding_box()
    before = work.evaluate('e=>e.scrollTop')
    swipe(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2, -240)
    assert work.evaluate('e=>e.scrollTop') > before + 40, 'work drag must scroll'
    assert inputs() == [], f'work scroll drag must not send input: {inputs()}'

    ping = page.locator('#workPanel [data-id="ping"]')
    ping.scroll_into_view_if_needed(); page.wait_for_timeout(200)
    box = ping.bounding_box()
    cx, cy = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    tap(cx, cy)  # 짧은 탭: down/up 쌍
    assert [b['type'] for b in inputs()] == ['down', 'up'], inputs()
    requests.clear()
    touch('touchStart', cx, cy)  # 길게: 지연 뒤 down, 떼면 up
    page.wait_for_timeout(450)
    assert [b['type'] for b in inputs()] == ['down'], inputs()
    touch('touchEnd', cx, cy); page.wait_for_timeout(300)
    assert [b['type'] for b in inputs()] == ['down', 'up'], inputs()

    assert not errors, errors
    browser.close()
print('deck scroll: drag-on-button scrolls without input (flight/work), '
      'tap still presses, hold down/up, scrollbar thumb drag passed')
