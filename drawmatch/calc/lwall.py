"""L형 옹벽 (PC/현장타설) 구조계산 — 1.설계조건 2.하중 3.안정검토 4.단면검토.

좌표: x=0 전면(앞굽 끝), 오른쪽이 배면(흙 쪽). 벽체 배면은 연직, 전면은 경사 가능.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from .common import (validate_input, GAMMA_W, LOAD_FACTORS, REBAR, STABILITY_CRITERIA, CalcReport,
                     design_flexure, ka_rankine, kae_mononobe, lateral_pressure)

SITE_DEPENDENT = {
    "gamma": "뒷채움 단위중량 γ", "phi": "뒷채움 내부마찰각 φ", "c": "뒷채움 점착력 c",
    "qa": "기초지반 허용지지력 qa", "mu": "저판 마찰계수 μ", "cb": "저판 부착력 cb",
    "q": "상재하중 q", "hw": "지하수위", "kh": "수평지진계수 kh",
}


@dataclass
class LWallInput:
    project: str = "샘플 프로젝트"
    load_type: str = "road"          # road | rail
    # 형상 (m)
    H: float = 3.0                   # 전체 높이 (저판 하면 ~ 벽체 상단)
    t_top: float = 0.25              # 벽체 상단 두께
    t_bot: float = 0.35              # 벽체 하단 두께
    B: float = 2.2                   # 저판 폭
    toe: float = 0.0                 # 앞굽 길이 (L형은 0)
    D: float = 0.35                  # 저판 두께
    length: float = 2.0              # PC 1개 길이 (m) — 내역 산출용
    # 재료
    fck: float = 35.0                # MPa
    fy: float = 400.0                # MPa
    gamma_c: float = 25.0            # 철근콘크리트 단위중량 kN/m3
    # 지반 / 하중 (현장값 — 반드시 확인)
    gamma: float = 19.0
    gamma_sat: float = 20.0
    phi: float = 30.0
    c: float = 0.0
    beta: float = 0.0                # 배면 경사 (deg)
    qa: float = 200.0                # kN/m2
    mu: float = 0.5
    cb: float = 0.0
    q: float = 10.0                  # kN/m2 (도로 10, 철도는 열차하중 환산값 입력)
    hw: float = 0.0                  # 저판 하면 위 지하수위 높이 (m)
    kh: float = 0.0                  # 0 이면 지진시 검토 생략
    q_seismic_ratio: float = 0.5     # 지진시 상재하중 고려 비율
    # 철근 (mm)
    cover_soil: float = 80.0
    cover_exposed: float = 50.0
    stem_bar: str = "D19"
    stem_spacing: float = 200.0
    heel_bar: str = "D19"
    heel_spacing: float = 200.0
    toe_bar: str = "D16"
    toe_spacing: float = 200.0
    dist_bar: str = "D13"
    dist_spacing: float = 250.0
    # 사용자가 확인한 현장값 키 (확인 안 된 값은 리포트에 표시)
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "LWallInput":
        names = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def calc_lwall(inp: LWallInput) -> dict:
    validate_input(inp, [
        (inp.t_top <= inp.t_bot, "벽체 상단 두께는 하단 두께 이하"),
        (inp.D < inp.H, "저판 두께 D는 전체 높이 H보다 작아야 함"),
        (inp.toe + inp.t_bot <= inp.B, "앞굽 + 벽체 하단 두께가 저판 폭 B를 넘음"),
    ])
    rep = CalcReport("lwall", f"L형 옹벽 구조계산서 — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    H, B, D, toe = inp.H, inp.B, inp.D, inp.toe
    Hs = H - D
    t1, t2 = inp.t_top, inp.t_bot
    heel = B - toe - t2
    if heel < 0 or Hs <= 0:
        raise ValueError("형상 오류: 저판 폭/두께를 확인하세요 (뒷굽 길이 < 0 또는 벽높이 ≤ 0)")
    tanb = math.tan(math.radians(inp.beta))
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]

    # ---------------------------------------------------------- 1. 설계조건
    s1 = rep.section("1", "설계조건")
    it = rep.item
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 11 80 (옹벽), KDS 14 20 (콘크리트), " + ("KDS 47" if inp.load_type == "rail" else "KDS 24"))
    it(s1, "전체 높이 H", H, "m")
    it(s1, "벽체 높이 Hs", Hs, "m", "H - D")
    it(s1, "벽체 두께 (상단/하단)", f"{t1:.3f} / {t2:.3f}", "m")
    it(s1, "저판 폭 B / 두께 D", f"{B:.3f} / {D:.3f}", "m")
    it(s1, "앞굽 / 뒷굽 길이", f"{toe:.3f} / {heel:.3f}", "m")
    it(s1, "콘크리트 fck / 철근 fy", f"{inp.fck:.0f} / {inp.fy:.0f}", "MPa")
    it(s1, "뒷채움 γ / φ / c", f"{inp.gamma} / {inp.phi} / {inp.c}", "kN/m³, °, kPa")
    it(s1, "허용지지력 qa", inp.qa, "kN/m²")
    it(s1, "저판 마찰계수 μ / 부착력 cb", f"{inp.mu} / {inp.cb}")
    it(s1, "상재하중 q", inp.q, "kN/m²")
    it(s1, "지하수위 (저판 하면 위)", inp.hw, "m")
    it(s1, "수평지진계수 kh", inp.kh)
    it(s1, "하중계수 D / EV / EH / LS", f"{lf['D']} / {lf['EV']} / {lf['EH']} / {lf['LS']}")

    # ---------------------------------------------------------- 2. 하중
    s2 = rep.section("2", "하중 산정")
    gc = inp.gamma_c
    x_stem_f = toe                          # 벽체 전면 하단 x
    x_stem_b = toe + t2                     # 벽체 배면 x
    W = []  # (이름, 힘, x, y(작용높이), 종류)
    W.append(("벽체(사각형)", gc * t1 * Hs, x_stem_b - t1 / 2, D + Hs / 2, "D"))
    if t2 > t1:
        W.append(("벽체(삼각형)", gc * 0.5 * (t2 - t1) * Hs, x_stem_f + 2 / 3 * (t2 - t1), D + Hs / 3, "D"))
    W.append(("저판", gc * B * D, B / 2, D / 2, "D"))
    # 뒷굽 위 흙 (수위 아래는 포화중량, 부력은 양압력으로 고려)
    hw_s = min(max(inp.hw - D, 0.0), Hs)
    w_soil = (inp.gamma * (Hs - hw_s) + inp.gamma_sat * hw_s) * heel
    W.append(("뒷굽 위 흙", w_soil, x_stem_b + heel / 2, D + Hs / 2, "EV"))
    if tanb > 0 and heel > 0:
        W.append(("배면 경사 흙", inp.gamma * 0.5 * heel * heel * tanb, x_stem_b + 2 / 3 * heel,
                  H + heel * tanb / 3, "EV"))
    for name, w, x, y, _ in W:
        it(s2, f"자중 {name}", w, "kN/m", f"작용점 x={x:.3f} m")
    sumW = sum(w for _, w, *_ in W)
    sumMW = sum(w * x for _, w, x, *_ in W)
    Wq = inp.q * heel
    it(s2, "상재하중 (뒷굽 위)", Wq, "kN/m", "q × 뒷굽길이")

    Hv = H + heel * tanb
    ka = ka_rankine(inp.phi, inp.beta)
    it(s2, "주동토압계수 Ka (Rankine)", ka, "", "cosβ(cosβ-√(cos²β-cos²φ))/(cosβ+√(cos²β-cos²φ))", "KDS 11 80")
    it(s2, "가상배면 높이 H'", Hv, "m", "H + 뒷굽·tanβ")
    lp = lateral_pressure(Hv, inp.gamma, ka, inp.c, inp.q, inp.hw, inp.gamma_sat)
    cb_, sb_ = math.cos(math.radians(inp.beta)), math.sin(math.radians(inp.beta))
    Ph_s, Pv_s = lp["P_soil"] * cb_, lp["P_soil"] * sb_
    Ph_q, Pv_q = lp["P_q"] * cb_, lp["P_q"] * sb_
    Pw = lp["P_w"]
    U = 0.5 * GAMMA_W * inp.hw * B
    it(s2, "토압 수평성분 Ph", Ph_s, "kN/m", f"작용높이 y={lp['y_soil']:.3f} m")
    it(s2, "토압 연직성분 Pv", Pv_s, "kN/m")
    it(s2, "상재하중 토압 Phq", Ph_q, "kN/m", f"작용높이 y={lp['y_q']:.3f} m")
    it(s2, "정수압 Pw", Pw, "kN/m", "½γw·hw²")
    it(s2, "양압력 U", U, "kN/m", "½γw·hw·B (전면 배수 가정)")

    # ---------------------------------------------------------- 3. 안정검토
    s3 = rep.section("3", "안정 검토")

    def stability(case: str, Hforces: list, extra_V: float, extra_MV: float, q_on: bool):
        crit = STABILITY_CRITERIA[case]
        Mr = sumMW + (Pv_s + (Pv_q if q_on else 0)) * B + extra_MV
        Mo = sum(h * y for h, y in Hforces) + U * (2 * B / 3)
        Hsum = sum(h for h, _ in Hforces)
        V = sumW + Pv_s + (Pv_q if q_on else 0) - U + extra_V
        Mr_b = Mr + (Wq * (x_stem_b + heel / 2) if q_on else 0)
        V_b = V + (Wq if q_on else 0)
        tag = "평상시" if case == "normal" else "지진시"
        fs_ot = Mr / Mo if Mo > 0 else 99
        rep.check(s3, f"[{tag}] 전도 안전율", fs_ot, crit["ot_fs"], ">=", "", "ΣMr / ΣMo", "KDS 11 80")
        xb = (Mr_b - Mo) / V_b
        e = B / 2 - xb
        rep.check(s3, f"[{tag}] 편심 |e| ≤ B·{crit['ecc']:.3f}", abs(e), B * crit["ecc"], "<=", "m",
                  "e = B/2 - (ΣMr-ΣMo)/ΣV", "KDS 11 80")
        Hr = V * inp.mu + inp.cb * B
        fs_sl = Hr / Hsum if Hsum > 0 else 99
        rep.check(s3, f"[{tag}] 활동 안전율", fs_sl, crit["sl_fs"], ">=", "", "(ΣV·μ + cb·B) / ΣH", "KDS 11 80")
        if abs(e) <= B / 6:
            qmax, qmin = V_b / B * (1 + 6 * abs(e) / B), V_b / B * (1 - 6 * abs(e) / B)
        else:
            qmax, qmin = 2 * V_b / (3 * max(B / 2 - abs(e), 1e-6)), 0.0
        rep.item(s3, f"[{tag}] 지반반력 qmax / qmin", f"{qmax:.2f} / {qmin:.2f}", "kN/m²")
        rep.check(s3, f"[{tag}] 지지력 qmax ≤ qa", qmax, inp.qa * crit["bearing_factor"], "<=", "kN/m²",
                  "ΣV/B(1+6e/B)", "KDS 11 50")
        return {"fs_ot": fs_ot, "e": e, "fs_sl": fs_sl, "qmax": qmax, "qmin": qmin, "V": V_b, "H": Hsum}

    Hf = [(Ph_s, lp["y_soil"]), (Ph_q, lp["y_q"]), (Pw, lp["y_w"])]
    st_n = stability("normal", Hf, 0.0, 0.0, True)
    st_e = None
    if inp.kh > 0:
        kae = kae_mononobe(inp.phi, inp.kh, inp.beta)
        dP = 0.5 * inp.gamma * Hv * Hv * (kae - ka) * cb_
        it(s3, "지진시 토압계수 KAE (Mononobe-Okabe)", kae, "", "", "KDS 17 10")
        it(s3, "지진시 증가토압 ΔPAE (0.6H' 작용)", dP, "kN/m")
        inertia = [(inp.kh * w, y) for _, w, _, y, _ in W]
        Hf_e = [(Ph_s, lp["y_soil"]), (Ph_q * inp.q_seismic_ratio, lp["y_q"]), (Pw, lp["y_w"]),
                (dP, 0.6 * Hv)] + inertia
        st_e = stability("seismic", Hf_e, 0.0, 0.0, inp.q_seismic_ratio > 0)

    # ---------------------------------------------------------- 4. 단면검토
    s4 = rep.section("4", "단면 검토")
    # 4.1 벽체 (저판 상면 위치)
    ka_s = ka_rankine(inp.phi, inp.beta)
    lps = lateral_pressure(Hs, inp.gamma, ka_s, inp.c, inp.q, hw_s, inp.gamma_sat)

    def stem_force(f: dict) -> tuple[float, float]:
        M = (f["EH"] * lps["P_soil"] * lps["y_soil"] + f["LS"] * lps["P_q"] * lps["y_q"]
             + f["WA"] * lps["P_w"] * lps["y_w"]) * cb_
        V = (f["EH"] * lps["P_soil"] + f["LS"] * lps["P_q"] + f["WA"] * lps["P_w"]) * cb_
        return M, V

    unit = {"D": 1.0, "EV": 1.0, "EH": 1.0, "LS": 1.0, "WA": 1.0}
    Mu_s, Vu_s = stem_force(lf)
    Ms_s, _ = stem_force(unit)
    stem = design_flexure(s4, rep, "벽체 하단", Mu_s, Vu_s, t2, inp.fck, inp.fy, inp.cover_soil,
                          inp.stem_bar, inp.stem_spacing, ms=Ms_s)

    def slab_forces(f: dict) -> dict:
        """계수(또는 사용)하중 합력의 편심으로 선형 지반반력을 두고 앞굽/뒷굽 캔틸레버 단면력 산정."""
        fw = lambda k: f["D"] if k == "D" else f["EV"]
        Vf = sum(fw(k) * w for _, w, _, _, k in W) + f["LS"] * Wq \
            + f["EH"] * Pv_s + f["LS"] * Pv_q - f["WA"] * U
        MVf = sum(fw(k) * w * x for _, w, x, _, k in W) \
            + f["LS"] * Wq * (x_stem_b + heel / 2) + (f["EH"] * Pv_s + f["LS"] * Pv_q) * B
        Mof = f["EH"] * Ph_s * lp["y_soil"] + f["LS"] * Ph_q * lp["y_q"] \
            + f["WA"] * (Pw * lp["y_w"] + U * 2 * B / 3)
        ef = B / 2 - (MVf - Mof) / Vf

        def qf(x: float) -> float:
            if abs(ef) <= B / 6:
                return Vf / B * (1 + 12 * ef * (B / 2 - x) / (B * B))
            L = 3 * (B / 2 - abs(ef))
            xs = x if ef >= 0 else B - x
            return max(2 * Vf / L * (1 - xs / L), 0.0)

        def cantilever(x0: float, x1: float, down: float) -> tuple[float, float]:
            n = 200
            dx = abs(x1 - x0) / n
            sgn = 1 if x1 > x0 else -1
            M = V = 0.0
            for i in range(n):
                x = x0 + sgn * (i + 0.5) * dx
                w = down - qf(x)
                V += w * dx
                M += w * dx * abs(x - x0)
            return M, V

        res = {"ef": ef}
        if heel > 0:
            down = f["D"] * gc * D + f["EV"] * (inp.gamma * (Hs - hw_s) + inp.gamma_sat * hw_s) + f["LS"] * inp.q
            res["heel"] = cantilever(x_stem_b, B, down)
        if toe > 0:
            res["toe"] = cantilever(x_stem_f, 0.0, f["D"] * gc * D)
        return res

    fu, fsv = slab_forces(lf), slab_forces(unit)
    rep.item(s4, "계수 합력 편심 e_f", fu["ef"], "m")
    heel_r = toe_r = None
    if heel > 0:
        heel_r = design_flexure(s4, rep, "뒷굽", fu["heel"][0], fu["heel"][1], D, inp.fck, inp.fy,
                                inp.cover_soil, inp.heel_bar, inp.heel_spacing, ms=fsv["heel"][0])
    if toe > 0:
        toe_r = design_flexure(s4, rep, "앞굽", fu["toe"][0], fu["toe"][1], D, inp.fck, inp.fy,
                               inp.cover_soil, inp.toe_bar, inp.toe_spacing, ms=fsv["toe"][0])
    as_dist = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[배력철근] {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근(양면 합)",
              as_dist * 2, 0.0018 * 400 / inp.fy * 1000 * t2 * 1000, ">=", "mm²/m",
              "0.0018×400/fy×b×h", "KDS 14 20 50 4.6")

    # ---------------------------------------------------------- 도면/내역 연계 데이터
    rep.geometry = {"type": "lwall", "H": H * 1000, "t_top": t1 * 1000, "t_bot": t2 * 1000,
                    "B": B * 1000, "toe": toe * 1000, "D": D * 1000, "heel": heel * 1000,
                    "length": inp.length * 1000, "beta": inp.beta}
    rep.rebar = {
        "cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
        "stem": {"bar": inp.stem_bar, "spacing": inp.stem_spacing},
        "heel": {"bar": inp.heel_bar, "spacing": inp.heel_spacing},
        "toe": {"bar": inp.toe_bar, "spacing": inp.toe_spacing} if toe > 0 else None,
        "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing},
    }
    out = rep.to_dict()
    out["key_results"] = {"stability_normal": st_n, "stability_seismic": st_e,
                          "stem": stem, "heel": heel_r, "toe": toe_r}
    return out
