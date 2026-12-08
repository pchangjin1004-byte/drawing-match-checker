"""직벽식 옹벽 (H-PILE + PC 벽판) 구조계산 — 1.설계조건 2.하중 3.안정(말뚝 수평) 4.단면(벽판·말뚝).

H-PILE은 전면 지반에 근입된 캔틸레버 말뚝(Chang 방법, 두부 자유), PC 벽판은 말뚝 사이를 수평 단순보로 받친다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .common import validate_input, LOAD_FACTORS, REBAR, CalcReport, design_flexure, ka_rankine, lateral_pressure
from .piles import E_STEEL, H_PILES, chang_free_head, kh_from_n

SITE_DEPENDENT = {
    "gamma": "배면토 단위중량 γ", "phi": "배면토 내부마찰각 φ", "c": "배면토 점착력 c",
    "q": "상재하중 q", "N": "전면 지반 N값", "De": "H-PILE 근입깊이", "disp_limit": "허용 두부변위",
}


@dataclass
class VWallInput:
    project: str = "샘플 프로젝트"
    load_type: str = "rail"
    H: float = 3.0               # 노출 높이 (전면 지반 ~ 벽 상단) m
    De: float = 6.0              # H-PILE 근입깊이 (전면 지반 아래) m
    tp: float = 0.20             # PC 벽판 두께 m
    panel_embed: float = 0.3     # 벽판 근입 m
    spacing: float = 2.0         # H-PILE 간격 = 벽판 1개 길이 m
    pile: str = "H-300x300x10x15"
    fa_steel: float = 160.0      # 강재 허용휨응력 MPa (SS275 평상시)
    fck: float = 35.0
    fy: float = 400.0
    gamma_c: float = 25.0
    gamma: float = 19.0
    gamma_sat: float = 20.0
    phi: float = 30.0
    c: float = 0.0
    q: float = 10.0
    hw: float = 0.0
    N: float = 10.0
    disp_limit: float = 25.0     # mm
    cover_soil: float = 40.0
    cover_exposed: float = 40.0
    panel_bar: str = "D13"       # 벽판 수평 주철근 (말뚝 사이 경간 방향)
    panel_spacing: float = 150.0
    dist_bar: str = "D10"
    dist_spacing: float = 250.0
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "VWallInput":
        names = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def calc_vwall(inp: VWallInput) -> dict:
    validate_input(inp, [
        (inp.panel_embed < inp.De, "벽판 근입은 H-PILE 근입깊이보다 작아야 함"),
        (inp.pile in H_PILES, f"H-PILE 규격 '{inp.pile}' 없음 ({', '.join(H_PILES)})"),
        (inp.spacing * 1000 > H_PILES.get(inp.pile, (0,) * 6)[5], "H-PILE 간격이 플랜지 폭보다 작음"),
    ])
    rep = CalcReport("vwall", f"직벽식 옹벽 구조계산서 — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]
    if inp.pile not in H_PILES:
        raise ValueError(f"H-PILE 규격 없음: {inp.pile}")
    A, Ix, Zx, wkg, hd, bf = H_PILES[inp.pile]
    EI = E_STEEL * Ix * 1e-8
    it = rep.item

    s1 = rep.section("1", "설계조건")
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 11 80 (옹벽), KDS 11 50 (기초), KDS 14 31 (강구조), KDS 14 20 (콘크리트)")
    it(s1, "노출 높이 H / 근입깊이 De", f"{inp.H:.3f} / {inp.De:.3f}", "m")
    it(s1, "H-PILE 규격 / 간격", f"{inp.pile} @ {inp.spacing:.2f} m")
    it(s1, "H-PILE 단면 A / Ix / Zx", f"{A} cm² / {Ix} cm⁴ / {Zx} cm³")
    it(s1, "PC 벽판 두께", inp.tp, "m")
    it(s1, "배면토 γ / φ / c", f"{inp.gamma} / {inp.phi} / {inp.c}", "kN/m³, °, kPa")
    it(s1, "상재하중 q / 전면지반 N", f"{inp.q} / {inp.N}")
    it(s1, "허용 두부변위", inp.disp_limit, "mm")

    s2 = rep.section("2", "하중 산정")
    ka = ka_rankine(inp.phi)
    lp = lateral_pressure(inp.H, inp.gamma, ka, inp.c, inp.q, inp.hw, inp.gamma_sat)
    it(s2, "주동토압계수 Ka", ka, "", "(1-sinφ)/(1+sinφ)")
    it(s2, "토압 (폭 1 m)", lp["P_soil"], "kN/m", f"y={lp['y_soil']:.3f} m")
    it(s2, "상재 토압 (폭 1 m)", lp["P_q"], "kN/m", f"y={lp['y_q']:.3f} m")
    it(s2, "수압 (폭 1 m)", lp["P_w"], "kN/m")
    P1 = lp["P_soil"] + lp["P_q"] + lp["P_w"]
    M1 = lp["P_soil"] * lp["y_soil"] + lp["P_q"] * lp["y_q"] + lp["P_w"] * lp["y_w"]
    Hp = P1 * inp.spacing
    h_arm = M1 / P1
    it(s2, "말뚝 1본 수평력 H (사용하중)", Hp, "kN", "ΣP × 간격")
    it(s2, "작용높이 h (지표면 위)", h_arm, "m", "ΣM/ΣP")

    s3 = rep.section("3", "안정 검토 (H-PILE 수평거동)")
    kh, beta = kh_from_n(inp.N, bf / 1000, EI)
    ch = chang_free_head(Hp, h_arm, EI, beta)
    it(s3, "수평지반반력계수 kh", kh, "kN/m³", "E0=2800N, kh0=E0/0.3, kh=kh0(B_H/0.3)^-3/4", "KDS 11 50")
    it(s3, "특성치 β", beta, "1/m", "(kh·B/4EI)^¼")
    it(s3, "최대 휨모멘트 Mmax / 발생깊이", f"{ch['Mmax']:.2f} kN·m / {ch['depth_Mmax']:.2f} m", "", "Chang 방법")
    rep.check(s3, "근입 βDe ≥ 3 (반무한장)", beta * inp.De, 3.0, ">=", "", "β·De", "KDS 11 50")
    rep.check(s3, "두부 변위 δ ≤ δa", ch["d_top"] * 1000, inp.disp_limit, "<=", "mm",
              "H/(3EIβ³)·((1+βh)³+½)", "KDS 11 50")
    sigma = ch["Mmax"] * 1e3 / Zx  # kN·m → MPa (Zx cm³)
    rep.check(s3, "H-PILE 휨응력 σ ≤ fa", sigma, inp.fa_steel, "<=", "MPa", "Mmax/Zx", "KDS 14 31")

    s4 = rep.section("4", "단면 검토 (PC 벽판)")
    z_bot = inp.H
    p_bot_s = ka * inp.gamma * z_bot + ka * inp.q
    p_bot_u = lf["EH"] * ka * inp.gamma * z_bot + lf["LS"] * ka * inp.q
    span = inp.spacing - bf / 1000 / 2
    it(s4, "벽판 하단 토압 (사용 / 계수)", f"{p_bot_s:.2f} / {p_bot_u:.2f}", "kN/m²")
    it(s4, "벽판 경간 (말뚝 플랜지 지지)", span, "m", "간격 - 플랜지폭/2")
    Mu = p_bot_u * span ** 2 / 8
    Ms = p_bot_s * span ** 2 / 8
    Vu = p_bot_u * span / 2
    panel = design_flexure(s4, rep, "벽판 경간중앙(전면)", Mu, Vu, inp.tp, inp.fck, inp.fy, inp.cover_exposed,
                           inp.panel_bar, inp.panel_spacing, ms=Ms)
    as_dist = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[배력철근] {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근(양면 합)",
              as_dist * 2, 0.0018 * 400 / inp.fy * 1000 * inp.tp * 1000, ">=", "mm²/m",
              "0.0018×400/fy×b×h", "KDS 14 20 50 4.6")

    rep.geometry = {"type": "vwall", "H": inp.H * 1000, "De": inp.De * 1000, "tp": inp.tp * 1000,
                    "panel_embed": inp.panel_embed * 1000, "pile_d": hd, "pile_b": bf, "pile": inp.pile,
                    "spacing": inp.spacing * 1000, "length": inp.spacing * 1000,
                    "B": inp.tp * 1000 + hd, "Htot": (inp.H + inp.De) * 1000}
    rep.rebar = {"cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
                 "panel": {"bar": inp.panel_bar, "spacing": inp.panel_spacing},
                 "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing}}
    rep.extras = [{"key": "hpile", "name": f"H-PILE {inp.pile} (L={inp.H + inp.De:.1f} m)", "unit": "ton",
                   "per_unit": wkg * (inp.H + inp.De) / 1000, "note": "벽판 1개당 1본"}]
    out = rep.to_dict()
    out["key_results"] = {"chang": ch, "kh": kh, "beta": beta, "panel": panel, "sigma": sigma}
    return out
