"""실드 방향 집중 브라우저 스모크. 입력 호출은 가로채며 게임으로 보내지 않는다.

실행: python tests/shield_focus_smoke.py
"""
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc_pad_control as m
from playwright.sync_api import sync_playwright
D = Path(__file__).resolve().parents[1]

XML = ('<ActionMaps><actionmap name="spaceship_defensive">'
       '<action name="v_shield_raise_level_forward"><rebind input="kb1_np_8"/></action>'
       '<action name="v_shield_raise_level_back"><rebind input="kb1_np_2"/></action>'
       '<action name="v_shield_raise_level_left"><rebind input="kb1_np_4"/></action>'
       '<action name="v_shield_raise_level_right"><rebind input="kb1_np_6"/></action>'
       '<action name="v_shield_reset_level"><rebind input="kb1_np_5"/></action>'
       '</actionmap></ActionMaps>')


def state(faces):
    return {'vehicle_name': '테스트함', 'vehicle_class_name': 'TEST',
            'ship_slug': 'prospector', 'mode': 'COMBAT',
            'suggested_page': 'ship', 'shield_level': 0.8,
            'shield_faces': faces, 'weapons': [], 'countermeasures': [],
            'power': {}, 'annunciators': {}}


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
    xml = Path(tmp) / 'test.xml'
    xml.write_text(XML)
    layout = m._resolved_deck_layout({'actionmaps_path': str(xml)})
    assert all(not b['unbound'] for b in layout['shield_buttons'])
    snap = [{'ok': True, 'connected': True, 'version': 1,
             'state': state([0.9, 0.8, 0.7, 0.6])}]
    b = p.chromium.launch(headless=True)
    page = b.new_page(viewport={'width': 1280, 'height': 800})
    page.add_init_script("localStorage.setItem('sc_pair','123456')")
    requests, errors = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))

    def route(r):
        url = r.request.url
        if '/api/layout' in url:
            return r.fulfill(status=200, content_type='application/json',
                             body=json.dumps(layout))
        if '/api/auth' in url:
            return r.fulfill(status=200, content_type='application/json',
                             body='{"ok":true}')
        if '/api/telemetry' in url:
            return r.fulfill(status=200, content_type='application/json',
                             body=json.dumps(snap[0]))
        if '/api/ship-image/' in url:
            return r.fulfill(status=200, content_type='image/webp',
                             body=(D / 'ships/prospector-top.webp').read_bytes())
        if '/api/' in url:
            requests.append((url, json.loads(r.request.post_data or '{}')))
            return r.fulfill(status=200, content_type='application/json',
                             body='{"ok":true}')
        return r.fulfill(status=200, content_type='text/html',
                         body=(D / 'control_deck.html').read_text())

    page.route('http://deck.test/**', route)
    page.goto('http://deck.test/')
    page.wait_for_selector('#flightPanel button')
    page.wait_for_function(
        "document.getElementById('shieldFocusStatus').textContent.includes('균등')")

    def sent_keys():
        return [x[1]['key'] for x in requests
                if '/api/input' in x[0] and x[1].get('type') != 'log']

    def blocked_logs():
        return [x[1]['log'] for x in requests
                if '/api/input' in x[0] and x[1].get('type') == 'log']

    def tap_zone(zone):
        box = page.locator(zone).bounding_box()
        page.mouse.move(box['x'] + box['width'] / 2,
                        box['y'] + box['height'] / 2)
        page.mouse.down(); page.wait_for_timeout(60); page.mouse.up()
        page.wait_for_timeout(80)

    # 우현 링 탭 → np_6, 상태에 우현 1단계
    tap_zone('#zone-right')
    assert sent_keys() == ['np_6'], sent_keys()
    assert '우현 1단계' in page.locator('#shieldFocusStatus').text_content()
    assert page.locator('#zone-right .focus-mark').text_content() == '▲'

    # 전방 길게 누르기 → 전후 축 (np_8 + np_2)
    box = page.locator('#zone-front').bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.down(); page.wait_for_timeout(600); page.mouse.up()
    page.wait_for_timeout(80)
    assert sent_keys() == ['np_6', 'np_8', 'np_2'], sent_keys()
    status = page.locator('#shieldFocusStatus').text_content()
    assert '전방 1단계' in status and '후방 1단계' in status, status

    # 가운데 탭 → 균등 리셋 np_5
    tap_zone('#zone-reset')
    assert sent_keys()[-1] == 'np_5', sent_keys()
    assert '균등' in page.locator('#shieldFocusStatus').text_content()

    # 버블 실드: 탭 영역 비활성 + 안내, 키 안 나감
    snap[0] = {'ok': True, 'connected': True, 'version': 2,
               'state': state([0.8])}
    page.wait_for_function(
        "document.getElementById('shieldFocusStatus').textContent.includes('버블')",
        timeout=5000)
    assert page.locator('#zone-front').evaluate(
        "e=>e.classList.contains('disabled')")
    n = len(sent_keys())
    tap_zone('#zone-front')
    assert len(sent_keys()) == n, sent_keys()
    # 키는 안 나가지만 막힌 사유가 로그 요청으로 남는다
    logs = blocked_logs()
    assert logs and logs[-1]['reason'] == 'bubble_shield', logs
    assert logs[-1]['shield_dir'] == 'front' and logs[-1]['face_count'] == 1

    assert not errors, errors
    b.close()
print("SHIELD FOCUS SMOKE PASS")
