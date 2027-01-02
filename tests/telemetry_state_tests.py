"""telemetry_state + /api/telemetry 테스트 (게임 없이 실행 가능).

실행: python tests/telemetry_state_tests.py
fastapi 필요 (엔드포인트 테스트). grpc 은 필요 없다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import telemetry_state as ts

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_resolver():
    r = ts.load_resolver(REPO)
    assert len(r.slugs) == 124, len(r.slugs)
    cases = {
        # 실게임 로그로 확인된 class_name
        "RSI_Meteor_Collector_Military": "meteor",
        "MISC_Prospector": "prospector",
        # 변형 매핑표 경유 (Taurus 실제 표기는 미확인, 후보 형식 검증)
        "RSI_Constellation_Taurus": "constellation-andromeda",
        "RSI_Constellation_Mk_IV_Taurus": "constellation-andromeda",
        "DRAK_Cutlass_Blue": "cutlass-black",
        "AEGS_Avenger_Stalker": "avenger-titan",
        "RSI_Aurora_LN": "aurora-mr",
        "ANVL_Hornet_F7C_Mk_II": "hornet-mk2",
        # slug 접두 일치
        "CRUS_Spirit_C1": "spirit-c1",
        "CRUS_C2_Hercules": "c2-hercules",
        "MISC_Hull_C": "hull-c",
        "CRUS_Mercury_Star_Runner": "mercury-star-runner",
        "ORIG_M60": "origin-m60",
        # 토큰 순서가 slug 와 반대인 형식 (2027-01-02 F8C 매핑 없음 보고)
        "ANVL_Lightning_F8C": "f8c-lightning",
        "ANVL_Lightning_F8C_Exec_Military": "f8c-lightning",
        "ANVL_Lightning_F8A": "f8c-lightning",
        "CRUS_Hercules_C2": "c2-hercules",
        "CRUS_Hercules_A2": "c2-hercules",
        # 토큰이 붙은 형식
        "XIAN_KhartuAl": "khartu-al",
        "DRAK_CommandModule": "command-module",
        "KRIG_P52_Merlin": "p-52-merlin",
        # 모르는 함선은 추측하지 않는다
        "XXXX_Unknown_Ship": None,
        "ANVL_Hornet_F7C": None,   # Mk I/II 구분 불가 -> None
        "": None,
        None: None,
    }
    for class_name, expected in cases.items():
        got = r.resolve(class_name)
        assert got == expected, (class_name, got, expected)
    # 표시명만으로 (class_name 없음) 기본형 포함 전부 도달 가능
    assert r.resolve(None, "F8C Lightning") == "f8c-lightning"
    # 전수 점검: 모든 slug 가 순서 뒤집힘/토큰 병합 class_name 으로도
    # 자기 자신으로 풀리고, 모든 표시명이 자기 slug 로 풀린다.
    import json
    with open(os.path.join(REPO, "ship_images.json"),
              encoding="utf-8") as f:
        data = json.load(f)
    for slug in data["slugs"]:
        toks = ts._tokens(slug)
        for class_name in ("ANVL_" + "_".join(toks),
                           "ANVL_" + "_".join(reversed(toks)),
                           "ANVL_" + "".join(toks)):
            got = r.resolve(class_name)
            assert got == slug, (class_name, got, slug)
    for display, slug in data["variants"].items():
        assert r.resolve(None, display) == slug, (display, slug)
        class_name = "ANVL_" + "_".join(ts._tokens(display))
        assert r.resolve(class_name) == slug, (class_name, slug)
    # 이미지가 실제로 번들돼 있는지
    for slug in ("meteor", "prospector", "constellation-andromeda"):
        path = os.path.join(REPO, "ships", f"{slug}-top.webp")
        assert os.path.isfile(path) and os.path.getsize(path) > 1000, path
    print("resolver OK")


def test_tab_rule():
    ship = "MISC_Prospector"
    # 착석 직후 과도 상태: vehicle 없으면 MINING 이어도 전환 없음
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_MINING", None) is None
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_MINING", ship) == "mining"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_SALVAGE", ship) == "mining"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_COMBAT", ship) == "ship"
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_MISSILE", ship) == "ship"
    # SCANNING 은 짧은 전환이라 유지
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_SCANNING", ship) is None
    assert ts.suggested_page(None, ship) is None
    assert ts.suggested_page("ACTOR_OPERATOR_MODE_WHATEVER", ship) is None
    # 실게임 로그 모드 순서 재현: 과도 MINING -> COMBAT -> SCANNING ->
    # COMBAT -> MISSILE -> 이탈(null vehicle)
    seq = [(("ACTOR_OPERATOR_MODE_MINING", None), None),
           (("ACTOR_OPERATOR_MODE_COMBAT", ship), "ship"),
           (("ACTOR_OPERATOR_MODE_SCANNING", ship), None),
           (("ACTOR_OPERATOR_MODE_COMBAT", ship), "ship"),
           (("ACTOR_OPERATOR_MODE_MISSILE", ship), "ship"),
           (("ACTOR_OPERATOR_MODE_MINING", None), None),
           ((None, None), None)]
    for (mode, vehicle), expected in seq:
        assert ts.suggested_page(mode, vehicle) == expected, (mode, vehicle)
    print("tab rule OK")


def test_service():
    unknown = []
    svc = ts.TelemetryStateService(
        ts.load_resolver(REPO),
        on_unknown_ship=lambda c, v: unknown.append(c))
    snap = svc.snapshot()
    assert snap["connected"] is False and snap["state"] == {}
    svc.update({
        "vehicle_name": "MISC 프로스펙터 (MISC Prospector)",
        "vehicle_class_name": "MISC_Prospector",
        "operator_mode": "ACTOR_OPERATOR_MODE_MINING",
        "shield_level": 0.9, "shield_faces": [0.9],
        "weapons": [{"name": "KLWE_LaserRepeater_S1_1055058864470",
                     "powered": True, "ready": False,
                     "in_preset": True}],
        "seat_name": "MISC_Prospector_SCItem_Seat_1055058864447",
    })
    snap = svc.snapshot()
    st = snap["state"]
    assert snap["connected"] is True
    assert st["ship_slug"] == "prospector", st
    assert st["mode"] == "MINING" and st["suggested_page"] == "mining"
    assert st["weapons"][0]["display_name"] == "KLWE_LaserRepeater_S1"
    assert st["seat_display"] == "MISC_Prospector_SCItem_Seat"
    v1 = snap["version"]
    # 미세한 실드 변화는 버전 bump 없음 (폴링 렌더 스킵)
    svc.update(dict(st, shield_level=0.902, shield_faces=[0.902]))
    assert svc.snapshot()["version"] == v1
    # 큰 변화는 bump
    svc.update(dict(st, shield_level=0.5, shield_faces=[0.5]))
    assert svc.snapshot()["version"] > v1
    # unknown 함선: slug None + 콜백 1회만
    svc.update({"vehicle_class_name": "XXXX_Unknown_Ship",
                "vehicle_name": "?"})
    svc.update({"vehicle_class_name": "XXXX_Unknown_Ship",
                "vehicle_name": "?"})
    assert svc.snapshot()["state"]["ship_slug"] is None
    assert unknown == ["XXXX_Unknown_Ship"], unknown
    # 끊기면 상태 비움
    svc.set_connected(False)
    snap = svc.snapshot()
    assert snap["connected"] is False and snap["state"] == {}
    print("service OK")


def test_strip_instance_id():
    assert ts.strip_instance_id("BEHR_LaserCannon_S3_1056244686365") == \
        "BEHR_LaserCannon_S3"
    assert ts.strip_instance_id("CF-227 Badger") == "CF-227 Badger"
    assert ts.strip_instance_id(None) is None
    print("strip OK")


def test_endpoints():
    import sc_pad_control as m
    from fastapi.testclient import TestClient
    cfg = dict(m.DEFAULTS, pairing_code="123456")
    svc = ts.TelemetryStateService(ts.load_resolver(REPO))
    svc.update({"vehicle_name": "MISC 프로스펙터",
                "vehicle_class_name": "MISC_Prospector",
                "operator_mode": "ACTOR_OPERATOR_MODE_COMBAT",
                "shield_level": 1.0, "shield_faces": [1.0]})
    client = TestClient(m.create_app(m.ScanState({}, {}, {}, {}), cfg, svc))
    headers = {"X-Pairing-Code": "123456"}
    # 페어링 없이는 차단
    assert client.get("/api/telemetry").status_code == 401
    assert client.get("/api/ship-image/prospector").status_code == 401
    r = client.get("/api/telemetry", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["connected"] is True
    assert body["state"]["ship_slug"] == "prospector"
    assert body["state"]["suggested_page"] == "ship"
    # passphrase 가 응답에 새지 않는다
    assert "passphrase" not in r.text
    r = client.get("/api/ship-image/prospector", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert len(r.content) > 1000
    # 모르는 slug / 경로 탈출 차단
    assert client.get("/api/ship-image/nope-ship",
                      headers=headers).status_code == 404
    assert client.get("/api/ship-image/..%2Fconfig",
                      headers=headers).status_code in (400, 404)
    print("endpoints OK")


if __name__ == "__main__":
    test_resolver()
    test_tab_rule()
    test_service()
    test_strip_instance_id()
    test_endpoints()
    print("ALL TELEMETRY STATE TESTS PASS")
