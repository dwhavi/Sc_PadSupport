"""Star Citizen Game Telemetry 로거 (선택 기능, 기본 켜짐).

게임 PC 로컬 gRPC(127.0.0.1:2942)에 붙어 상태 *변화*만
telemetry_log.jsonl 에 기록한다. grpcio 나 생성된 proto 모듈이 없거나
게임이 꺼져 있어도 앱 본체 동작에는 영향을 주지 않는다.

proto 출처: https://github.com/cig-oss/starcitizen-sdk (sc-5.0.5)
  crates/sc-telemetry-proto/proto/sc/game/telemetry/v1/{api,types}.proto
  -> api_pb2.py / api_pb2_grpc.py / types_pb2.py (flat import 로 패치됨)

config.json 키:
  telemetry_enabled    bool  기본 True
  telemetry_passphrase str   게임 Comms 설정의 passphrase
  telemetry_host       str   기본 "127.0.0.1"
  telemetry_port       int   기본 2942
"""
import json
import math
import os
import threading
import time

LOG_NAME = "telemetry_log.jsonl"
MAX_LOG_BYTES = 5 * 1024 * 1024     # input_diagnostics.jsonl 과 같은 .1 로테이션
HEARTBEAT_S = 30.0
SHIELD_DELTA = 0.05                 # 실드 변화 기록 임계값 (스팸 방지)
RETRY_MIN_S = 2.0
RETRY_MAX_S = 10.0

POWER_GROUPS = ("powerplants", "engines", "weapons", "coolers",
                "life_support", "gravity_generators", "sensors",
                "shield_generators", "shield_emitters")
ANNUNCIATORS = ("pwr", "wpn", "thr", "shld", "cool",
                "qdrv", "radr", "prox", "hit", "misl")


def telemetry_config(cfg):
    """config dict 에서 텔레메트리 설정을 기본값과 함께 꺼낸다."""
    cfg = cfg or {}
    try:
        port = int(cfg.get("telemetry_port", 2942))
    except (TypeError, ValueError):
        port = 2942
    return {
        "enabled": bool(cfg.get("telemetry_enabled", True)),
        "passphrase": str(cfg.get("telemetry_passphrase", "") or ""),
        "host": str(cfg.get("telemetry_host", "127.0.0.1") or "127.0.0.1"),
        "port": port,
    }


# ---------------------------------------------------------------- 필드 접근
def _get(obj, name):
    """proto 메시지/일반 객체에서 필드를 방어적으로 읽는다. 없으면 None.

    proto3 optional/메시지 필드는 HasField 로 존재 여부를 확인하고,
    일반 스칼라 필드(HasField 불가)는 값을 그대로 반환한다.
    """
    if obj is None:
        return None
    try:
        value = getattr(obj, name)
    except Exception:
        return None
    has_field = getattr(obj, "HasField", None)
    if callable(has_field):
        try:
            if not has_field(name):
                return None
        except Exception:
            pass  # 스칼라 필드 등 HasField 대상이 아니면 값 사용
    return value


