"""실드 방향 집중 테스트 (게임/실제 키 입력 없이 실행 가능).

실행: python tests/shield_focus_tests.py

- 레이아웃 shield_buttons 액션/서버 키 확정(XML 넘패드)·입력 허용
- 기존 사용자 v4 레이아웃(shield_buttons 없음)에 번들 정의 주입
- 덱 JS 집중 로직(탭 양보/축 강화/최대 단계/버블 비활성)을 node로 실행
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
os.chdir(REPO)
import sc_pad_control as m
from fastapi.testclient import TestClient

HTML = (REPO / "control_deck.html").read_text(encoding="utf-8")
LAYOUT = json.loads((REPO / "deck_layout.json").read_text(encoding="utf-8"))

SHIELD_XML = (
    '<ActionMaps><actionmap name="spaceship_defensive">'
    '<action name="v_shield_raise_level_forward"><rebind input="kb1_np_8"/></action>'
    '<action name="v_shield_raise_level_back"><rebind input="kb1_np_2"/></action>'
    '<action name="v_shield_raise_level_left"><rebind input="kb1_np_4"/></action>'
    '<action name="v_shield_raise_level_right"><rebind input="kb1_np_6"/></action>'
    '<action name="v_shield_reset_level"><rebind input="kb1_np_5"/></action>'
    '</actionmap></ActionMaps>')


def test_layout_actions():
    btns = {b["id"]: b for b in LAYOUT["shield_buttons"]}
    assert list(btns) == ["shield-front", "shield-back", "shield-left",
                          "shield-right", "shield-reset"], list(btns)
    assert btns["shield-front"]["action"] == \
        "spaceship_defensive.v_shield_raise_level_forward"
    assert btns["shield-reset"]["action"] == \
        "spaceship_defensive.v_shield_reset_level"
    assert all(b["mode"] == "tap" and b["keys"] == "" for b in btns.values())
    print("layout actions OK")


def make_client(tmp):
    cfg = dict(m.DEFAULTS, pairing_code="123456")
    state = m.ScanState({}, {}, {}, {})
    return cfg, TestClient(m.create_app(state, cfg))


def test_server_resolution_and_input():
    with tempfile.TemporaryDirectory() as tmp:
        cfg, client = make_client(tmp)
        headers = {"X-Pairing-Code": "123456"}
        with patch.object(m, "_override_path",
                          return_value=str(Path(tmp) / "ov.json")):
            # XML 없으면 잠금 (추측 키 없음)
            d = client.get("/api/layout").json()
            assert all(b["unbound"] for b in d["shield_buttons"])
            # 게임에서 넘패드 지정 후 XML 반영 시 확정
            xml = Path(tmp) / "actionmaps.xml"
            xml.write_text(SHIELD_XML)
            cfg["actionmaps_path"] = str(xml)
            m._AM_CACHE["path"] = None
            d = client.get("/api/layout").json()
            keys = {b["id"]: b["keys"] for b in d["shield_buttons"]}
            assert keys == {"shield-front": "np_8", "shield-back": "np_2",
                            "shield-left": "np_4", "shield-right": "np_6",
                            "shield-reset": "np_5"}, keys
            assert all(not b["unbound"] for b in d["shield_buttons"])
            with patch.object(m, "_game_focused", return_value=True), \
                    patch.object(m, "_send_input",
                                 return_value=(True, "ok")) as send:
                r = client.post("/api/input", headers=headers,
                                json={"type": "press", "key": "np_8"})
                assert r.status_code == 200, r.text
                r = client.post("/api/input", headers=headers,
                                json={"type": "press", "key": "np_9"})
                assert r.status_code == 400, r.text
                assert send.call_count == 1
    print("server resolution/input OK")


def test_old_layout_injection():
    with tempfile.TemporaryDirectory() as tmp:
        cfg, client = make_client(tmp)
        old = json.loads(json.dumps(LAYOUT))
        del old["shield_buttons"]
        path = Path(tmp) / "deck_layout.json"
        text = json.dumps(old)
        path.write_text(text)
        with patch.object(m, "EXE_DIR", tmp), \
                patch.object(m, "_override_path",
                             return_value=str(Path(tmp) / "ov.json")):
            d = client.get("/api/layout").json()
        assert [b["id"] for b in d["shield_buttons"]] == \
            [b["id"] for b in LAYOUT["shield_buttons"]]
        assert path.read_text() == text  # 사용자 파일은 건드리지 않음
    print("old layout injection OK")


def test_html_structure():
    for marker in ['id="zone-front"', 'id="zone-back"', 'id="zone-left"',
                   'id="zone-right"', 'id="zone-reset"',
                   'id="shieldFocusStatus"', "sfTap", "sfAxis", "sfReset",
                   "sfBlocked", "bubble_shield", "key_unbound",
                   "버블 실드 — 방향 집중 없음", "최대 2단계는 가정",
                   "450", "400"]:
        assert marker in HTML, marker
    print("html structure OK")


def test_js_logic():
    node = shutil.which("node")
    if not node:
        print("node 없음 — JS 로직 테스트 건너뜀")
        return
    start = HTML.index("const SF_DIRS")
    end = HTML.index("document.querySelectorAll('.shield-zone')")
    logic = HTML[start:end]
    harness = """
