"""텔레메트리 최신 상태 서비스 (1단계: 표시 전용).

telemetry_log.TelemetryLogger 가 프레임마다 추출한 상태 dict 를 받아
태블릿 덱이 폴링할 스냅샷으로 유지한다. 버튼 실행은 하지 않는다.

- 함선 리졸버: class_name -> 패널 이미지 slug (ship_images.json 매핑표).
  매칭 실패 시 이미지를 추측하지 않고 None 을 반환한다. 호출자는
  unknown class_name 을 로그에 남겨 매핑표 추가 근거로 쓴다.
- 탭 자동 전환 규칙 (2026-12-29 사용자 결정):
  COMBAT/MISSILE -> 조종·착륙(ship), MINING/SALVAGE -> 채굴(mining),
  SCANNING/기타/없음 -> 유지. vehicle 정보가 없을 때는 전환하지 않는다
  (착석 직후 MINING 과도값 무시). 수동 탭 터치는 덱 쪽에서 다음
  모드 변경 전까지 자동 전환을 억제한다.
- passphrase 는 이 모듈에 들어오지 않는다. 태블릿에는 파생 상태만 간다.
"""
import json
import os
import re
import threading
import time

# class_name 앞자리 제조사 코드 (이미지 slug 에는 보통 없음)
MANUFACTURER_CODES = {
    "rsi", "misc", "aegs", "anvl", "crus", "drak", "orig", "argo",
    "banu", "espr", "grin", "krig", "mrai", "tumb", "cnou",
    "consolidated", "gatac", "mira", "aopo", "xian",
}

_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}

# operator_mode(짧은 이름) -> 덱 페이지 id. 없는 모드는 전환 없음(유지).
MODE_TO_PAGE = {
    "COMBAT": "ship",
    "MISSILE": "ship",
    "FLIGHT": "ship",
    "QUANTUM_NAVIGATION": "ship",
    "REFUEL": "ship",
    "TURRET": "ship",
    "MINING": "mining",
    "SALVAGE": "mining",
    # SCANNING 은 1~4초 짧은 전환이라 현재 탭 유지 (로그 분석 결론)
}


def short_mode(operator_mode):
    """'ACTOR_OPERATOR_MODE_MINING' -> 'MINING'. 없으면 None."""
    if not operator_mode or not isinstance(operator_mode, str):
        return None
    prefix = "ACTOR_OPERATOR_MODE_"
    name = operator_mode[len(prefix):] if operator_mode.startswith(prefix) \
        else operator_mode
    return name or None


def suggested_page(operator_mode, vehicle_class_name):
    """자동 전환 대상 페이지 id 또는 None(유지).

    vehicle 정보가 채워지기 전(도보/착석 과도 상태)에는 전환하지 않는다.
    """
    if not vehicle_class_name:
        return None
    return MODE_TO_PAGE.get(short_mode(operator_mode))


def strip_instance_id(name):
    """무기/좌석 이름 끝의 인스턴스 ID 숫자 접미사를 뗀다.

    예: 'BEHR_LaserCannon_S3_1056244686365' -> 'BEHR_LaserCannon_S3'
        'CF-227 Badger' -> 그대로
    """
    if not name or not isinstance(name, str):
        return name
    return re.sub(r"_\d{6,}$", "", name)


def _tokens(text):
    return [t for t in re.split(r"[^0-9a-z]+", str(text).lower()) if t]


def _merge_mk(tokens):
    """['mk','ii'] -> ['mk2'] 처럼 Mk 표기를 하나로 합친다."""
    out = []
    i = 0
    while i < len(tokens):
        if tokens[i] == "mk" and i + 1 < len(tokens) \
                and tokens[i + 1] in _ROMAN:
            out.append("mk" + _ROMAN[tokens[i + 1]])
            i += 2
        else:
            out.append(tokens[i])
            i += 1
    return out


