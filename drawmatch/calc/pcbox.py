"""PC 박스 구조계산 — 1.설계조건 2.하중 3.안정검토 4.단면검토(골조해석).

중심선 닫힌 골조를 강성도법으로 풀고, 측압 최대(K0)/최소(0.5K0) 두 경우의 포락으로 설계한다.
부호: 반시계 골조에서 M>0 은 외측 인장(우각부), M<0 은 내측 인장(경간 중앙).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from .common import validate_input, GAMMA_W, LOAD_FACTORS, REBAR, CalcReport, design_flexure, k0_jaky
from .frame import Frame, member_extremes

SITE_DEPENDENT = {
    "gamma": "되메움 단위중량 γ", "phi": "되메움 내부마찰각 φ", "qa": "기초지반 허용지지력 qa",
    "Hc": "토피 두께", "P_live": "활하중 (윤하중/축중)", "impact": "충격계수", "hw": "지하수위",
}


@dataclass
class PCBoxInput:
    project: str = "샘플 프로젝트"
    load_type: str = "road"
    Wi: float = 2.0          # 내폭 m
    Hi: float = 2.0          # 내공 높이 m
    tt: float = 0.25         # 상부 슬래브 m
    tb: float = 0.30         # 하부 슬래브 m
    tw: float = 0.25         # 측벽 m
    haunch: float = 0.15     # 헌치 (작도·수량용) m
    length: float = 1.5      # PC 1개 길이 m
    fck: float = 40.0
    fy: float = 400.0
    gamma_c: float = 25.0
    Hc: float = 1.0          # 토피 m
    gamma: float = 19.0
    gamma_sat: float = 20.0
    phi: float = 30.0
    qa: float = 200.0
    w_pave: float = 0.0      # 포장/도상 하중 kN/m²
    P_live: float = 96.0     # 도로: DB-24 후륜 1개 kN / 철도: KRL-2012 축중 kN
    impact: float = 0.3
    hw: float = 0.0          # 저판 하면 위 지하수위 m
    defl_limit: float = 25.0  # 상부 슬래브 처짐 목표 mm (사용자 지정)
    cover_soil: float = 50.0
    cover_exposed: float = 40.0
    out_bar: str = "D19"     # 외측(우각부) 주철근
    out_spacing: float = 200.0
    in_bar: str = "D19"      # 내측(경간 중앙) 주철근
    in_spacing: float = 200.0
    dist_bar: str = "D13"
    dist_spacing: float = 250.0
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "PCBoxInput":
        names = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def live_pressure(inp: PCBoxInput) -> tuple[float, str]:
    """토피를 통해 분포된 활하중 등분포압 (간이 1:1 / 철도는 침목 길이 기준)."""
    h = inp.Hc
    if inp.load_type == "rail":
        a, b = 2.4 + h, 1.6 + h
        note = f"P(1+i)/((2.4+Hc)(1.6+Hc)) — 침목길이 2.4 m, 축간 1.6 m 기준 간이분포"
    else:
        a, b = 0.2 + 2 * h, 0.5 + 2 * h
        note = f"P(1+i)/((0.2+2Hc)(0.5+2Hc)) — 접지면 0.2×0.5 m, 1:1 분포"
    return inp.P_live * (1 + inp.impact) / (a * b), note


def _solve(inp: PCBoxInput, w_top: float, w_bot: float, p_t: float, p_b: float, E: float) -> dict:
    Lx = inp.Wi + inp.tw
    Ly = inp.Hi + (inp.tt + inp.tb) / 2
    f = Frame()
    I = lambda t: t ** 3 / 12
    # 반시계 순회: 국부 +y 가 박스 내부 → 하향 상부하중 +, 상향 지반반력 +, 내향 토압 +
    f.member("bottom", (0, 0), (Lx, 0), E, inp.tb, I(inp.tb), w_bot, w_bot)
    f.member("right", (Lx, 0), (Lx, Ly), E, inp.tw, I(inp.tw), p_b, p_t)
    f.member("top", (Lx, Ly), (0, Ly), E, inp.tt, I(inp.tt), w_top, w_top)
    f.member("left", (0, Ly), (0, 0), E, inp.tw, I(inp.tw), p_t, p_b)
    f.support(f.node(0, 0), True, True)
    f.support(f.node(Lx, 0), False, True)
    r = f.solve()
    ex = {m: member_extremes(rows) for m, rows in r["members"].items()}
    # 상부 슬래브 중앙 처짐 (우각부 대비)
    nid_mid = f.node(Lx / 2, Ly)
    nid_c = f.node(Lx, Ly)
    defl = abs(r["U"][3 * nid_mid + 1] - r["U"][3 * nid_c + 1])
    return {"ex": ex, "defl": defl, "Lx": Lx, "Ly": Ly}


def calc_pcbox(inp: PCBoxInput) -> dict:
    validate_input(inp, [
        (inp.haunch < min(inp.Wi, inp.Hi) / 2, "헌치는 내폭·내공높이의 1/2 미만"),
    ])
    rep = CalcReport("pcbox", f"PC 박스 구조계산서 — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]
    it = rep.item
    Bo = inp.Wi + 2 * inp.tw
    Ho = inp.Hi + inp.tt + inp.tb
    gc = inp.gamma_c

    s1 = rep.section("1", "설계조건")
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 14 20 (콘크리트), KDS 11 50 (기초), " + ("KDS 47 / KR CODE 2012" if inp.load_type == "rail" else "KDS 24"))
    it(s1, "내폭 × 내공높이", f"{inp.Wi:.3f} × {inp.Hi:.3f}", "m")
    it(s1, "외폭 × 외측높이", f"{Bo:.3f} × {Ho:.3f}", "m")
    it(s1, "상부 / 하부 / 측벽 두께", f"{inp.tt:.3f} / {inp.tb:.3f} / {inp.tw:.3f}", "m")
    it(s1, "토피 Hc", inp.Hc, "m")
    it(s1, "콘크리트 fck / 철근 fy", f"{inp.fck:.0f} / {inp.fy:.0f}", "MPa")
    it(s1, "되메움 γ / φ", f"{inp.gamma} / {inp.phi}", "kN/m³, °")
    it(s1, "처짐 목표 (사용자 지정)", inp.defl_limit, "mm")

    s2 = rep.section("2", "하중 산정")
    k0 = k0_jaky(inp.phi)
    pl, note = live_pressure(inp)
    w_soil = inp.gamma * inp.Hc
    it(s2, "연직토압 (토피)", w_soil, "kN/m²", "γ·Hc")
    it(s2, "포장/도상 하중", inp.w_pave, "kN/m²")
    it(s2, f"활하중 분포압 ({'KRL-2012 축중' if inp.load_type == 'rail' else 'DB-24 후륜'} {inp.P_live} kN)", pl, "kN/m²", note)
    it(s2, "충격계수 i", inp.impact)
    it(s2, "정지토압계수 K0", k0, "", "1 - sinφ")
    Lx = inp.Wi + inp.tw
    Ly = inp.Hi + (inp.tt + inp.tb) / 2
    W_wall = gc * inp.tw * inp.Hi
    it(s2, "상부 슬래브 자중", gc * inp.tt, "kN/m²")
    it(s2, "측벽 자중 (1개)", W_wall, "kN/m")
    z1, z2 = inp.Hc + inp.tt / 2, inp.Hc + inp.tt + inp.Hi + inp.tb / 2
    it(s2, "측압 작용 깊이 (상단/하단)", f"{z1:.3f} / {z2:.3f}", "m", "부재 중심선")

    def loads(fD, fEV, fEH, fLS, fWA, k_ratio):
        top = (fEV * w_soil + fD * inp.w_pave + fLS * pl + fD * gc * inp.tt) * Bo / Lx
        bot = (top * Lx + 2 * fD * W_wall) / Lx
        def lat(z):
            wl = max(inp.hw - (inp.Hc + Ho - z), 0.0) if inp.hw > 0 else 0.0
            soil = k0 * (inp.gamma * z - (inp.gamma - (inp.gamma_sat - GAMMA_W)) * wl)
            return k_ratio * fEH * soil + fLS * k0 * pl * k_ratio + fWA * GAMMA_W * wl
        return top, bot, lat(z1), lat(z2)

    E = 8500 * (inp.fck + (4 if inp.fck <= 40 else 6)) ** (1 / 3) * 1000  # kN/m²
    cases = {}
    for name, kr in (("측압 최대(K0)", 1.0), ("측압 최소(0.5K0)", 0.5)):
        fu = loads(lf["D"], lf["EV"], lf["EH"], lf["LS"], lf["WA"], kr)
        fs = loads(1, 1, 1, 1, 1, kr)
        cases[name] = {"u": _solve(inp, *fu, E), "s": _solve(inp, *fs, E), "loads_u": fu}
        it(s2, f"[{name}] 계수하중 상부/하부/측압상·하",
           " / ".join(f"{v:.2f}" for v in fu), "kN/m²")

    # ------------------------------------------------ 3. 안정
    s3 = rep.section("3", "안정 검토")
    W_total = gc * (Bo * Ho - inp.Wi * inp.Hi)
    q_bear = (W_total + (w_soil + inp.w_pave + pl) * Bo) / Bo
    rep.check(s3, "지반반력 (사용하중)", q_bear, inp.qa, "<=", "kN/m²", "(ΣW + 상부하중·B)/B", "KDS 11 50")
    if inp.hw > 0:
        U = GAMMA_W * min(inp.hw, Ho) * Bo
        resist = W_total + w_soil * Bo
        rep.check(s3, "부상 안전율 (토피 포함, 활하중 제외)", resist / U, 1.2, ">=", "", "(ΣW+토피중량)/U", "KDS 11 50")
    else:
        it(s3, "부상 검토", "지하수위 없음 — 생략")

    # ------------------------------------------------ 4. 단면
    s4 = rep.section("4", "단면 검토 (골조해석)")
    env = {}
    for m in ("top", "bottom", "left"):
        mu_out = max(max(c["u"]["ex"][m]["M_start"], c["u"]["ex"][m]["M_end"]) for c in cases.values())
        mu_in = max(-c["u"]["ex"][m]["M_min"] for c in cases.values())
        ms_out = max(max(c["s"]["ex"][m]["M_start"], c["s"]["ex"][m]["M_end"]) for c in cases.values())
        ms_in = max(-c["s"]["ex"][m]["M_min"] for c in cases.values())
        vu = max(c["u"]["ex"][m]["V_max"] for c in cases.values())
        env[m] = (mu_out, mu_in, ms_out, ms_in, vu)
        lab = {"top": "상부 슬래브", "bottom": "하부 슬래브", "left": "측벽"}[m]
        it(s4, f"[{lab}] 계수모멘트 우각부(외측) / 중앙(내측)", f"{mu_out:.2f} / {max(mu_in, 0):.2f}", "kN·m/m")
    thick = {"top": inp.tt, "bottom": inp.tb, "left": inp.tw}
    lab = {"top": "상부", "bottom": "하부", "left": "측벽"}
    res = {}
    for m, (mu_out, mu_in, ms_out, ms_in, vu) in env.items():
        res[m + "_out"] = design_flexure(s4, rep, f"{lab[m]} 우각부(외측)", mu_out, vu, thick[m], inp.fck, inp.fy,
                                         inp.cover_soil, inp.out_bar, inp.out_spacing, ms=ms_out)
        res[m + "_in"] = design_flexure(s4, rep, f"{lab[m]} 중앙(내측)", max(mu_in, 0), 0.0, thick[m], inp.fck,
                                        inp.fy, inp.cover_exposed, inp.in_bar, inp.in_spacing, ms=max(ms_in, 0))
    defl = max(c["s"]["defl"] for c in cases.values()) * 2 * 1000  # Ie=0.5Ig 가정
    rep.check(s4, "상부 슬래브 중앙 처짐 (사용하중, Ie=0.5Ig)", defl, inp.defl_limit, "<=", "mm",
              "골조해석 처짐 × Ig/Ie", "사용자 목표치")
    as_dist = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[배력철근] {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근(양면 합)",
              as_dist * 2, 0.0018 * 400 / inp.fy * 1000 * max(inp.tt, inp.tb, inp.tw) * 1000, ">=", "mm²/m",
              "0.0018×400/fy×b×h", "KDS 14 20 50 4.6")

    rep.geometry = {"type": "pcbox", "Wi": inp.Wi * 1000, "Hi": inp.Hi * 1000, "tt": inp.tt * 1000,
                    "tb": inp.tb * 1000, "tw": inp.tw * 1000, "haunch": inp.haunch * 1000,
                    "B": Bo * 1000, "H": Ho * 1000, "length": inp.length * 1000, "Hc": inp.Hc * 1000}
    rep.rebar = {"cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
                 "out": {"bar": inp.out_bar, "spacing": inp.out_spacing},
                 "in": {"bar": inp.in_bar, "spacing": inp.in_spacing},
                 "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing}}
    out = rep.to_dict()
    out["key_results"] = {"envelope": {k: [float(x) for x in v] for k, v in env.items()}, "deflection_mm": float(defl),
                          "live_pressure": pl}
    return out