const S = {shieldFocus:{front:0,right:0,back:0,left:0},
           shieldFaceCount:4, shieldMsg:'', tlm:null};
const sent = [];
const blocked = [];
let UNBOUND = false;
const KEYS = {'shield-front':'np_8','shield-back':'np_2',
  'shield-left':'np_4','shield-right':'np_6','shield-reset':'np_5'};
function layoutButton(id){
  return UNBOUND ? {id, keys:null, unbound:true}
                 : {id, keys:KEYS[id], unbound:false}; }
function sendInput(type,key){ sent.push(key); }
function post(path, body){ blocked.push(body.log); }
const zoneStub = () => ({classList:{toggle(){}}, querySelector:()=>null});
global.document = {getElementById:(id)=> id==='shieldFocusStatus'
  ? {textContent:'', innerHTML:''} : zoneStub()};
function renderShield(){}
""" + logic + """
const assert = require('assert');
// 탭: 우현 +1, 반대(좌현) 양보
assert.strictEqual(sfTap('right'), true);
assert.deepStrictEqual(S.shieldFocus, {front:0,right:1,back:0,left:-1});
assert.deepStrictEqual(sent, ['np_6']);
// 우현 또 탭: 최대 2단계
assert.strictEqual(sfTap('right'), true);
assert.strictEqual(S.shieldFocus.right, 2);
assert.strictEqual(sfTap('right'), false); // 최대라 키 안 나감
assert.strictEqual(sent.length, 2);
// 축 강화: 전후 동시 +1, 좌우 양보 (우현 2->1, 좌현 -2는 바닥이라 실패)
assert.strictEqual(sfAxis('front'), false);
// 리셋 후 축 강화 두 번 = 전후 최대, 좌우 최소
sfReset();
assert.deepStrictEqual(S.shieldFocus, {front:0,right:0,back:0,left:0});
assert.strictEqual(sent[sent.length-1], 'np_5');
assert.strictEqual(sfAxis('front'), true);
assert.deepStrictEqual(S.shieldFocus, {front:1,right:-1,back:1,left:-1});
assert.strictEqual(sfAxis('back'), true);
assert.deepStrictEqual(S.shieldFocus, {front:2,right:-2,back:2,left:-2});
assert.strictEqual(sfAxis('front'), false);
// 버블 실드: 탭/리셋 비활성, 키 안 나감. 대신 막힌 사유가 로그로 나감
sfReset(); const n = sent.length;
S.shieldFaceCount = 1;
assert.strictEqual(sfTap('front'), false);
sfReset();
assert.strictEqual(sent.length, n);
assert.deepStrictEqual(blocked.slice(-2).map(b => b.reason),
  ['bubble_shield', 'bubble_shield']);
assert.strictEqual(blocked[blocked.length-1].face_count, 1);
// 2면 실드: 전/후만, 좌현 탭은 막힌 사유 기록
S.shieldFaceCount = 2;
assert.strictEqual(sfTap('left'), false);
assert.strictEqual(blocked[blocked.length-1].reason, 'inactive_dir_2face');
assert.strictEqual(sfTap('front'), true);
assert.deepStrictEqual(S.shieldFocus, {front:1,right:0,back:-1,left:0});
// 키 미지정: 탭/축/리셋 모두 key_unbound 기록, 키 안 나감
S.shieldFaceCount = 4; UNBOUND = true;
const n2 = sent.length;
assert.strictEqual(sfTap('front'), false);
assert.strictEqual(sfAxis('front'), false);
sfReset();
assert.strictEqual(sent.length, n2);
assert.deepStrictEqual(blocked.slice(-3).map(b => b.reason),
  ['key_unbound', 'key_unbound', 'key_unbound']);
UNBOUND = false;
console.log('js logic OK');
"""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "harness.js"
        f.write_text(harness, encoding="utf-8")
        r = subprocess.run([node, str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        print(r.stdout.strip())


if __name__ == "__main__":
    test_layout_actions()
    test_server_resolution_and_input()
    test_old_layout_injection()
    test_html_structure()
    test_js_logic()
    print("ALL SHIELD FOCUS TESTS PASS")