class ShipResolver:
    """class_name -> 이미지 slug. 매핑표(ship_images.json) 기반, 추측 금지."""

    def __init__(self, data):
        data = data or {}
        self.slugs = set(data.get("slugs") or [])
        self.overrides = dict(data.get("class_overrides") or {})
        # slug 토큰 집합/병합 문자열 색인. class_name 토큰 순서가
        # slug 와 반대인 경우(ANVL_Lightning_F8C)나 토큰이 붙은 경우
        # (XIAN_KhartuAl)를 정확 일치로만 잡는다 (부분 일치는 추측이라 금지).
        self._slug_sets = {}
        self._slug_joined = {}
        for slug in self.slugs:
            toks = _merge_mk(_tokens(slug))
            if toks:
                self._slug_sets.setdefault(frozenset(toks), set()).add(slug)
                self._slug_joined.setdefault("".join(toks), set()).add(slug)
        # 변형 표시명 -> slug. 토큰 집합으로 색인해 순서 차이를 흡수한다.
        self._variant_sets = {}
        for display, slug in (data.get("variants") or {}).items():
            key = frozenset(_merge_mk(_tokens(display)))
            if key:
                self._variant_sets.setdefault(key, set()).add(slug)

    @classmethod
    def from_file(cls, path):
        try:
            with open(path, encoding="utf-8") as f:
                return cls(json.load(f))
        except Exception:
            return cls({})

    def resolve(self, class_name, vehicle_name=None):
        if class_name and class_name in self.overrides:
            slug = self.overrides[class_name]
            return slug if slug in self.slugs else None
        if not class_name:
            # 표시명이 영문 변형명과 정확히 맞을 때만 (로컬라이즈명은 안 맞음)
            if vehicle_name:
                key = frozenset(_merge_mk(_tokens(vehicle_name)))
                slugs = self._variant_sets.get(key)
                if slugs and len(slugs) == 1:
                    return next(iter(slugs))
            return None
        tokens = _merge_mk(_tokens(class_name))
        if not tokens:
            return None
        stripped = tokens[1:] if tokens[0] in MANUFACTURER_CODES else tokens
        # 1) slug 접두 일치 (변형 접미사를 하나씩 떼며). 제조사 포함형도 시도
        #    (예: ORIG_M60 -> origin-m60).
        cand_lists = [stripped, tokens]
        if tokens[0] == "orig":
            cand_lists.append(["origin"] + tokens[1:])
        for cand_tokens in cand_lists:
            for end in range(len(cand_tokens), 0, -1):
                cand = "-".join(cand_tokens[:end])
                if cand in self.slugs:
                    return cand
        # 1b) 순서 무관 정확 일치: 토큰 집합이 slug 와 같거나
        #     (Lightning_F8C), 병합 문자열이 같을 때 (KhartuAl).
        #     접미사가 붙은 경우는 아래 표시명 부분집합이 잡는다.
        for cand_tokens in cand_lists:
            for index, key in ((self._slug_sets, frozenset(cand_tokens)),
                               (self._slug_joined, "".join(cand_tokens))):
                slugs = index.get(key)
                if slugs and len(slugs) == 1:
                    return next(iter(slugs))
        # 2) 표시명(기본형+변형) 토큰 집합이 class 토큰의 부분집합인
        #    가장 긴 매칭.
        #    같은 길이로 서로 다른 slug 가 겹치면 추측하지 않고 None.
        token_set = set(stripped)
        best_len = 0
        best_slugs = set()
        for key, slugs in self._variant_sets.items():
            if key and key <= token_set:
                if len(key) > best_len:
                    best_len = len(key)
                    best_slugs = set(slugs)
                elif len(key) == best_len:
                    best_slugs |= slugs
        if best_len and len(best_slugs) == 1:
            return next(iter(best_slugs))
        return None


def _changed_enough(old, new):
    """스냅샷 버전 bump 판단. 실드/게이지 미세 변화는 묶는다."""
    if old is None:
        return True
    for key, value in new.items():
        prev = old.get(key)
        if isinstance(value, float) and isinstance(prev, float):
            if abs(value - prev) >= 0.005:
                return True
        elif key == "shield_faces" and isinstance(value, list) \
                and isinstance(prev, list) and len(value) == len(prev):
            if any(isinstance(a, float) and isinstance(b, float)
                   and abs(a - b) >= 0.005 for a, b in zip(value, prev)):
                return True
        elif prev != value:
            return True
    return False


class TelemetryStateService:
    """최신 텔레메트리 스냅샷 보관소 (스레드 안전).

    로거 스레드가 update() 로 넣고, FastAPI 핸들러가 snapshot() 으로 읽는다.
    unknown class_name 은 on_unknown_ship 콜백으로 한 번씩만 알린다.
    """

    def __init__(self, resolver=None, on_unknown_ship=None):
        self.resolver = resolver or ShipResolver({})
        self.on_unknown_ship = on_unknown_ship
        self._lock = threading.Lock()
        self._state = {}
        self._connected = False
        self._version = 0
        self._updated_at = None
        self._unknown_seen = set()
        self._slug_cache = {}

    def set_connected(self, connected):
        with self._lock:
            if self._connected != bool(connected):
                self._connected = bool(connected)
                self._version += 1
                self._updated_at = time.time()
                if not connected:
                    # 끊기면 낡은 함선 상태를 현재인 것처럼 보이지 않게 비운다.
                    self._state = {}

    def _slug_for(self, class_name, vehicle_name):
        if class_name in self._slug_cache:
            slug = self._slug_cache[class_name]
        else:
            slug = self.resolver.resolve(class_name, vehicle_name)
            self._slug_cache[class_name] = slug
        # unknown 기록: 콜백이 늦게 붙어도(로거 시작 후 할당) 다음
        # 업데이트에서 한 번은 남긴다.
        if slug is None and class_name \
                and class_name not in self._unknown_seen \
                and self.on_unknown_ship is not None:
            self._unknown_seen.add(class_name)
            try:
                self.on_unknown_ship(class_name, vehicle_name)
            except Exception:
                pass
        return slug

    def update(self, state):
        """extract_state() 결과 dict 를 최신 상태로 반영한다."""
        if not isinstance(state, dict):
            return
        derived = dict(state)
        class_name = derived.get("vehicle_class_name")
        derived["ship_slug"] = self._slug_for(
            class_name, derived.get("vehicle_name")) if class_name else None
        derived["mode"] = short_mode(derived.get("operator_mode"))
        derived["suggested_page"] = suggested_page(
            derived.get("operator_mode"), class_name)
        if derived.get("weapons"):
            derived["weapons"] = [
                dict(w, display_name=strip_instance_id(w.get("name")))
                for w in derived["weapons"]]
        if derived.get("seat_name"):
            derived["seat_display"] = strip_instance_id(derived["seat_name"])
        with self._lock:
            self._connected = True
            if _changed_enough(self._state, derived):
                self._state = derived
                self._version += 1
                self._updated_at = time.time()
            else:
                # 버전은 안 올리되 최신값은 유지 (게이지 미세 변화)
                self._state = derived

    def snapshot(self):
        with self._lock:
            return {
                "ok": True,
                "connected": self._connected,
                "version": self._version,
                "updated_at": self._updated_at,
                "state": dict(self._state),
            }


def load_resolver(bundle_dir):
    return ShipResolver.from_file(os.path.join(bundle_dir, "ship_images.json"))
