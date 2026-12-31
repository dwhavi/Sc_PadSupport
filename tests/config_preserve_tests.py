"""config.json 사용자 입력값(passphrase 등) 보존 테스트.

실행: python tests/config_preserve_tests.py
- 실행 중 config.json을 고쳐 passphrase를 넣은 뒤 종료/GUI 저장이
  시작 시점 메모리 cfg로 덮어써 값을 지우던 문제의 재현/회귀 방지
- BOM 저장, 깨진 JSON 백업+보호 키 복구, 옵션 토글 저장 경로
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


def _patched(tmp):
    return patch.object(m, "CONFIG_PATH", str(Path(tmp) / "config.json"))


def test_stale_cfg_save_preserves_passphrase():
    """앱 실행 중 파일을 고쳐 넣은 passphrase가 종료 저장에서 살아남는다."""
    with tempfile.TemporaryDirectory() as tmp, _patched(tmp):
        cfg = m.load_config()  # 시작 시점: passphrase 비어 있음
        assert not cfg["telemetry_passphrase"]
        # 사용자가 실행 중 config.json에 passphrase를 직접 넣음
        Path(tmp, "config.json").write_text(json.dumps(
            {"telemetry_passphrase": "secret123", "pairing_code": "654321",
             "actionmaps_path": "C:/sc/actionmaps.xml",
             "custom_unknown_key": 7}), encoding="utf-8")
        cfg["pairing_code"] = "111111"  # 메모리에 있던 값
        m.save_config(cfg)  # 종료/GUI 저장 경로
        saved = json.loads(Path(tmp, "config.json").read_text())
        assert saved["telemetry_passphrase"] == "secret123", saved
        assert saved["actionmaps_path"] == "C:/sc/actionmaps.xml", saved
        assert saved["custom_unknown_key"] == 7, saved
        # 메모리 cfg도 보존값으로 동기화된다
        assert cfg["telemetry_passphrase"] == "secret123", cfg
    print("stale cfg save OK")


def test_bom_config_loads():
    """메모장 UTF-8 BOM 저장이어도 passphrase를 읽는다."""
    with tempfile.TemporaryDirectory() as tmp, _patched(tmp):
        Path(tmp, "config.json").write_bytes(
            b'\xef\xbb\xbf{"telemetry_passphrase": "bomsecret",'
            b' "pairing_code": "222222"}')
        cfg = m.load_config()
        assert cfg["telemetry_passphrase"] == "bomsecret", cfg
        assert cfg["pairing_code"] == "222222", cfg
    print("bom OK")


def test_broken_config_backup_and_salvage():
    """깨진 JSON: 원본 .bak 백업 + 보호 키 복구 + 저장해도 유지."""
    with tempfile.TemporaryDirectory() as tmp, _patched(tmp):
        Path(tmp, "config.json").write_text(
            '{"telemetry_passphrase": "keepme", "pairing_code": "333333",}',
            encoding="utf-8")  # trailing comma로 깨진 JSON
        cfg = m.load_config()
        assert cfg["telemetry_passphrase"] == "keepme", cfg
        assert cfg["pairing_code"] == "333333", cfg
        assert Path(tmp, "config.json.bak").exists()
        m.save_config(cfg)
        saved = json.loads(Path(tmp, "config.json").read_text())
        assert saved["telemetry_passphrase"] == "keepme", saved
        assert saved["pairing_code"] == "333333", saved
    print("broken salvage OK")


def test_new_value_wins_and_clear_after_restart():
    """새 값이 있으면 그 값이 이기고, 파일에서 지우고 재시작하면 비워진다."""
    with tempfile.TemporaryDirectory() as tmp, _patched(tmp):
        Path(tmp, "config.json").write_text(json.dumps(
            {"telemetry_passphrase": "old"}), encoding="utf-8")
        cfg = m.load_config()
        cfg["telemetry_passphrase"] = "new"
        m.save_config(cfg)
        assert json.loads(Path(tmp, "config.json").read_text())[
            "telemetry_passphrase"] == "new"
        # 사용자가 파일에서 직접 지우고 재시작한 경우
        Path(tmp, "config.json").write_text(json.dumps(
            {"telemetry_passphrase": ""}), encoding="utf-8")
        cfg = m.load_config()
        m.save_config(cfg)
        assert json.loads(Path(tmp, "config.json").read_text())[
            "telemetry_passphrase"] == ""
    print("new value wins OK")


def test_option_toggle_preserves_passphrase():
    """옵션 토글 저장 경로도 passphrase를 지우지 않는다 (깨진 파일 포함)."""
    with tempfile.TemporaryDirectory() as tmp, _patched(tmp), \
            patch.object(m, "EXE_DIR", tmp):
        Path(tmp, "config.json").write_text(
            '{"telemetry_passphrase": "optsecret",}', encoding="utf-8")
        cfg = dict(m.DEFAULTS, pairing_code="123456")
        client = TestClient(m.create_app(
            m.ScanState({}, {}, {}, {}), cfg))
        r = client.post("/api/options",
                        json={"key": "pad_input_log_enabled",
                              "enabled": False},
                        headers={"X-Pairing-Code": "123456"})
        assert r.status_code == 200, r.text
        saved = json.loads(Path(tmp, "config.json").read_text())
        assert saved["telemetry_passphrase"] == "optsecret", saved
        assert saved["pad_input_log_enabled"] is False, saved
        assert Path(tmp, "config.json.bak").exists()
    print("option toggle OK")


if __name__ == "__main__":
    test_stale_cfg_save_preserves_passphrase()
    test_bom_config_loads()
    test_broken_config_backup_and_salvage()
    test_new_value_wins_and_clear_after_restart()
    test_option_toggle_preserves_passphrase()
    print("ALL OK")