def _enum_name(enum_cls, value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if enum_cls is not None:
        try:
            return enum_cls.Name(int(value))
        except Exception:
            pass
    return int(value) if isinstance(value, int) else str(value)


def _types():
    try:
        import types_pb2
        return types_pb2
    except Exception:
        return None


def extract_state(frame, types=None):
    """TelemetryStreamResponse 한 프레임 -> 평탄한 상태 dict.

    없는 프레임/필드는 None 으로 둔다 (크래시 금지). 실드 수치는
    반올림해서 diff 노이즈를 줄인다.
    """
    t = types if types is not None else _types()

    def enum(name):
        return getattr(t, name, None) if t is not None else None

    actor = _get(frame, "actor")
    astate = _get(actor, "state")
    vehicle = _get(frame, "vehicle")
    vstate = _get(vehicle, "state")
    flight = _get(vstate, "flight")
    fstate = _get(flight, "state")
    doors = _get(vstate, "doors")
    master = _get(vstate, "master_mode")
    power = _get(vstate, "power")
    shields = _get(vstate, "shields")
    ann = _get(vstate, "annunciators")
    quantum = _get(vstate, "quantum_travel")
    instruments = _get(flight, "instruments")
    boost = _get(instruments, "boost")
    weapons_frame = _get(frame, "weapons")
    game = _get(frame, "game")

    weapons = None
    if weapons_frame is not None:
        weapons = []
        for w in _get(weapons_frame, "weapons") or []:
            weapons.append({
                "name": _get(w, "name"),
                "powered": _get(w, "is_powered"),
                "ready": _get(w, "ready_to_fire"),
                "in_preset": _get(w, "contained_in_preset"),
            })
    countermeasures = None
    if weapons_frame is not None:
        countermeasures = [
            {"type": _cm_type_name(t, c), "amount": _get(c, "amount")}
            for c in _get(weapons_frame, "countermeasures") or []
        ]

    return {
        "game_state": _enum_name(enum("GameState"), _get(game, "state")),
        "menu_open": _get(game, "menu_open"),
        "game_mode": _get(game, "game_mode") or None,
        "operator_mode": _enum_name(enum("ActorOperatorMode"),
                                    _get(astate, "operator_mode")),
        "locomotion": _enum_name(enum("ActorLocomotionState"),
                                 _get(astate, "locomotion")),
        "crew_role": _enum_name(enum("ActorCrewRole"),
                                _get(astate, "crew_role")),
        "seat_name": _get(astate, "seat_name") or None,
        "vehicle_name": _get(vstate, "name") or None,
        "vehicle_class_name": _get(vstate, "class_name") or None,
        "manufacturer": _get(vstate, "manufacturer") or None,
        "vehicle_type": _enum_name(enum("VehicleType"),
                                   _get(vstate, "type")),
        "lights": _get(vstate, "lights_enabled"),
        "doors_open": _enum_name(
            getattr(getattr(t, "VehicleDoorState", None), "DoorOpenState", None)
            if t is not None else None, _get(doors, "open_state")),
        "doors_lock": _enum_name(
            getattr(getattr(t, "VehicleDoorState", None), "DoorLockState", None)
            if t is not None else None, _get(doors, "lock_state")),
        "master_mode": _enum_name(enum("VehicleMasterMode"),
                                  _get(master, "mode")),
        "master_spooled": _get(master, "spooled"),
        "landed": _get(fstate, "is_landed"),
        "gear": _enum_name(enum("VehicleComponentDeploymentState"),
                           _get(fstate, "gear")),
        "vtol": _enum_name(enum("VehicleComponentDeploymentState"),
                           _get(fstate, "vtol")),
        "transformation": _enum_name(
            enum("VehicleComponentDeploymentState"),
            _get(fstate, "transformation")),
        "power": ({g: _get(power, g) for g in POWER_GROUPS}
                  if power is not None else None),
        "annunciators": (
            {a: _enum_name(
                getattr(getattr(t, "VehicleAnnunciator", None),
                        "AnnunciatorState", None) if t is not None else None,
                _get(ann, a)) for a in ANNUNCIATORS}
            if ann is not None else None),
        "shield_level": _round(_get(shields, "level")),
        "shield_faces": ([_round(f) for f in _get(shields, "faces")]
                         if shields is not None else None),
        "hull_health": _round(_get(vstate, "health")),
        "quantum_state": _enum_name(enum("QuantumTravelState"),
                                    _get(quantum, "state")),
        "quantum_destination": _location_name(_get(quantum, "destination")),
        "quantum_eta_s": _round(_get(quantum, "eta_seconds")),
        # instruments: proto 필드 존재 확인됨. 값 스케일(연료 비율 등)은
        # 실게임 로그로 검증 전이라 표시 쪽에서 방어적으로 해석한다.
        "speed": _round(_get(instruments, "speed")),
        "hydrogen_fuel": _round(_get(instruments, "hydrogen_fuel")),
        "quantum_fuel": _round(_get(instruments, "quantum_fuel")),
        "radar_altitude": _radar_altitude(_get(instruments, "radar_altitude")),
        "boost_reserves": _round(_get(boost, "reserves")),
        "boost_engaged": _get(boost, "engaged"),
        "weapon_preset_index": _get(weapons_frame, "preset_index"),
        "weapon_preset_name": _get(weapons_frame, "preset_name") or None,
        "weapons": weapons,
        "countermeasures": countermeasures,
    }


def _cm_type_name(types, cm):
    cls = None
    if types is not None:
        cls = getattr(getattr(types, "Countermeasures", None),
                      "CountermeasureType", None)
    return _enum_name(cls, _get(cm, "type"))


def _round(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, 3)


def _location_name(obj):
    """LocationName proto -> {id, display_name} dict. 없으면 None.

    proto 객체를 그대로 상태 dict 에 담으면 json.dumps 가 TypeError 를
    던져 스트림이 끊긴다 (2026-12-30 실게임 로그: 퀀텀 목적지 설정 시
    2초 간격 연결 플래핑). 문자열 필드만 꺼낸다.
    """
    if obj is None:
        return None
    if isinstance(obj, str):
        return {"id": None, "display_name": obj} if obj else None
    loc_id = _get(obj, "id") or None
    display = _get(obj, "display_name") or None
    if loc_id is None and display is None:
        return None
    return {"id": str(loc_id) if loc_id is not None else None,
            "display_name": str(display) if display is not None else None}


# 우주 공간 등 레이더 고도가 없을 때 게임이 보내는 FLT_MAX 센티넬
_RADAR_SENTINEL = 3.0e38


def _radar_altitude(value):
    number = _round(value)
    if number is None or abs(number) >= _RADAR_SENTINEL:
        return None
    return number


def extract_events(frame, types=None):
    t = types if types is not None else _types()
    cls = None
    if t is not None:
        cls = getattr(getattr(t, "GameEvent", None), "GameEventType", None)
    events_frame = _get(frame, "events")
    out = []
    for e in _get(events_frame, "events") or []:
        out.append(_enum_name(cls, _get(e, "type")))
    return out


def frame_structure(frame, _depth=0):
    """첫 프레임 디버깅용: 존재하는 필드 이름 트리."""
    if _depth > 4:
        return "..."
    list_fields = getattr(frame, "ListFields", None)
    if callable(list_fields):
        try:
            out = {}
            for field, value in list_fields():
                if hasattr(value, "ListFields"):
                    out[field.name] = frame_structure(value, _depth + 1)
                elif hasattr(value, "__len__") and not isinstance(
                        value, (str, bytes)):
                    out[field.name] = f"[{len(value)}]"
                else:
                    out[field.name] = type(value).__name__
            return out
        except Exception:
            pass
    if hasattr(frame, "__dict__"):
        return {k: type(v).__name__ for k, v in vars(frame).items()}
    return type(frame).__name__


# 로그 기록 임계값 (이 미만 변화는 기록하지 않음). 표시용 상태 서비스는
# 원본 값을 그대로 받으므로 게이지 부드러움과 무관하다.
LOG_DELTAS = {"shield_level": SHIELD_DELTA, "speed": 5.0,
              "hydrogen_fuel": 0.01, "quantum_fuel": 0.01,
              "radar_altitude": 10.0, "boost_reserves": 0.05,
              "quantum_eta_s": 5.0}


def diff_state(prev, cur):
    """이전 상태와 비교해 바뀐 키만 반환. 수치 필드는 임계값 이상일 때만."""
    if prev is None:
        return dict(cur)
    changed = {}
    for key, value in cur.items():
        old = prev.get(key)
        if key in LOG_DELTAS:
            if _shield_changed(old, value, LOG_DELTAS[key]):
                changed[key] = value
        elif key == "shield_faces":
            if _faces_changed(old, value):
                changed[key] = value
        elif old != value:
            changed[key] = value
    return changed


def _shield_changed(old, new, delta=SHIELD_DELTA):
    if (old is None) != (new is None):
        return True
    if old is None:
        return False
    return abs(new - old) >= delta


def _faces_changed(old, new):
    if (old is None) != (new is None):
        return True
    if old is None:
        return False
    if len(old) != len(new):
        return True
    return any(abs(a - b) >= SHIELD_DELTA for a, b in zip(old, new))


# ---------------------------------------------------------------- 로거 본체
class TelemetryLogger:
    """백그라운드 스레드에서 텔레메트리를 받아 변화만 JSONL 로 남긴다."""

    def __init__(self, cfg, log_dir, config_reloader=None,
                 on_state=None, on_connection=None):
        self.cfg = telemetry_config(cfg)
        self.log_dir = log_dir
        self.log_path = os.path.join(log_dir, LOG_NAME)
        self.config_reloader = config_reloader  # () -> cfg dict (passphrase 재읽기)
        self.on_state = on_state            # (state dict) 표시용 상태 서비스
        self.on_connection = on_connection  # (bool) 연결 상태 알림
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._frames = 0
        self._connected = False

    # -- 파일 기록 (input_diagnostics.jsonl 과 같은 방식)
    def write(self, record):
        try:
            with self._lock:
                if (os.path.exists(self.log_path)
                        and os.path.getsize(self.log_path) > MAX_LOG_BYTES):
                    os.replace(self.log_path, self.log_path + ".1")
                now = time.time()
                stamp = time.strftime("%Y-%m-%dT%H:%M:%S",
                                      time.localtime(now))
                stamp += f".{int(now % 1 * 1000):03d}"
                line = dict(time=stamp, **record)
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(line, ensure_ascii=False,
                                       default=str) + "\n")
        except (OSError, TypeError, ValueError):
            pass  # 로그 실패가 스트림/앱을 막으면 안 된다

    def start(self):
        if not self.cfg["enabled"]:
            self.write({"type": "disabled",
                        "note": "telemetry_enabled=false"})
            print("[telemetry] 비활성화됨 (config telemetry_enabled=false)")
            return False
        missing = self._missing_deps()
        if missing:
            self.write({"type": "unavailable", "missing": missing,
                        "note": "pip install grpcio 후 재시작 필요"})
            print(f"[telemetry] 사용 불가 ({missing}). "
                  "앱은 정상 동작합니다. pip install grpcio 후 재시작하세요.")
            return False
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="telemetry-log")
        self._thread.start()
        print(f"[telemetry] 로깅 시작 -> {self.log_path}")
        return True

    def stop(self):
        self._stop.set()

    @staticmethod
    def _missing_deps():
        for mod in ("grpc", "api_pb2", "api_pb2_grpc", "types_pb2"):
            try:
                __import__(mod)
            except Exception as e:
                return f"{mod}: {e}"
        return None

    def _refresh_config(self):
        if self.config_reloader is None:
            return
        try:
            fresh = telemetry_config(self.config_reloader())
        except Exception:
            return
        # passphrase/host/port 변경만 반영 (enabled 토글은 재시작 필요)
        changed = [key for key in ("passphrase", "host", "port")
                   if self.cfg[key] != fresh[key]]
        for key in changed:
            self.cfg[key] = fresh[key]
        if changed:
            # 어떤 키가 바뀌었는지만 기록 (passphrase 값 자체는 절대 기록 금지)
            self.write({"type": "config_changed", "keys": changed,
                        "passphrase_set": bool(self.cfg["passphrase"])})

    def _notify_connection(self, connected):
        self._connected = connected
        if self.on_connection is not None:
            try:
                self.on_connection(connected)
            except Exception:
                pass

    def _run(self):
        import grpc
        import api_pb2
        import api_pb2_grpc
        import types_pb2

        self.write({"type": "start", "host": self.cfg["host"],
                    "port": self.cfg["port"],
                    "passphrase_set": bool(self.cfg["passphrase"])})
        retry = RETRY_MIN_S
        warned_no_passphrase = False
        # 접속 전 반복 실패는 첫 줄만 남기고 접속 시 요약한다
        # (실게임 로그에서 disconnected 89줄이 전부 접속 전 재시도였음).
        fail_count = 0
        fail_codes = {}
        last_fail_code = object()
        while not self._stop.is_set():
            self._refresh_config()
            if not self.cfg["passphrase"] and not warned_no_passphrase:
                warned_no_passphrase = True
                self.write({"type": "warning",
                            "note": "telemetry_passphrase 비어 있음. "
                                    "게임 Comms 설정의 passphrase 를 "
                                    "config.json 에 넣으면 재시작 없이 반영됨"})
                print("[telemetry] passphrase 가 비어 있어요. config.json 의 "
                      "telemetry_passphrase 에 게임 Comms 설정 값을 넣으세요.")
            host = self.cfg["host"]
            # "unix:///path" 형태면 그대로 (테스트용), 아니면 host:port
            target = host if host.startswith("unix:") else f"{host}:{self.cfg['port']}"
            metadata = [("authorization",
                         f"Bearer {self.cfg['passphrase']}")]
            # 로컬 게임 연결이므로 시스템 프록시를 타면 안 된다
            channel = grpc.insecure_channel(
                target, options=[("grpc.enable_http_proxy", 0)])
            try:
                stub = api_pb2_grpc.GameTelemetryServiceStub(channel)
                self._log_actions(stub, api_pb2, metadata)
                self._notify_connection(True)
                self.write({"type": "connected", "target": target,
                            "failures_before_connect": fail_count,
                            "failure_codes": fail_codes})
                fail_count = 0
                fail_codes = {}
                last_fail_code = object()
                print("[telemetry] 게임에 연결됨")
                retry = RETRY_MIN_S
                self._stream(stub, api_pb2, types_pb2, metadata)
                self.write({"type": "disconnected",
                            "note": "stream ended"})
            except Exception as e:  # grpc.RpcError 포함
                code = getattr(e, "code", None)
                code_name = None
                try:
                    code_name = code().name if callable(code) else None
                except Exception:
                    pass
                details = ""
                try:
                    details = e.details() if hasattr(e, "details") else str(e)
                except Exception:
                    details = str(e)
                fail_count += 1
                fail_codes[code_name or "UNKNOWN"] = \
                    fail_codes.get(code_name or "UNKNOWN", 0) + 1
                if code_name != last_fail_code:
                    last_fail_code = code_name
                    self.write({"type": "disconnected", "target": target,
                                "code": code_name,
                                "details": details[:300],
                                "note": "같은 코드 반복 실패는 접속 시 요약"})
                if code_name == "UNAUTHENTICATED":
                    # 잘못된 passphrase 반복 시 RESOURCE_EXHAUSTED 가 걸리므로 길게 쉰다
                    retry = RETRY_MAX_S
                    print("[telemetry] 인증 실패: passphrase 를 확인하세요. "
                          "config.json 을 고치면 자동 재시도합니다.")
            finally:
                self._notify_connection(False)
                try:
                    channel.close()
                except Exception:
                    pass
            self._stop.wait(retry)
            retry = min(RETRY_MAX_S, retry * 2)

    def _log_actions(self, stub, api_pb2, metadata):
        """연결 시 1회: 트리거 가능 액션 전체 목록 (랜딩 요청 등 존재 확인용)."""
        resp = stub.ListTriggerableActions(
            api_pb2.ListTriggerableActionsRequest(),
            metadata=metadata, timeout=5)
        actions = [{"action_name": _get(a, "action_name"),
                    "category": _get(a, "category"),
                    "holdable": _get(a, "holdable")}
                   for a in _get(resp, "actions") or []]
        self.write({"type": "actions", "count": len(actions),
                    "actions": actions})

    def _stream(self, stub, api_pb2, types_pb2, metadata):
        prev = None
        first = True
        first_vehicle = True
        last_heartbeat = time.monotonic()
        stream = stub.TelemetryStream(
            api_pb2.TelemetryStreamRequest(), metadata=metadata)
        for frame in stream:
            if self._stop.is_set():
                break
            self._frames += 1
            sequence = _get(_get(frame, "header"), "sequence")
            if first:
                first = False
                self.write({"type": "first_frame", "sequence": sequence,
                            "structure": frame_structure(frame)})
            for event in extract_events(frame, types_pb2):
                self.write({"type": "event", "event": event,
                            "sequence": sequence})
            cur = extract_state(frame, types_pb2)
            if first_vehicle and cur.get("vehicle_class_name"):
                first_vehicle = False
                self.write({"type": "first_vehicle_frame",
                            "sequence": sequence,
                            "vehicle_class_name":
                                cur.get("vehicle_class_name"),
                            "structure": frame_structure(frame)})
            if self.on_state is not None:
                try:
                    self.on_state(cur)
                except Exception:
                    pass  # 표시 서비스 오류가 로깅을 막으면 안 된다
            changed = diff_state(prev, cur)
            if changed:
                self.write({"type": "state", "sequence": sequence,
                            "changed": changed})
                # 임계값 미만 변화로 기준점이 밀리지 않게 기록된 값만 반영
                if prev is None:
                    prev = cur
                else:
                    merged = dict(prev)
                    merged.update(changed)
                    prev = merged
            now = time.monotonic()
            if now - last_heartbeat >= HEARTBEAT_S:
                last_heartbeat = now
                self.write({"type": "heartbeat", "frames": self._frames,
                            "connected": self._connected})

def start_telemetry_logging(cfg, log_dir, config_reloader=None,
                            on_state=None, on_connection=None):
    """앱 시작점에서 부르는 진입점. 어떤 경우에도 예외를 밖으로 던지지 않는다."""
    try:
        logger = TelemetryLogger(cfg, log_dir,
                                 config_reloader=config_reloader,
                                 on_state=on_state,
                                 on_connection=on_connection)
        logger.start()
        return logger
    except Exception as e:
        print(f"[telemetry] 로거 시작 실패 (앱은 정상 동작): {e}")
        return None
