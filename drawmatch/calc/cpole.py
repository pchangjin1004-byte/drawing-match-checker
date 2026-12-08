"""철도 전철주 PC 기초 (+ 헬리컬파일 보강) 구조계산 — 1.설계조건 2.하중 3.안정 4.단면 5.헬리컬파일.

전철주 반력(전차선 장력 등)은 전차선 설계 결과를 입력받고, 전주 풍하중은 입력 풍압으로 더한다.
블록 단독일 때는 저면 지지 + 전면 수동저항(감소계수)으로 전도·활동·지지력을 보고,
헬리컬파일을 쓰면 말뚝이 연직·모멘트·수평력을 모두 받는 것으로 검토한다.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from .common import validate_input, LOAD_FACTORS, REBAR, STABILITY_CRITERIA, CalcReport, design_flexure
from .piles import _helical_input_checks, helical_checks

SITE_DEPENDENT = {
    "M0": "전철주 반력 모멘트 M0", "H0": "전철주 반력 수평력 H0", "wind": "설계 풍압",
    "gamma": "지반 단위중량 γ", "phi": "내부마찰각 φ", "qa": "허용지지력 qa", "N": "지반 N값",
    "mu": "저면 마찰계수 μ",
}


@dataclass
class CPoleInput:
    project: str = "샘플 프로젝트"
    load_type: str = "rail"
    # 전철주 반력 (기초 상단, 선로 직각방향)
    M0: float = 60.0         # kN·m (전차선 장력·편위 등)
    H0: float = 8.0          # kN
    V0: float = 15.0         # kN (전주·가동브래킷 자중 등)
    pole_h: float = 9.0      # 전주 높이 m
    pole_b: float = 0.35     # 전주 폭(풍하중 수압폭) m
    wind: float = 1.5        # 설계 풍압 kN/m²
    # PC 블록 기초 (m)
    B: float = 1.2           # 선로 직각방향 폭
    L: float = 1.2           # 선로 방향 길이
    D: float = 1.8           # 근입깊이 (지표~저면)
    top_proj: float = 0.2    # 지표 위 돌출
    fck: float = 30.0
    fy: float = 400.0
    gamma_c: float = 25.0
    gamma: float = 18.0
    gamma_sat: float = 19.0
    phi: float = 28.0
    c: float = 0.0
    qa: float = 150.0
    mu: float = 0.5
    N: float = 8.0
    hw: float = 0.0
    passive_ratio: float = 0.5   # 전면 수동토압 감소계수
    cover_soil: float = 60.0
    cover_exposed: float = 50.0
    main_bar: str = "D16"
    main_spacing: float = 200.0
    dist_bar: str = "D13"
    dist_spacing: float = 200.0
    # 헬리컬파일
    use_helical: bool = True
    hp_count: int = 4            # 블록 모서리 배치
    hp_edge: float = 0.2         # 블록 끝에서 말뚝 중심 m
    hp_shaft_d: float = 89.1
    hp_shaft_t: float = 6.5
    hp_fy: float = 355.0
    hp_helix: str = "300,350"
    hp_helix_spacing: float = 1.0
    hp_length: float = 6.0
    hp_head_depth: float = 1.8
    hp_disp_limit: float = 15.0
    hp_gwl_depth: float = 0.0
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "CPoleInput":
        names = set(cls.__dataclass_fields__)
        out = {k: v for k, v in (d or {}).items() if k in names}
        if "use_helical" in out and isinstance(out["use_helical"], str):
            out["use_helical"] = out["use_helical"].lower() in ("1", "true", "yes", "on", "사용")
        if "hp_count" in out:
            out["hp_count"] = int(float(out["hp_count"]))
        return cls(**out)


def kp_rankine(phi_deg: float) -> float:
    p = math.radians(phi_deg)
    return (1 + math.sin(p)) / (1 - math.sin(p))


def calc_cpole(inp: CPoleInput) -> dict:
    validate_input(inp, [
        (not inp.use_helical or inp.hp_edge < inp.B / 2, "말뚝 중심이 기초 폭 밖 (끝단~말뚝 중심 < B/2)"),
        (not inp.use_helical or inp.hp_count >= 2, "헬리컬파일은 2본 이상"),
        (inp.passive_ratio <= 1, "수동토압 감소계수는 0~1"),
    ] + _helical_input_checks(inp))
    rep = CalcReport("cpole", f"전철주 기초 구조계산서 — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]
    it = rep.item
    Htot = inp.D + inp.top_proj

    s1 = rep.section("1", "설계조건")
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 47 (철도), KR CODE 2012, KDS 11 50 (기초), KDS 14 20, ICC-ES AC358 (헬리컬파일)")
    it(s1, "전철주 반력 M0 / H0 / V0", f"{inp.M0} kN·m / {inp.H0} kN / {inp.V0} kN")
    it(s1, "전주 높이 / 폭 / 풍압", f"{inp.pole_h} m / {inp.pole_b} m / {inp.wind} kN/m²")
    it(s1, "블록 B × L × 근입 D (+돌출)", f"{inp.B} × {inp.L} × {inp.D} (+{inp.top_proj})", "m")
    it(s1, "지반 γ / φ / c / N", f"{inp.gamma} / {inp.phi} / {inp.c} / {inp.N}")
    it(s1, "허용지지력 qa / 마찰계수 μ", f"{inp.qa} / {inp.mu}")
    it(s1, "헬리컬파일 보강", f"사용 ({inp.hp_count}본)" if inp.use_helical else "미사용 (블록 단독)")

    s2 = rep.section("2", "하중 산정")
    Hw = inp.wind * inp.pole_b * inp.pole_h
    Mw = Hw * inp.pole_h / 2
    it(s2, "전주 풍하중 Hw", Hw, "kN", "풍압 × 폭 × 높이")
    it(s2, "풍하중 모멘트 Mw (기초 상단)", Mw, "kN·m", "Hw × h/2")
    H = inp.H0 + Hw
    W_block = inp.gamma_c * inp.B * inp.L * Htot
    V = inp.V0 + W_block
    M_top = inp.M0 + Mw
    M_base = M_top + H * Htot
    it(s2, "블록 자중", W_block, "kN")
    it(s2, "수평력 합 H", H, "kN")
    it(s2, "연직력 합 V", V, "kN")
    it(s2, "저면 모멘트 M_base", M_base, "kN·m", "M0 + Mw + H × (D+돌출)")
    kp = kp_rankine(inp.phi)
    Pp = 0.5 * kp * inp.gamma * inp.D ** 2 * inp.L * inp.passive_ratio
    it(s2, "전면 수동저항 Pp (감소계수 적용)", Pp, "kN", f"½Kp·γ·D²·L×{inp.passive_ratio}, Kp={kp:.3f}")

    s3 = rep.section("3", "안정 검토" + (" (블록 단독 — 참고)" if inp.use_helical else ""))
    crit = STABILITY_CRITERIA["normal"]
    Mr = V * inp.B / 2 + Pp * inp.D / 3
    fs_ot = Mr / M_base
    e = max(M_base - Pp * inp.D / 3, 0.0) / V
    if e <= inp.B / 6:
        qmax = V / (inp.B * inp.L) * (1 + 6 * e / inp.B)
    elif e < inp.B / 2:
        qmax = 2 * V / (3 * inp.L * (inp.B / 2 - e))
    else:
        qmax = 99999.0  # 합력이 저면 밖 — 전도 불안정
    fs_sl = (V * inp.mu + Pp) / H
    block = {"fs_ot": fs_ot, "e": e, "qmax": qmax, "fs_sl": fs_sl}
    if inp.use_helical:
        it(s3, "전도 안전율 (블록 단독)", fs_ot, "", "헬리컬파일 보강으로 대체 — 5항 참조")
        it(s3, "편심 e (블록 단독)", e, "m")
        it(s3, "지반반력 qmax (블록 단독)", qmax, "kN/m²")
        it(s3, "활동 안전율 (블록 단독)", fs_sl)
    else:
        rep.check(s3, "전도 안전율", fs_ot, crit["ot_fs"], ">=", "", "(V·B/2 + Pp·D/3)/M_base", "KDS 11 50")
        rep.check(s3, "편심 |e| ≤ B/6", e, inp.B / 6, "<=", "m", "(M_base - Pp·D/3)/V", "KDS 11 50")
        rep.check(s3, "지지력 qmax ≤ qa", qmax, inp.qa, "<=", "kN/m²", "V/A(1+6e/B)", "KDS 11 50")
        rep.check(s3, "활동 안전율", fs_sl, crit["sl_fs"], ">=", "", "(V·μ + Pp)/H", "KDS 11 50")

    s4 = rep.section("4", "단면 검토 (블록 상단 앵커부)")
    # 블록 상단부를 전주 모멘트를 받는 캔틸레버 벽으로 보고 폭 L에 대해 1 m당 검토
    Mu = (lf["LS"] * (inp.M0 + inp.H0 * inp.D) + 1.3 * (Mw + Hw * inp.D)) / inp.L
    Ms = (M_top + H * inp.D) / inp.L
    Vu = (lf["LS"] * inp.H0 + 1.3 * Hw) / inp.L
    it(s4, "검토 단면", "블록 저면 위치, 선로방향 폭 L 등분 (1 m당)")
    blk = design_flexure(s4, rep, "블록 측면 주철근", Mu, Vu, inp.B, inp.fck, inp.fy, inp.cover_soil,
                         inp.main_bar, inp.main_spacing, ms=Ms)
    as_dist = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[배력철근] {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근(면당, h≤0.3m 적용)",
              as_dist, 0.0018 * 400 / inp.fy * 1000 * min(inp.B, 0.6) / 2 * 1000, ">=", "mm²/m",
              "0.0018×400/fy×b×h/2", "KDS 14 20 50 4.6")

    hp_res = None
    if inp.use_helical:
        s5 = rep.section("5", "헬리컬파일 검토")
        n = max(inp.hp_count, 2)
        a = inp.B - 2 * inp.hp_edge
        n_row = n / 2
        P_mean = V / n
        dP = M_base / (n_row * a)
        it(s5, "배치", f"{n}본, 선로직각 열간격 a = {a:.3f} m (2열)")
        it(s5, "말뚝 축력", f"V/n ± M/(n/2·a) = {P_mean:.2f} ± {dP:.2f}", "kN")
        hp_res = helical_checks(rep, s5, inp, P_mean + dP, P_mean - dP, H / n)

    rep.geometry = {"type": "cpole", "B": inp.B * 1000, "L": inp.L * 1000, "D": inp.D * 1000,
                    "top_proj": inp.top_proj * 1000, "H": Htot * 1000, "length": inp.L * 1000,
                    "unit_mode": "point", "pole_b": inp.pole_b * 1000,
                    "helical": ({"count": inp.hp_count, "edge": inp.hp_edge * 1000, "length": inp.hp_length * 1000,
                                 "shaft_d": inp.hp_shaft_d,
                                 "helix": [float(x) for x in str(inp.hp_helix).split(",") if x],
                                 "helix_spacing": inp.hp_helix_spacing * 1000} if inp.use_helical else None)}
    rep.rebar = {"cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
                 "main": {"bar": inp.main_bar, "spacing": inp.main_spacing},
                 "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing}}
    if inp.use_helical:
        rep.extras = [{"key": "helical", "name": f"헬리컬파일 Φ{inp.hp_shaft_d}×{inp.hp_shaft_t}t L={inp.hp_length} m",
                       "unit": "본", "per_unit": inp.hp_count, "note": "기초 1개소당"}]
    out = rep.to_dict()
    out["key_results"] = {"block": block, "block_design": blk,
                          "helical": None if hp_res is None else {"Qa_comp": hp_res["cap"]["Qa_comp"],
                                                                   "Qa_tens": hp_res["cap"]["Qa_tens"]}}
    return out
