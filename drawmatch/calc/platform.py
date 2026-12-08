"""저상홈·고상홈 승강장 기초 (PC L형 옹벽 + 헬리컬파일 보강) 구조계산.

승강장 연단벽을 L형 옹벽으로 보고(1~4항, lwall과 같은 계산), 승강장 군집하중을 상재하중으로 준다.
헬리컬파일을 쓰면 지지력·활동은 말뚝이 받는 것으로 바꾸고 5항에서 말뚝을 검토한다.
"""
from __future__ import annotations

from dataclasses import dataclass

from .common import CalcReport, validate_input
from .lwall import LWallInput, calc_lwall
from .piles import _helical_input_checks, helical_checks

PLATFORM_LABEL = {"low": "저상홈", "high": "고상홈"}


@dataclass
class PlatformInput(LWallInput):
    load_type: str = "rail"
    platform_type: str = "high"  # low | high
    H: float = 1.6
    t_top: float = 0.20
    t_bot: float = 0.25
    B: float = 1.2
    toe: float = 0.0
    D: float = 0.25
    q: float = 5.0               # 승강장 군집하중 kN/m²
    N: float = 6.0
    use_helical: bool = True
    hp_per_row: int = 1          # PC 1개당 열별 본수 (앞·뒤 2열)
    hp_edge: float = 0.25        # 저판 끝 ~ 말뚝 중심 m
    hp_shaft_d: float = 89.1
    hp_shaft_t: float = 6.5
    hp_fy: float = 355.0
    hp_helix: str = "250,300"
    hp_helix_spacing: float = 0.8
    hp_length: float = 5.0
    hp_head_depth: float = 0.5
    hp_disp_limit: float = 15.0
    hp_gwl_depth: float = 0.0

    @classmethod
    def from_dict(cls, d: dict) -> "PlatformInput":
        names = set(cls.__dataclass_fields__)
        out = {k: v for k, v in (d or {}).items() if k in names}
        if isinstance(out.get("use_helical"), str):
            out["use_helical"] = out["use_helical"].lower() in ("1", "true", "yes", "on", "사용")
        if "hp_per_row" in out:
            out["hp_per_row"] = int(float(out["hp_per_row"]))
        return cls(**out)


def calc_platform(inp: PlatformInput) -> dict:
    validate_input(inp, [
        (not inp.use_helical or inp.hp_edge < inp.B / 2, "말뚝 중심이 저판 폭 밖 (끝단~말뚝 중심 < B/2)"),
    ] + _helical_input_checks(inp))
    r = calc_lwall(inp)
    label = PLATFORM_LABEL.get(inp.platform_type, "승강장")
    r["kind"] = "platform"
    r["title"] = f"{label} 승강장 기초 구조계산서 — {inp.project}"
    rep = CalcReport("platform", r["title"])
    rep.sections = r["sections"]
    s1 = rep.sections[0]
    rep.item(s1, "승강장 형식", f"{label} (군집하중 q = {inp.q} kN/m²)")
    rep.item(s1, "헬리컬파일 보강", f"사용 (앞·뒤 2열 × {inp.hp_per_row}본 / PC 1개)" if inp.use_helical else "미사용")

    st = r["key_results"]["stability_normal"]
    if inp.use_helical:
        s3 = rep.sections[2]
        moved = [c for c in s3["checks"] if ("지지력" in c["name"] or "활동" in c["name"])]
        s3["checks"] = [c for c in s3["checks"] if c not in moved]
        for c in moved:
            rep.item(s3, c["name"] + " (참고)", c["value"], c["unit"], "헬리컬파일로 대체 — 5항 참조")
        s5 = rep.section("5", "헬리컬파일 검토")
        seg = inp.length
        m = max(inp.hp_per_row, 1)
        a = inp.B - 2 * inp.hp_edge
        V_seg = st["V"] * seg
        dP = V_seg * st["e"] / (m * a)
        P0 = V_seg / (2 * m)
        rep.item(s5, "PC 1개당 연직력 / 편심", f"{V_seg:.2f} kN / {st['e']:.3f} m")
        rep.item(s5, "말뚝 축력", f"V/n ± V·e/(m·a) = {P0:.2f} ± {abs(dP):.2f}", "kN", f"열간격 a = {a:.3f} m")
        helical_checks(rep, s5, inp, P0 + abs(dP), P0 - abs(dP), st["H"] * seg / (2 * m))
        r["extras"] = [{"key": "helical", "name": f"헬리컬파일 Φ{inp.hp_shaft_d}×{inp.hp_shaft_t}t L={inp.hp_length} m",
                        "unit": "본", "per_unit": 2 * m, "note": "PC 1개당"}]
    r["sections"] = rep.sections
    r["summary"] = rep.summary()
    g = r["geometry"]
    g["type"] = "platform"
    g["platform_type"] = inp.platform_type
    g["helical"] = ({"rows": 2, "edge": inp.hp_edge * 1000, "length": inp.hp_length * 1000,
                     "shaft_d": inp.hp_shaft_d, "helix": [float(x) for x in str(inp.hp_helix).split(",") if x],
                     "helix_spacing": inp.hp_helix_spacing * 1000} if inp.use_helical else None)
    return r
