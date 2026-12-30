"""telemetry_log 단위/통합 테스트 (게임 없이 실행 가능).

실행: python tests/telemetry_log_tests.py
grpcio 필요. 가짜 gRPC 서버를 띄워 실제 스트림 수신까지 검증한다.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import telemetry_log as tl


def make_frame(operator_mode=2, gear=1, shield=1.0, event=None):
    import api_pb2
    import types_pb2 as t
    frame = api_pb2.TelemetryStreamResponse()
    frame.header.sequence = 1
    frame.game.state = t.GAME_STATE_IN_GAME
    frame.actor.state.locomotion = t.ACTOR_LOCOMOTION_STATE_SEATED
    frame.actor.state.crew_role = t.ACTOR_CREW_ROLE_PILOT
    frame.actor.state.seat_name = "pilot"
    frame.actor.state.operator_mode = operator_mode
    vs = frame.vehicle.state
    vs.name = "RSI Constellation Taurus"
    vs.class_name = "RSI_Constellation_Taurus"
    vs.lights_enabled = True
    vs.doors.open_state = t.VehicleDoorState.DOOR_OPEN_STATE_CLOSED
    vs.master_mode.mode = t.VEHICLE_MASTER_MODE_SCM
    vs.master_mode.spooled = True
    vs.flight.state.is_landed = False
    vs.flight.state.gear = gear
    vs.flight.state.vtol = t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED
    for group in tl.POWER_GROUPS:
        setattr(vs.power, group, True)
    vs.shields.level = shield
    vs.shields.faces.extend([shield, shield, shield, shield])
    vs.health = 0.97
    frame.weapons.preset_index = 0
    frame.weapons.preset_name = "All Weapons"
    w = frame.weapons.weapons.add()
    w.name = "CF-227 Badger Laser Repeater"
    w.is_powered = True
    w.ready_to_fire = True
    w.contained_in_preset = True
    cm = frame.weapons.countermeasures.add()
    cm.type = t.Countermeasures.COUNTERMEASURE_TYPE_DECOY
    cm.amount = 48
    if event is not None:
        frame.events.events.add().type = event
    return frame


def test_extract_and_diff():
    import types_pb2 as t
    s1 = tl.extract_state(make_frame())
    assert s1["operator_mode"] == "ACTOR_OPERATOR_MODE_FLIGHT", s1
    assert s1["vehicle_class_name"] == "RSI_Constellation_Taurus"
    assert s1["gear"] == "VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED"
    assert s1["power"]["shield_generators"] is True
    assert s1["weapons"][0]["name"].startswith("CF-227")
    assert s1["countermeasures"] == [
        {"type": "COUNTERMEASURE_TYPE_DECOY", "amount": 48}]

    # 모드 전환 + 기어 전개 + 실드 소폭 하락(임계값 미만) -> 실드는 안 바뀜
    s2 = tl.extract_state(make_frame(
        operator_mode=t.ACTOR_OPERATOR_MODE_MINING,
        gear=t.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED, shield=0.98))
    changed = tl.diff_state(s1, s2)
    assert changed["operator_mode"] == "ACTOR_OPERATOR_MODE_MINING"
    assert "gear" in changed and "shield_level" not in changed, changed

    # 실드 큰 하락은 기록
    s3 = tl.extract_state(make_frame(shield=0.80))
    assert tl.diff_state(s1, s3)["shield_level"] == 0.80

    # 빈 프레임도 크래시 없이 None 상태
    import api_pb2
    empty = tl.extract_state(api_pb2.TelemetryStreamResponse())
    assert empty["operator_mode"] is None and empty["power"] is None
    print("extract/diff OK")


def test_config():
    assert tl.telemetry_config({}) == {
        "enabled": True, "passphrase": "",
        "host": "127.0.0.1", "port": 2942}
    bad = tl.telemetry_config({"telemetry_port": "x",
                               "telemetry_enabled": False})
    assert bad["port"] == 2942 and bad["enabled"] is False
    print("config OK")


def test_fake_server_end_to_end():
    import grpc
    import api_pb2
    import api_pb2_grpc
    import types_pb2 as t
    from concurrent import futures

    seen_auth = []

    class Servicer(api_pb2_grpc.GameTelemetryServiceServicer):
        def ListTriggerableActions(self, request, context):
            seen_auth.append(dict(context.invocation_metadata()))
            resp = api_pb2.ListTriggerableActionsResponse()
            a = resp.actions.add()
            a.action_name = "v_landing_request"
            a.category = "flight"
            a.holdable = False
            return resp

        def TelemetryStream(self, request, context):
            yield make_frame(event=t.GameEvent.GAME_EVENT_TYPE_ACTOR_ENTER_SEAT)
            yield make_frame()  # 동일 상태 -> state 줄 추가 없음
            yield make_frame(operator_mode=t.ACTOR_OPERATOR_MODE_SCANNING,
                             shield=0.90)
            time.sleep(0.2)

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    api_pb2_grpc.add_GameTelemetryServiceServicer_to_server(Servicer(), server)
    # 일부 샌드박스는 로컬 TCP HTTP/2 를 가로채므로 POSIX 에서는 유닉스 소켓 사용
    sock = None
    if os.name != "nt":
        sock = os.path.join(tempfile.mkdtemp(), "tlm.sock")
        server.add_insecure_port(f"unix://{sock}")
        host, port = f"unix://{sock}", 0
    else:
        port = server.add_insecure_port("127.0.0.1:0")
        host = "127.0.0.1"
    server.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            logger = tl.start_telemetry_logging(
                {"telemetry_enabled": True, "telemetry_passphrase": "secret1",
                 "telemetry_host": host, "telemetry_port": port}, tmp)
            assert logger is not None
            deadline = time.time() + 5
            lines = []
            while time.time() < deadline:
                path = os.path.join(tmp, tl.LOG_NAME)
                if os.path.exists(path):
                    lines = [json.loads(x) for x in open(path, encoding="utf-8")]
                    if any(l.get("type") == "state"
                           and l["changed"].get("operator_mode")
                           == "ACTOR_OPERATOR_MODE_SCANNING" for l in lines):
                        break
                time.sleep(0.1)
            logger.stop()
            types = [l["type"] for l in lines]
            assert "start" in types and "actions" in types, types
            assert "connected" in types and "first_frame" in types, types
            actions = next(l for l in lines if l["type"] == "actions")
            assert actions["actions"][0]["action_name"] == "v_landing_request"
            events = [l for l in lines if l["type"] == "event"]
            assert events and "ENTER_SEAT" in events[0]["event"], events
            states = [l for l in lines if l["type"] == "state"]
            assert len(states) == 2, states  # 초기 + 스캔 전환 (중복 프레임 제외)
            assert seen_auth and seen_auth[0].get("authorization") == "Bearer secret1"
            # passphrase 가 로그에 새지 않는다
            raw = open(os.path.join(tmp, tl.LOG_NAME), encoding="utf-8").read()
            assert "secret1" not in raw
    finally:
        server.stop(0)
    print("fake server end-to-end OK")


def test_missing_grpc_degrades():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with tempfile.TemporaryDirectory() as tmp:
        stub = os.path.join(tmp, "grpc.py")
        with open(stub, "w") as f:
            f.write("raise ImportError('no grpc here')\n")
        code = (
            "import sys; sys.path.insert(0, %r); sys.path.insert(1, %r)\n"
            "import telemetry_log as tl\n"
            "lg = tl.TelemetryLogger({'telemetry_enabled': True}, %r)\n"
            "print('started=', lg.start())\n" % (tmp, repo, tmp))
        env = dict(os.environ, PYTHONPATH=tmp)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                             text=True, env=env, cwd=tmp, timeout=30)
        assert out.returncode == 0, out.stderr
        assert "started= False" in out.stdout, out.stdout
        log = open(os.path.join(tmp, tl.LOG_NAME), encoding="utf-8").read()
        assert '"unavailable"' in log, log
    print("missing grpc degradation OK")


def test_disabled():
    with tempfile.TemporaryDirectory() as tmp:
        logger = tl.TelemetryLogger({"telemetry_enabled": False}, tmp)
        assert logger.start() is False
        log = open(os.path.join(tmp, tl.LOG_NAME), encoding="utf-8").read()
        assert '"disabled"' in log
    print("disabled OK")


def test_destination_and_sentinel():
    # 2026-12-30 실게임 버그: quantum destination(LocationName proto)을
    # 그대로 담아 json.dumps TypeError -> 연결 플래핑. 문자열만 추출해야 한다.
    from types import SimpleNamespace as NS
    dest = NS(id="loc-1", display_name="Port Tressler")
    frame = NS(actor=None, weapons=None, game=None, vehicle=NS(state=NS(
        flight=NS(state=None, instruments=NS(
            speed=100.0, hydrogen_fuel=0.5, quantum_fuel=None,
            radar_altitude=3.4028234663852886e+38, boost=None)),
        doors=None, master_mode=None, power=None, shields=None,
        annunciators=None, name="Hull B", class_name="MISC_Hull_B",
        manufacturer=None, type=None, lights_enabled=True, health=1.0,
        quantum_travel=NS(state=None, destination=dest, eta_seconds=60.0))))
    state = tl.extract_state(frame, types=None)
    assert state["quantum_destination"] == {
        "id": "loc-1", "display_name": "Port Tressler"}, state
    json.dumps(state)  # 직렬화 가능해야 한다
    # FLT_MAX 센티넬은 없음(None)으로
    assert state["radar_altitude"] is None, state
    assert tl._radar_altitude(123.456) == 123.456
    assert tl._radar_altitude(float("inf")) is None
    assert tl._location_name(None) is None
    assert tl._location_name(NS(id="", display_name="")) is None
    # write() 는 직렬화 불가 값이 섞여도 예외를 던지지 않는다
    with tempfile.TemporaryDirectory() as tmp:
        logger = tl.TelemetryLogger({"telemetry_enabled": False}, tmp)
        logger.write({"type": "state", "changed": {"x": object()}})
        lines = open(os.path.join(tmp, tl.LOG_NAME), encoding="utf-8").read()
        assert '"state"' in lines, lines
    print("destination/sentinel OK")


if __name__ == "__main__":
    test_config()
    test_destination_and_sentinel()
    test_extract_and_diff()
    test_disabled()
    test_missing_grpc_degrades()
    test_fake_server_end_to_end()
    print("ALL TELEMETRY TESTS PASS")
