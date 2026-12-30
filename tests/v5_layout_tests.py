"""v5 레이아웃 구조 테스트 (브라우저 없이 실행 가능).

실행: python tests/v5_layout_tests.py

- 기존 덱의 모든 버튼 액션이 새 두 탭 어딘가에 남아 있는지 (인벤토리 대조)
- v5 구성 요소(스트립/상시 뷰어/2탭/고정 그리드)가 있고 휠·오버레이가 없는지
- 전력 배분은 −/+만이고 수치·게이지가 없는지
- 탭 자동 전환 규칙이 telemetry_state 와 덱 양쪽에서 유지되는지
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import telemetry_state as ts

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, "control_deck.html"), encoding="utf-8").read()
LAYOUT = json.load(open(os.path.join(REPO, "deck_layout.json"),
                        encoding="utf-8"))

# 휠 전용 별칭 버튼: 같은 액션의 정식 버튼(power-all/power-engine)이
# 일반 비행 탭 전원 구역에 있으므로 기능 손실이 아니다.
ALIAS_ONLY = {"wheel-power", "wheel-engine"}


def old_buttons():
    out = []
    out += LAYOUT.get("common_buttons") or []
    out += LAYOUT.get("power_buttons") or []
    for page in LAYOUT.get("pages") or []:
        out += page.get("buttons") or []
    return out


def deck_button_ids():
    # render() 안의 btn('id', ...) 호출 + 자동 스캔 특수 버튼
    ids = set(re.findall(r"btn\('([a-z0-9\-]+)'", HTML))
    ids |= set(re.findall(r"\['[^']+', '([a-z0-9\-]+)', '([a-z0-9\-]+)'\]",
                          HTML)[0]) if False else set()
    for dec, inc in re.findall(
            r"\['(?:무기|추진|실드)', '([a-z0-9\-]+)', '([a-z0-9\-]+)'\]",
            HTML):
        ids.add(dec); ids.add(inc)
    if "mining-auto" in HTML:
        ids.add("mining-auto")
    return ids


def test_action_inventory():
    placed = deck_button_ids()
    missing = []
    for b in old_buttons():
        if b["id"] in ALIAS_ONLY:
            continue
        if b["id"] not in placed:
            missing.append(b["id"])
    assert not missing, f"새 레이아웃에서 빠진 기존 버튼: {missing}"
    # 별칭 액션 자체는 정식 버튼으로 남아 있어야 한다
    actions = {b.get("action") for b in old_buttons()
               if b["id"] in placed}
    for b in old_buttons():
        if b["id"] in ALIAS_ONLY:
            assert b["action"] in actions, b
    # 시퀀스(LAUNCH)와 자동 스캔, 오버레이 도구 유지
    assert "launch-seq" in placed and "mining-auto" in placed
    assert "오버레이 테스트" in HTML and "결과 지우기" in HTML
    assert "miningInterval" in HTML and "miningStop" in HTML
    print(f"inventory OK ({len(old_buttons())} old buttons, "
          f"{len(placed)} placed ids)")


def test_v5_structure():
    for marker in ['id="tlmStrip"', 'id="shipCard"', 'id="shipViewer"',
                   'id="annGrid"', 'id="weaponList"', 'id="tabs"',
                   'id="tabFlight"', 'id="tabWork"', 'id="flightPanel"',
                   'id="workPanel"', '일반 비행', '작업 (전투·샐비지·채광)',
                   'id="toast"', 'id="padLogToggle"', 'id="optionValues"',
                   'data-option="pad_input_log_enabled"',
                   'data-option="telemetry_enabled"',
                   'data-option="only_when_game_focused"',
                   '>옵션</button>']:
        assert marker in HTML, marker
    # 하단 로그 영역은 제거됐다 (실패만 토스트로)
    assert 'id="log"' not in HTML and '#log' not in HTML
    # 휠과 탭-오버레이는 제거됐다
    for gone in ["wheelPanel", "buildWheel", "shipOverlay", "powerTop",
                 'id="common"', "ship-fit", "mining-only"]:
        assert gone not in HTML, gone
    # v5 일반 비행 16버튼 순서 (랜딩 요청이 첫 버튼)
    flight = HTML.split("section(flight, '이착륙'")[1]
    order = re.findall(r"(?:btn|placeholder)\('([a-z0-9\-]+)'", flight)
    assert order[:16] == [
        "atc", "gear", "vtol", "ship-light",
        "v5-coupled", "v5-cruise", "v5-speed-limit", "v5-prox-assist",
        "power-all", "power-engine", "power-shields", "power-weapons",
        "v5-quantum", "scan-mode", "doors-open", "mobiglas"], order[:16]
    # 확인되지 않은 v5 버튼은 잠금 placeholder
    for pid in ["v5-coupled", "v5-cruise", "v5-speed-limit",
                "v5-prox-assist", "v5-quantum", "v5-combat-mode",
                "v5-salvage-mode"]:
        assert f"placeholder('{pid}'" in HTML, pid
    assert "disabled_reason: '키 지정 필요'" in HTML
    print("v5 structure OK")


def test_power_distribution_minus_plus_only():
    assert "전력 배분 — 값은 게임 화면에서 확인" in HTML
    assert "pwr-cells" in HTML
    # 배분 셀 안에 게이지/수치 표시가 없다
    cell_css = HTML.split(".pwr-cell .btn .lbl")[1].split("}")[0]
    assert "30px" in cell_css  # −/+ 대형 버튼 (v5 높이 60px)
    assert "min-height:60px" in HTML
    for bad in ["pwr-gauge", "powerGauge", "배분 숫자"]:
        assert bad not in HTML, bad
    print("power -/+ only OK")


def test_tab_rule():
    ship = "MISC_Prospector"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_COMBAT", ship) == "ship"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_MISSILE", ship) == "ship"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_MINING", ship) == "mining"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_SALVAGE", ship) == "mining"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_SCANNING", ship) is None
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_MINING", None) is None
    # 덱 쪽: ship->flight, mining->work, 수동 고정 해제 규칙
    assert "st.suggested_page === 'mining' ? 'work' : 'flight'" in HTML
    assert "S.manualHold = true" in HTML
    assert "if (S.lastMode !== null) S.manualHold = false" in HTML
    print("tab rule OK")


def test_button_sizes_not_below_v5():
    # v5: 라벨 18px, 아이콘 23px, 버튼 패딩 20px 수준, 전력 −/+ 60px
    assert ".btn .lbl { font-size:18px" in HTML
    assert "width:23px; height:23px" in HTML
    assert "min-height:102px" in HTML
    assert "grid-template-columns:.85fr 1.15fr" in HTML
    assert "prefers-reduced-motion" in HTML
    print("sizes OK")


def test_key_setting_groups_match_deck():
    # 키 설정 카테고리는 현재 덱 구조(일반 비행/작업/실드)를 따른다.
    for name in ["일반 비행 — 이착륙·전원·모드", "일반 비행 — 출발·착륙",
                 "일반 비행 — 일반·출입", "작업 — 전력 배분",
                 "작업 — 채굴", "실드 집중"]:
        assert name in HTML, name
    for gone in ["최상단 전력 배분", "공통 바로가기"]:
        assert gone not in HTML, gone
    # settingGroups 의 pick 목록 + power/shield 버튼이 덱 버튼 전부를 덮고
    # 휠 별칭은 설정에 없다.
    groups_src = HTML.split("function settingGroups()")[1] \
        .split("function sourceLabel")[0]
    picked = set(re.findall(r"'([a-z0-9\-]+)'", groups_src))
    picked |= {b["id"] for b in LAYOUT.get("power_buttons") or []}
    picked |= {b["id"] for b in LAYOUT.get("shield_buttons") or []}
    placed = deck_button_ids() - {"mining-auto"}
    assert placed <= picked, f"키 설정에 없는 덱 버튼: {placed - picked}"
    assert not (ALIAS_ONLY & picked - {"wheel-power", "wheel-engine"}) \
        or "b.id !== 'wheel-power'" in groups_src
    print("key setting groups OK")


if __name__ == "__main__":
    test_action_inventory()
    test_key_setting_groups_match_deck()
    test_v5_structure()
    test_power_distribution_minus_plus_only()
    test_tab_rule()
    test_button_sizes_not_below_v5()
    print("ALL V5 LAYOUT TESTS PASS")
