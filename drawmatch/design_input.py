"""공통 설계 입력 JSON (잇츠한강 스타터 양식) → drawmatch 입력값.

양식 예:
    {"project": "IH-DEMO", "revision": "REV00", "type": "H_PILE_PC_WALL",
     "geometry": {"height_mm": 3000, "thickness_mm": 300, "pile_spacing_mm": 4000},
     "soil": {"spt_n": 10, "friction_angle_deg": null},
     "pile": {"section": "H-350x350x12x19", "embedment_mm": null},
     "concrete_strength_mpa": null, "rebar_strength_mpa": null, "code_edition": null}

규칙
- null(미확인)은 임의로 보완하지 않는다: 값을 None으로 넘겨 계산은 기본값으로 예비 수행하되 HOLD에 올린다.
- N값만으로 지반정수(φ 등)를 정하지 않는다 — friction_angle_deg가 null이면 N값이 있어도 HOLD.
- 형식이 쓰지 않는 항목은 버리지 않고 '미사용'으로 알린다.
"""
from __future__ import annotations

# 양식 type → drawmatch 형식
TYPE_MAP = {
    "H_PILE_PC_WALL": "vwall", "PC_VERTICAL_WALL": "vwall", "VWALL": "vwall",
    "L_WALL": "lwall", "PC_L_WALL": "lwall", "LWALL": "lwall",
    "COUNTERFORT_WALL": "cfwall", "PC_COUNTERFORT_WALL": "cfwall", "CFWALL": "cfwall",
    "U_FLUME": "uflume", "PC_BOX": "pcbox", "POLE_FOUNDATION": "cpole",
    "WALKWAY": "walkway", "PLATFORM": "platform",
}

# (경로, drawmatch 키, 환산) — 경로는 점으로 구분. mm → m 은 0.001
_MM = 0.001
COMMON_MAP = [
    ("concrete_strength_mpa", "fck", 1.0),
    ("rebar_strength_mpa", "fy", 1.0),
    ("soil.friction_angle_deg", "phi", 1.0),
    ("soil.cohesion_kpa", "c", 1.0),
    ("soil.unit_weight_kn_m3", "gamma", 1.0),
    ("surcharge_kpa", "q", 1.0),
    ("groundwater_m", "hw", 1.0),
    ("seismic_kh", "kh", 1.0),
]
KIND_MAP = {
    "vwall": [
        ("geometry.height_mm", "H", _MM), ("geometry.thickness_mm", "tp", _MM),
        ("geometry.pile_spacing_mm", "spacing", _MM), ("pile.section", "pile", None),
        ("pile.embedment_mm", "De", _MM), ("soil.spt_n", "N", 1.0),
    ],
    "lwall": [
        ("geometry.height_mm", "H", _MM), ("geometry.base_width_mm", "B", _MM),
        ("geometry.wall_top_mm", "t_top", _MM), ("geometry.wall_bottom_mm", "t_bot", _MM),
        ("geometry.base_thickness_mm", "D", _MM), ("geometry.toe_mm", "toe", _MM),
        ("geometry.unit_length_mm", "length", _MM), ("soil.bearing_kpa", "qa", 1.0),
    ],
    "cfwall": [
        ("geometry.height_mm", "H", _MM), ("geometry.base_width_mm", "B", _MM),
        ("geometry.thickness_mm", "t_wall", _MM), ("geometry.base_thickness_mm", "D", _MM),
        ("geometry.unit_length_mm", "length", _MM), ("geometry.counterfort_thickness_mm", "cf_t", _MM),
        ("geometry.counterfort_spacing_mm", "cf_s", _MM), ("soil.bearing_kpa", "qa", 1.0),
    ],
}
# 형식과 상관없이 정보로만 쓰는 항목 (미사용으로 보고하지 않음)
_INFO = {"project", "revision", "type", "code_edition", "rates_krw_kg", "density_kg_m3"}


def is_design_input(d) -> bool:
    return isinstance(d, dict) and "type" in d and ("geometry" in d or "soil" in d)


def _get(d: dict, path: str):
    cur = d
    for p in path.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return KeyError
        cur = cur[p]
    return cur


def _leaves(d: dict, prefix: str = ""):
    for k, v in d.items():
        p = f"{prefix}{k}"
        if isinstance(v, dict):
            yield from _leaves(v, p + ".")
        else:
            yield p, v


def from_design_input(d: dict) -> tuple[str, dict, dict]:
    """(형식, 입력값, 보고) — 입력값의 None은 run_project에서 HOLD로 처리된다."""
    t = str(d.get("type", "")).upper()
    if t not in TYPE_MAP:
        raise ValueError(f"알 수 없는 구조물 type: {d.get('type')!r} (지원: {', '.join(sorted(TYPE_MAP))})")
    kind = TYPE_MAP[t]
    params: dict = {}
    used: set = set()
    for path, key, f in KIND_MAP.get(kind, []) + COMMON_MAP:
        v = _get(d, path)
        if v is KeyError:
            continue
        used.add(path)
        params[key] = v if (v is None or f is None) else round(float(v) * f, 6)
    if d.get("density_kg_m3") is not None:        # 질량밀도 → 단위중량 kN/m³ (g = 9.80665)
        params["gamma_c"] = round(float(d["density_kg_m3"]) * 9.80665 / 1000, 2)
    params["project"] = " ".join(str(x) for x in (d.get("project"), d.get("revision")) if x) or "설계입력"

    hold = []
    if d.get("code_edition") in (None, ""):
        hold.append("적용 기준 판(code_edition) 미지정 — 기준 판·조항 확인 전 예비 계산")
    if "phi" in params and params["phi"] is None and _get(d, "soil.spt_n") not in (KeyError, None):
        hold.append("내부마찰각 미확인 — N값만으로 지반정수를 확정하지 않음 (지반조사 정수 필요)")
    if hold:
        params["_hold"] = hold
    unused = [p for p, _ in _leaves(d) if p not in used and p.split(".")[0] not in _INFO]
    null_keys = [k for k, v in params.items() if v is None]
    return kind, params, {"type": t, "kind": kind, "unused": unused, "null": null_keys, "hold": hold}
