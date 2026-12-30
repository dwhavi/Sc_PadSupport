"""임시 패드 로그 테스트 (input_diagnostics.jsonl 확장).

실행: python tests/pad_log_tests.py
- 덱 입력/실드 집중/실패 기록, config 토글, 로테이션
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
os.chdir(REPO)
import sc_pad_control as m
from fastapi.testclient import TestClient

SHIELD_XML = (
    '<ActionMaps><actionmap name="spaceship_defensive">'
    '<action name="v_shield_raise_level_right"><rebind input="kb1_np_6"/></action>'
    '</actionmap></ActionMaps>')


class FakeTelemetry:
    def snapshot(self):
        return {"connected": True, "state": {
            "shield_faces": [0.8, 0.9, 0.7, 0.45], "shield_level": 0.71,
            "vehicle_class_name": "TEST_Ship", "mode": "COMBAT"}}


def read_log(tmp):
    p = Path(tmp) / "input_diagnostics.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]


def test_deck_and_shield_log():
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "actionmaps.xml"
        xml.write_text(SHIELD_XML)
        cfg = dict(m.DEFAULTS, pairing_code="123456",
                   actionmaps_path=str(xml), pad_input_log_enabled=True)
        m._AM_CACHE["path"] = None
        client = TestClient(m.create_app(
            m.ScanState({}, {}, {}, {}), cfg, telemetry=FakeTelemetry()))
        headers = {"X-Pairing-Code": "123456"}
        with patch.object(m, "EXE_DIR", tmp), \
                patch.object(m, "_override_path",
                             return_value=str(Path(tmp) / "ov.json")), \
                patch.object(m, "_game_focused", return_value=True), \
                patch.object(m, "_send_input", return_value=(True, "ok")):
            r = client.post("/api/input", headers=headers, json={
                "type": "press", "key": "np_6",
                "log": {"shield_dir": "right", "gesture": "tap",
                        "focus_before": {"front": 0, "right": 0, "back": 0, "left": 0},
                        "focus_after": {"front": 0, "right": 1, "back": 0, "left": -1}}})
            assert r.status_code == 200, r.text
            r = client.post("/api/input", headers=headers,
                            json={"type": "press", "key": "np_9"})
            assert r.status_code == 400, r.text
            # 막힌 실드 탭 기록 전용: 키 전송 없이 사유만 남는다.
            # 게임 포커스가 없어도 기록돼야 한다.
            with patch.object(m, "_game_focused", return_value=False):
                r = client.post("/api/input", headers=headers, json={
                    "type": "log", "key": "",
                    "log": {"shield_dir": "front", "gesture": "tap",
                            "reason": "bubble_shield", "face_count": 1,
                            "focus_before": {"front": 0, "right": 0,
                                             "back": 0, "left": 0}}})
            assert r.status_code == 200, r.text
            r = client.post("/api/input", headers=headers, json={
                "type": "log", "key": "",
                "log": {"shield_dir": "reset", "gesture": "reset",
                        "reason": "key_unbound", "face_count": 4}})
            assert r.status_code == 200, r.text
        rows = [r for r in read_log(tmp) if r.get("type") == "deck_input"]
        assert len(rows) == 4, rows
        ok_row, fail_row, bubble_row, unbound_row = rows
        assert bubble_row["action"] == "shield_blocked"
        assert not bubble_row["ok"] and bubble_row["key"] == ""
        assert bubble_row["msg"] == "bubble_shield"
        assert bubble_row["shield"]["reason"] == "bubble_shield"
        assert bubble_row["shield"]["face_count"] == 1
        assert bubble_row["shield"]["faces"] == [0.8, 0.9, 0.7, 0.45]
        assert unbound_row["shield"]["reason"] == "key_unbound"
        assert unbound_row["shield"]["shield_dir"] == "reset"
        assert ok_row["ok"] and ok_row["key"] == "np_6"
        assert ok_row["button_id"] == "shield-right", ok_row
        assert ok_row["shield"]["shield_dir"] == "right"
        assert ok_row["shield"]["focus_after"]["right"] == 1
        assert ok_row["shield"]["faces"] == [0.8, 0.9, 0.7, 0.45]
        assert not fail_row["ok"]
    print("deck/shield log OK")


def test_toggle_and_rotation():
    with tempfile.TemporaryDirectory() as tmp:
        with patch.object(m, "EXE_DIR", tmp):
            m._PAD_LOG_ENABLED = False
            m._pad_log("deck_input", action="press", key="np_6", ok=True)
            assert read_log(tmp) == []
            m._PAD_LOG_ENABLED = True
            big = Path(tmp) / "input_diagnostics.jsonl"
            big.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
            m._pad_log("exception", error="boom", where="test")
            assert (Path(tmp) / "input_diagnostics.jsonl.1").exists()
            rows = read_log(tmp)
            assert rows[0]["type"] == "exception" and rows[0]["error"] == "boom"
    m._PAD_LOG_ENABLED = True
    print("toggle/rotation OK")


def test_options_endpoint():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = dict(m.DEFAULTS, pairing_code="123456",
                   pad_input_log_enabled=True, telemetry_enabled=True,
                   only_when_game_focused=True, custom_key="keep")
        # 기존 config 파일의 다른 키가 덮이지 않아야 한다
        Path(tmp, "config.json").write_text(json.dumps(
            {"pairing_code": "123456", "custom_key": "keep"}))
        client = TestClient(m.create_app(
            m.ScanState({}, {}, {}, {}), cfg, telemetry=FakeTelemetry()))
        headers = {"X-Pairing-Code": "123456"}
        with patch.object(m, "EXE_DIR", tmp):
            r = client.get("/api/options", headers=headers)
            assert r.status_code == 200, r.text
            assert r.json()["options"] == {
                "pad_input_log_enabled": True, "telemetry_enabled": True,
                "only_when_game_focused": True}, r.json()
            r = client.post("/api/options", headers=headers, json={
                "key": "pad_input_log_enabled", "enabled": False})
            assert r.status_code == 200 and r.json()["enabled"] is False
            assert m._PAD_LOG_ENABLED is False
            saved = json.loads(Path(tmp, "config.json").read_text())
            assert saved["pad_input_log_enabled"] is False
            assert saved["custom_key"] == "keep", saved
            # 꺼진 동안은 로그가 남지 않는다
            m._pad_log("deck_input", action="press", key="np_6", ok=True)
            rows = read_log(tmp)
            assert [x.get("type") for x in rows] == ["pad_log_toggle"], rows
            r = client.post("/api/options", headers=headers, json={
                "key": "telemetry_enabled", "enabled": False})
            assert r.status_code == 200
            r = client.post("/api/options", headers=headers, json={
                "key": "only_when_game_focused", "enabled": False})
            assert r.status_code == 200
            assert cfg["only_when_game_focused"] is False
            r = client.post("/api/options", headers=headers, json={
                "key": "pairing_code", "enabled": False})
            assert r.status_code == 400, r.text
            r = client.post("/api/options", headers=headers, json={
                "key": "pad_input_log_enabled", "enabled": True})
            assert r.status_code == 200 and m._PAD_LOG_ENABLED is True
            r = client.get("/api/options")
            assert r.status_code == 401, r.text
    m._PAD_LOG_ENABLED = True
    print("options endpoint OK")


if __name__ == "__main__":
    test_deck_and_shield_log()
    test_toggle_and_rotation()
    test_options_endpoint()
    print("ALL PAD LOG TESTS PASS")
