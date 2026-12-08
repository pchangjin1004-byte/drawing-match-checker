"""U형 수로 (PC) 구조계산 — 1.설계조건 2.하중 3.안정검토 4.단면검토.

측벽은 저판에 고정된 캔틸레버, 정지토압(K0) 작용. 저판은 측벽 하단 모멘트를 받는 보.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .common import (validate_input, GAMMA_W, LOAD_FACTORS, REBAR, CalcReport, design_flexure, k0_jaky,
                     lateral_pressure)

SITE_DEPENDENT = {
    "gamma": "뒷채움 단위중량 γ", "phi": "뒷채움 내부마찰각 φ", "qa": "기초지반 허용지지력 qa",
    "q": "상재하중 q", "hw": "지하수위",
}


@dataclass
class UFlumeInput:
    project: str = "샘플 프로젝트"
    load_type: str = "road"
    W_in: float = 1.2        # 내폭 m
    Hw: float = 1.2          # 내측 높이 m
    tw: float = 0.15         # 측벽 두께 m
    tb: float = 0.18         # 저판 두께 m
    length: float = 2.0      # PC 1개 길이 m
    fck: float = 35.0
    fy: float = 400.0
    gamma_c: float = 25.0
    gamma: float = 19.0
    gamma_sat: float = 20.0
    phi: float = 30.0
    qa: float = 150.0
    q: float = 10.0
    hw: float = 0.0          # 저판 하면 위 지하수위 m
    cover_soil: float = 50.0
    cover_exposed: float = 40.0
    wall_bar: str = "D13"
    wall_spacing: float = 200.0
    slab_bar: str = "D13"
    slab_spacing: float = 200.0
    slab_top_bar: str = "D13"
    slab_top_spacing: float = 200.0
    dist_bar: str = "D10"
    dist_spacing: float = 250.0
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "UFlumeInput":
        names = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def calc_uflume(inp: UFlumeInput) -> dict:
    validate_input(inp)
    rep = CalcReport("uflume", f"U형 수로 구조계산서 — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    B = inp.W_in + 2 * inp.tw
    H = inp.Hw + inp.tb
    gc = inp.gamma_c
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]
    it = rep.item

    s1 = rep.section("1", "설계조건")
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 14 20 (콘크리트), KDS 11 50 (기초)")
    it(s1, "내폭 × 내측높이", f"{inp.W_in:.3f} × {inp.Hw:.3f}", "m")
    it(s1, "외폭 B / 전체높이 H", f"{B:.3f} / {H:.3f}", "m")
    it(s1, "측벽 / 저판 두께", f"{inp.tw:.3f} / {inp.tb:.3f}", "m")
    it(s1, "콘크리트 fck / 철근 fy", f"{inp.fck:.0f} / {inp.fy:.0f}", "MPa")
    it(s1, "뒷채움 γ / φ", f"{inp.gamma} / {inp.phi}", "kN/m³, °")
    it(s1, "상재하중 q / 지하수위", f"{inp.q} / {inp.hw}", "kN/m², m")

    s2 = rep.section("2", "하중 산정")
    k0 = k0_jaky(inp.phi)
    it(s2, "정지토압계수 K0", k0, "", "1 - sinφ (Jaky)")
    W_wall = gc * inp.tw * inp.Hw
    W_slab = gc * B * inp.tb
    W_total = 2 * W_wall + W_slab
    it(s2, "측벽 자중 (1개)", W_wall, "kN/m")
    it(s2, "저판 자중", W_slab, "kN/m")
    it(s2, "구조물 자중 합계", W_total, "kN/m")
    hw_wall = min(max(inp.hw - inp.tb, 0.0), inp.Hw)
    lp = lateral_pressure(inp.Hw, inp.gamma, k0, 0.0, inp.q, hw_wall, inp.gamma_sat)
    it(s2, "측벽 토압 P", lp["P_soil"], "kN/m", f"y={lp['y_soil']:.3f} m")
    it(s2, "측벽 상재 토압 Pq", lp["P_q"], "kN/m")
    it(s2, "측벽 수압 Pw", lp["P_w"], "kN/m")
    U = GAMMA_W * inp.hw * B
    it(s2, "양압력 U", U, "kN/m", "γw·hw·B")
    W_water = GAMMA_W * inp.W_in * inp.Hw
    it(s2, "내부 만수 시 물 무게", W_water, "kN/m")

    s3 = rep.section("3", "안정 검토")
    if inp.hw > 0:
        rep.check(s3, "부상 안전율 (공수 시)", W_total / U, 1.2, ">=", "", "ΣW / U", "KDS 11 50")
    else:
        it(s3, "부상 검토", "지하수위 없음 — 생략")
    q_bear = (W_total + W_water) / B + inp.q
    rep.check(s3, "지반반력 (만수 + 상재)", q_bear, inp.qa, "<=", "kN/m²", "(ΣW+Ww)/B + q", "KDS 11 50")

    s4 = rep.section("4", "단면 검토")
    Mu_w = lf["EH"] * lp["P_soil"] * lp["y_soil"] + lf["LS"] * lp["P_q"] * lp["y_q"] + lf["WA"] * lp["P_w"] * lp["y_w"]
    Vu_w = lf["EH"] * lp["P_soil"] + lf["LS"] * lp["P_q"] + lf["WA"] * lp["P_w"]
    Ms_w = lp["P_soil"] * lp["y_soil"] + lp["P_q"] * lp["y_q"] + lp["P_w"] * lp["y_w"]
    wall = design_flexure(s4, rep, "측벽 하단(외측)", Mu_w, Vu_w, inp.tw, inp.fck, inp.fy,
                          inp.cover_soil, inp.wall_bar, inp.wall_spacing, ms=Ms_w)
    span = inp.W_in + inp.tw
    w_up = (lf["D"] * 2 * W_wall + lf["WA"] * U) / B
    M_mid = max(w_up * span ** 2 / 8 - Mu_w, 0.0)
    V_slab = w_up * span / 2
    it(s4, "저판 순상향 계수하중 w", w_up, "kN/m²", "(γD·2Ww + γWA·U)/B")
    w_up_s = (2 * W_wall + U) / B
    M_mid_s = max(w_up_s * span ** 2 / 8 - Ms_w, 0.0)
    slab_c = design_flexure(s4, rep, "저판 우각부(하면)", Mu_w, V_slab, inp.tb, inp.fck, inp.fy,
                            inp.cover_soil, inp.slab_bar, inp.slab_spacing, ms=Ms_w)
    slab_m = design_flexure(s4, rep, "저판 중앙(상면)", M_mid, 0.0, inp.tb, inp.fck, inp.fy,
                            inp.cover_exposed, inp.slab_top_bar, inp.slab_top_spacing, ms=M_mid_s)
    as_dist = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[배력철근] {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근(양면 합)",
              as_dist * 2, 0.0018 * 400 / inp.fy * 1000 * inp.tb * 1000, ">=", "mm²/m",
              "0.0018×400/fy×b×h", "KDS 14 20 50 4.6")

    rep.geometry = {"type": "uflume", "W_in": inp.W_in * 1000, "Hw": inp.Hw * 1000,
                    "tw": inp.tw * 1000, "tb": inp.tb * 1000, "B": B * 1000, "H": H * 1000,
                    "length": inp.length * 1000}
    rep.rebar = {
        "cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
        "wall": {"bar": inp.wall_bar, "spacing": inp.wall_spacing},
        "slab": {"bar": inp.slab_bar, "spacing": inp.slab_spacing},
        "slab_top": {"bar": inp.slab_top_bar, "spacing": inp.slab_top_spacing},
        "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing},
    }
    out = rep.to_dict()
    out["key_results"] = {"wall": wall, "slab_corner": slab_c, "slab_mid": slab_m}
    return out
