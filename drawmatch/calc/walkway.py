"""안전점검로 (PC 캔틸레버 슬래브 + 앵커 고정) 구조계산 — 1.설계조건 2.하중 3.안정(앵커) 4.단면.

구조물 벽면에 앵커볼트로 고정한 PC 캔틸레버 점검로. 군집하중, 난간 수평하중, 자중을 고려한다.
앵커 허용인장·전단력은 제품 시험성적(제조사 값)을 입력받는다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .common import validate_input, LOAD_FACTORS, REBAR, CalcReport, design_flexure

SITE_DEPENDENT = {
    "q_crowd": "군집하중", "Ta": "앵커 허용인장력 (제품)", "Va": "앵커 허용전단력 (제품)",
}


@dataclass
class WalkwayInput:
    project: str = "샘플 프로젝트"
    load_type: str = "rail"
    Lc: float = 0.9              # 캔틸레버 길이 (벽면~끝) m
    t_root: float = 0.20         # 고정단 두께 m
    t_tip: float = 0.15          # 끝단 두께 m
    back_h: float = 0.40         # 벽 부착판(배면 리브) 높이 m
    back_t: float = 0.20         # 부착판 두께 m
    length: float = 2.0          # PC 1개 길이 m
    fck: float = 35.0
    fy: float = 400.0
    gamma_c: float = 25.0
    w_finish: float = 0.5        # 마감/그레이팅 kN/m²
    q_crowd: float = 3.5         # 군집하중 kN/m²
    rail_h: float = 1.0          # 난간 수평하중 kN/m
    rail_height: float = 1.1     # 난간 높이 m
    defl_ratio: float = 300.0    # 처짐 한계 L/값
    # 앵커 (PC 1개당)
    n_anchor: int = 4            # 상·하 2열 합계
    anchor_z: float = 0.25       # 상·하열 간격 (팔길이) m
    Ta: float = 20.0             # kN/본 (제품값)
    Va: float = 15.0             # kN/본 (제품값)
    cover_soil: float = 40.0
    cover_exposed: float = 40.0
    main_bar: str = "D13"
    main_spacing: float = 200.0
    dist_bar: str = "D10"
    dist_spacing: float = 200.0
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "WalkwayInput":
        names = set(cls.__dataclass_fields__)
        out = {k: v for k, v in (d or {}).items() if k in names}
        if "n_anchor" in out:
            out["n_anchor"] = int(float(out["n_anchor"]))
        return cls(**out)


def calc_walkway(inp: WalkwayInput) -> dict:
    validate_input(inp, [
        (inp.t_tip <= inp.t_root, "끝단 두께는 고정단 두께 이하"),
        (inp.t_root < inp.back_h, "고정단 두께는 부착판 높이보다 작아야 함"),
        (inp.anchor_z <= inp.back_h - 0.13, "앵커 상하 간격은 부착판 높이 - 0.13 m 이하"),
        (inp.n_anchor >= 2, "앵커는 2본 이상 (상·하 2열)"),
    ])
    rep = CalcReport("walkway", f"안전점검로 구조계산서 — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]
    it = rep.item
    gc = inp.gamma_c
    L = inp.Lc

    s1 = rep.section("1", "설계조건")
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 14 20 (콘크리트), KDS 24 12 (군집하중), KDS 14 20 54 (앵커)")
    it(s1, "캔틸레버 길이 / 두께(고정단·끝단)", f"{L} m / {inp.t_root} · {inp.t_tip} m")
    it(s1, "군집하중 / 마감하중", f"{inp.q_crowd} / {inp.w_finish}", "kN/m²")
    it(s1, "난간 수평하중 / 높이", f"{inp.rail_h} kN/m / {inp.rail_height} m")
    it(s1, "앵커 (PC 1개당)", f"{inp.n_anchor}본, 상하 간격 {inp.anchor_z} m, Ta={inp.Ta} kN, Va={inp.Va} kN")

    s2 = rep.section("2", "하중 산정 (폭 1 m)")
    w_self_root, w_self_tip = gc * inp.t_root, gc * inp.t_tip
    # 사다리꼴 자중의 고정단 모멘트/전단
    V_D = (w_self_root + w_self_tip) / 2 * L
    M_D = (w_self_root * L ** 2 / 2) - (w_self_root - w_self_tip) * L ** 2 / 3
    V_F, M_F = inp.w_finish * L, inp.w_finish * L ** 2 / 2
    V_L, M_L = inp.q_crowd * L, inp.q_crowd * L ** 2 / 2
    M_R = inp.rail_h * (inp.rail_height + inp.t_tip)
    it(s2, "자중 V / M", f"{V_D:.3f} kN / {M_D:.3f} kN·m", "", "사다리꼴 단면")
    it(s2, "마감 V / M", f"{V_F:.3f} / {M_F:.3f}")
    it(s2, "군집하중 V / M", f"{V_L:.3f} / {M_L:.3f}", "", "qL, qL²/2")
    it(s2, "난간 수평하중 M", M_R, "kN·m", "H × (난간높이 + 끝단두께)")
    Mu = lf["D"] * (M_D + M_F) + lf["LS"] * (M_L + M_R)
    Vu = lf["D"] * (V_D + V_F) + lf["LS"] * V_L
    Ms = M_D + M_F + M_L + M_R
    Vs = V_D + V_F + V_L
    it(s2, "계수 Mu / Vu (고정단)", f"{Mu:.3f} / {Vu:.3f}", "kN·m/m, kN/m")

    s3 = rep.section("3", "안정 검토 (앵커 — 사용하중)")
    seg = inp.length
    n_top = max(inp.n_anchor // 2, 1)
    T = Ms * seg / inp.anchor_z / n_top
    Vb = (Vs * seg + inp.rail_h * seg) / inp.n_anchor
    it(s3, "PC 1개 모멘트 / 전단", f"{Ms * seg:.3f} kN·m / {Vs * seg:.3f} kN")
    rep.check(s3, "앵커 인장 T ≤ Ta", T, inp.Ta, "<=", "kN/본", "M·L / z / n상열", "제품 시험성적")
    rep.check(s3, "앵커 전단 V ≤ Va", Vb, inp.Va, "<=", "kN/본", "(V·L + 난간)/n", "제품 시험성적")
    inter = (T / inp.Ta) ** (5 / 3) + (Vb / inp.Va) ** (5 / 3)
    rep.check(s3, "인장·전단 상호작용", inter, 1.0, "<=", "", "(T/Ta)^5/3 + (V/Va)^5/3", "KDS 14 20 54")

    s4 = rep.section("4", "단면 검토")
    slab = design_flexure(s4, rep, "고정단(상면)", Mu, Vu, inp.t_root, inp.fck, inp.fy, inp.cover_exposed,
                          inp.main_bar, inp.main_spacing, ms=Ms)
    E = 8500 * (inp.fck + 4) ** (1 / 3) * 1000
    I_e = 0.5 * 1.0 * ((inp.t_root + inp.t_tip) / 2) ** 3 / 12
    w = w_self_root + inp.w_finish + inp.q_crowd
    defl = w * L ** 4 / (8 * E * I_e) * 1000
    rep.check(s4, f"끝단 처짐 ≤ L/{inp.defl_ratio:.0f}", defl, L * 1000 / inp.defl_ratio, "<=", "mm",
              "wL⁴/(8EIe), Ie=0.5Ig", "KDS 14 20 30")
    as_dist = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[배력철근] {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근(양면 합)",
              as_dist * 2, 0.0018 * 400 / inp.fy * 1000 * inp.t_root * 1000, ">=", "mm²/m",
              "0.0018×400/fy×b×h", "KDS 14 20 50 4.6")

    rep.geometry = {"type": "walkway", "Lc": L * 1000, "t_root": inp.t_root * 1000, "t_tip": inp.t_tip * 1000,
                    "back_h": inp.back_h * 1000, "back_t": inp.back_t * 1000, "anchor_z": inp.anchor_z * 1000,
                    "rail_height": inp.rail_height * 1000, "length": inp.length * 1000,
                    "B": (L + inp.back_t) * 1000, "H": inp.back_h * 1000}
    rep.rebar = {"cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
                 "main": {"bar": inp.main_bar, "spacing": inp.main_spacing},
                 "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing}}
    rep.extras = [{"key": "anchor", "name": "앵커볼트 (제품 규격)", "unit": "본", "per_unit": inp.n_anchor,
                   "note": "PC 1개당"},
                  {"key": "railing", "name": f"난간 (H={inp.rail_height} m)", "unit": "m", "per_unit": inp.length,
                   "note": "PC 1개당"}]
    out = rep.to_dict()
    out["key_results"] = {"slab": slab, "anchor_T": T, "anchor_V": Vb, "interaction": inter, "defl": defl}
    return out
