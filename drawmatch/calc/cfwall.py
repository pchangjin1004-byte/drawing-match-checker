"""2부벽식 PC L형 옹벽 (시행쐐기법 토압) — 1.설계조건 2.하중 3.안정검토 4.단면검토.

좌표: x=0 벽체 전면(앞굽 없음), 오른쪽이 배면(흙 쪽), y=0 저판 하면. 부벽은 PC 1개에 부벽간격마다 1개씩
(예: L=2.0 m, 간격 1.0 m → 2부벽). 하중·저항은 길이방향 1 m당으로 환산한다 (부벽 체적 × 부벽두께/부벽간격).

토압은 가상배면(뒷굽 끝 연직면)에 시행쐐기법으로 구한다 — 쐐기 각을 바꿔 가며 주동토압이 최대인 값을 찾는다.
  상시  Pa  = W·sin(α-φ) / cos(α-φ-δ)
  지진시 Pae = W·sin(α-φ+ω) / {cos(α-φ-δ)·cos ω},  ω = tan⁻¹kh
  W = 쐐기 흙 중량 + 쐐기 위 평탄부 상재하중 (상재하중은 쐐기 중량에 포함 — 별도 토압 없음)
배면은 벽체 상단에서 평탄부(상단보 폭)만큼 수평 후 1:n 경사로 사면높이까지 오르고 그 뒤 수평.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from .common import (validate_input, LOAD_FACTORS, REBAR, STABILITY_CRITERIA, CalcReport, bar_dia,
                     design_flexure)

SITE_DEPENDENT = {
    "gamma": "뒷채움 단위중량 γ", "phi": "뒷채움 내부마찰각 φ", "phi_b": "기초지반 내부마찰각 φ₂",
    "c": "기초지반 점착력 c", "mu": "저판 마찰계수 tanφB", "qa": "기초지반 허용지지력 qa",
    "q": "과재하중 q (사하중+활하중)", "kh": "수평지진계수 kh",
}


@dataclass
class CFWallInput:
    project: str = "샘플 프로젝트"
    load_type: str = "road"          # road | rail
    # 형상 (m)
    H: float = 3.0                   # 전체 높이 (저판 하면 ~ 벽체 상단)
    B: float = 2.4                   # 저판 폭
    t_wall: float = 0.12             # 벽체 두께
    D: float = 0.3                   # 저판 두께
    length: float = 2.0              # PC 1개 길이
    cf_t: float = 0.2                # 부벽 두께
    cf_s: float = 1.0                # 부벽 간격
    cf_h: float = 1.6                # 부벽 높이 (저판 상면부터 벽체 배면을 따라)
    cf_len: float = 0.58             # 부벽 하단 길이 (벽체 배면부터 저판 상면을 따라)
    haunch: float = 0.15             # 벽체-저판 헌치
    cap_w: float = 0.18              # 상단보 폭 (벽체 배면 뒤)
    cap_h1: float = 0.7              # 상단보 높이 (벽체 쪽)
    cap_h2: float = 0.5              # 상단보 높이 (배면 쪽)
    key_x: float = 1.4               # 활동방지벽 위치 (벽체 전면 ~ 활동방지벽 전면)
    key_t: float = 0.4               # 활동방지벽 두께
    key_h: float = 0.4               # 활동방지벽 높이 (0 이면 없음)
    pc_len: float = 0.85             # 저판 PC 구간 길이 (나머지 현장타설, 참고)
    slope_n: float = 1.5             # 배면 경사 1:n (0 이면 수평)
    slope_h: float = 3.0             # 사면 높이 (벽체 상단 위)
    # 재료
    fck: float = 35.0                # PC MPa
    fck_cip: float = 24.0            # 현장타설 (활동방지벽) MPa
    fy: float = 400.0
    gamma_c: float = 24.5
    # 지반 / 하중 (현장값 — 반드시 확인)
    gamma: float = 20.0
    phi: float = 35.0
    phi_b: float = 35.0
    c: float = 0.0
    mu: float = 0.431
    qa: float = 600.0
    q: float = 13.0                  # 과재하중 합 (사하중 + 활하중)
    q_seismic_ratio: float = 0.0     # 지진시 과재하중 고려 비율 (활하중은 보통 0)
    kh: float = 0.077
    delta_n: float = -1.0            # 가상배면 벽면마찰각 δ 상시 (°, -1 = 가상배면 지표 경사각 β 적용)
    delta_e: float = -1.0            # 가상배면 벽면마찰각 δ 지진시 (°, -1 = β 적용)
    # 철근 (mm)
    cover_soil: float = 80.0
    cover_exposed: float = 50.0
    wall_bar: str = "D13"            # 벽체 수평 주철근 (부벽 사이 연속보)
    wall_spacing: float = 125.0
    base_bar: str = "D19"            # 저판 상면 횡방향 (뒷굽 캔틸레버)
    base_spacing: float = 125.0
    slab_bar: str = "D16"            # 저판 길이방향 (부벽 사이 연속판)
    slab_spacing: float = 125.0
    key_bar: str = "D16"             # 활동방지벽
    key_spacing: float = 125.0
    dist_bar: str = "D13"            # 벽체 연직·저판 하면 배력철근
    dist_spacing: float = 250.0
    cf_bar: str = "D19"              # 부벽 인장 주철근
    cf_n: int = 2                    # 부벽 1개당 주철근 개수
    confirmed: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "CFWallInput":
        names = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


# ---------------------------------------------------------------- 지표면·쐐기
class Ground:
    """배면 지표: 벽체 상단 H에서 평탄부(x0까지) → 1:n 경사 → 사면높이 이후 수평."""

    def __init__(self, H: float, x0: float, n: float, hs: float):
        self.H, self.x0, self.n, self.hs = H, x0, n, hs if n > 0 else 0.0

    def y(self, x: float) -> float:
        if self.n <= 0 or x <= self.x0:
            return self.H
        return self.H + min((x - self.x0) / self.n, self.hs)

    def flat(self, x: float) -> bool:
        return self.n <= 0 or x <= self.x0 or (x - self.x0) / self.n >= self.hs

    def slope_deg(self, x: float) -> float:
        return 0.0 if self.flat(x + 1e-6) else math.degrees(math.atan(1 / self.n))


def trial_wedge(gr: Ground, xb: float, y0: float, gamma: float, q: float, phi: float, delta: float,
                kh: float = 0.0) -> dict:
    """연직면 x=xb (y0 ~ 지표)에 작용하는 주동토압을 쐐기 각 α를 바꿔 가며 최대값으로 구한다."""
    hv = gr.y(xb) - y0
    om = math.atan(kh)
    ph, dl = math.radians(phi), math.radians(delta)

    def weight(a_deg: float) -> float:
        ta = math.tan(math.radians(a_deg))
        lo, hi = xb, xb + max(hv, 1.0) / ta + 2 * gr.hs * max(gr.n, 1) + 10
        for _ in range(60):                         # 활동면과 지표의 교점
            m = (lo + hi) / 2
            lo, hi = (m, hi) if y0 + (m - xb) * ta < gr.y(m) else (lo, m)
        n = 240
        dx = (lo - xb) / n
        area = lq = 0.0
        for i in range(n):
            x = xb + (i + 0.5) * dx
            area += (gr.y(x) - y0 - (x - xb) * ta) * dx
            lq += dx if gr.flat(x) else 0.0
        return gamma * area + q * lq

    def pa(a_deg: float) -> tuple[float, float]:
        a = math.radians(a_deg)
        w = weight(a_deg)
        den = math.cos(a - ph - dl) * math.cos(om)
        return (w * math.sin(a - ph + om) / den if den > 1e-9 else 0.0), w

    a0 = max(phi - math.degrees(om) + 0.5, 1.0)
    grid = [a0 + 0.5 * i for i in range(int((89.5 - a0) / 0.5) + 1)]
    best = max(grid, key=lambda a: pa(a)[0])
    lo, hi = max(best - 0.5, a0), min(best + 0.5, 89.5)
    for _ in range(40):                              # 황금분할 탐색으로 정밀화
        m1, m2 = lo + (hi - lo) * 0.382, lo + (hi - lo) * 0.618
        lo, hi = (m1, hi) if pa(m1)[0] < pa(m2)[0] else (lo, m2)
    a = (lo + hi) / 2
    P, W = pa(a)
    K = 2 * P / (gamma * hv * hv) if hv > 0 else 0.0
    return {"alpha": a, "W": W, "P": P, "H": hv, "K": K, "delta": delta,
            "Ph": P * math.cos(dl), "Pv": P * math.sin(dl),
            "Kh": K * math.cos(dl), "Kv": K * math.sin(dl)}


def _reaction(V: float, M_toe: float, Mo: float, B: float):
    """합력 편심으로 선형(사다리꼴/삼각형) 지반반력 q(x) 함수와 e를 돌려준다. x=0 전면."""
    e = B / 2 - (M_toe - Mo) / V

    def qf(x: float) -> float:
        if abs(e) <= B / 6:
            return V / B * (1 + 12 * e * (B / 2 - x) / (B * B))
        L = 3 * (B / 2 - abs(e))
        xs = x if e >= 0 else B - x
        return max(2 * V / L * (1 - xs / L), 0.0) if L > 0 else 0.0

    return qf, e


def tbeam_check(sec: dict, rep: CalcReport, label: str, mu: float, vu: float, b: float, bw: float,
                tf: float, d: float, fck: float, fy: float, bar: str, n: int, ms: float | None = None) -> dict:
    """T형 단면(부벽+벽체 플랜지) 휨·전단 검토. b, bw, tf, d mm, mu kN·m, vu kN."""
    As = REBAR[bar][0] * n
    phi_f, phi_v = 0.85, 0.75
    beta1 = 0.80 if fck <= 40 else max(0.80 - 0.02 * (fck - 40) / 10, 0.70)
    a = As * fy / (0.85 * fck * b)
    if a <= tf:
        mn = As * fy * (d - a / 2)
        shape = f"a={a:.1f} ≤ tf={tf:.0f} → 직사각형보"
        c_na = a / beta1
    else:
        asf = 0.85 * fck * (b - bw) * tf / fy
        a = (As - asf) * fy / (0.85 * fck * bw)
        mn = asf * fy * (d - tf / 2) + (As - asf) * fy * (d - a / 2)
        shape = f"a={a:.1f} > tf={tf:.0f} → T형보"
        c_na = a / beta1
    phi_mn = phi_f * mn / 1e6
    rn = abs(mu) * 1e6 / (phi_f * b * d * d)
    disc = 1 - 2 * rn / (0.85 * fck)
    as_req = 0.85 * fck / fy * (1 - math.sqrt(disc)) * b * d if disc > 0 else 9e9
    as_min = max(0.25 * math.sqrt(fck) / fy, 1.4 / fy) * bw * d
    as_need = min(as_min, 4 / 3 * as_req) if as_req < as_min else as_req
    eps_t = 0.0033 * (d - c_na) / c_na if c_na > 0 else 1.0
    phi_vc = phi_v * (1 / 6) * math.sqrt(fck) * bw * d / 1000
    tag = f"[{label}] "
    rep.item(sec, tag + "단면 b / bw / tf / d", f"{b:.0f} / {bw:.0f} / {tf:.0f} / {d:.0f}", "mm",
             "b = min(부벽간격, bw+16tf, 벽높이/4)")
    rep.item(sec, tag + "계수휨모멘트 Mu / 전단력 Vu", f"{abs(mu):.3f} / {abs(vu):.3f}", "kN·m, kN")
    if ms is not None:
        rep.item(sec, tag + "사용 모멘트 Ms", abs(ms), "kN·m")
    rep.item(sec, tag + f"배근 {n}-{bar}", As, "mm²", shape)
    rep.check(sec, tag + "휨강도 φMn ≥ Mu", phi_mn, abs(mu), ">=", "kN·m", "φ·As·fy(d-a/2) (T형: 플랜지 분리)",
              "KDS 14 20 20")
    rep.check(sec, tag + "철근량 As ≥ As,req", As, as_need, ">=", "mm²", "최소철근 ρmin·bw·d 또는 4/3 As,req",
              "KDS 14 20 20 4.2")
    rep.check(sec, tag + "인장지배 εt ≥ 0.005", eps_t, 0.005, ">=", "", "0.0033(d-c)/c", "KDS 14 20 20 4.1")
    rep.check(sec, tag + "전단강도 φVc ≥ Vu", phi_vc, abs(vu), ">=", "kN", "φ(1/6)√fck·bw·d (초과 시 스터럽 설계)",
              "KDS 14 20 22")
    return {"phi_mn": phi_mn, "as_prov": As, "as_req": as_need, "phi_vc": phi_vc}


def calc_cfwall(inp: CFWallInput) -> dict:
    t, H, B, D = inp.t_wall, inp.H, inp.B, inp.D
    Hs = H - D
    validate_input(inp, [
        (D < H, "저판 두께 D는 전체 높이 H보다 작아야 함"),
        (t + inp.cf_len <= B + 1e-9, "벽체 두께 + 부벽 하단 길이가 저판 폭 B를 넘음"),
        (inp.cf_h <= Hs + 1e-9, "부벽 높이가 벽체 높이(H-D)를 넘음"),
        (inp.cf_t <= inp.cf_s, "부벽 두께가 부벽 간격보다 큼"),
        (inp.key_h <= 0 or inp.key_x + inp.key_t <= B + 1e-9, "활동방지벽이 저판 밖으로 나감"),
        (inp.cap_h1 <= Hs and inp.cap_h2 <= Hs, "상단보 높이가 벽체 높이보다 큼"),
        (inp.slope_n <= 0 or math.degrees(math.atan(1 / inp.slope_n)) < inp.phi,
         "배면 경사각(1:n)이 내부마찰각 φ보다 커서 토압을 구할 수 없음"),
        (inp.cf_n >= 1, "부벽 주철근 개수는 1 이상"),
    ])
    rep = CalcReport("cfwall", f"2부벽식 PC L형 옹벽 구조계산서 (시행쐐기법) — {inp.project}", inputs=asdict(inp))
    lf = LOAD_FACTORS[inp.load_type]
    rep.needs_input = [v for k, v in SITE_DEPENDENT.items() if k not in inp.confirmed]
    gc, gs = inp.gamma_c, inp.gamma
    r = inp.cf_t / inp.cf_s
    x0 = t + inp.cap_w
    gr = Ground(H, x0, inp.slope_n, inp.slope_h)
    n_cf = max(int(round(inp.length / inp.cf_s)), 1)
    kh = inp.kh

    # ---------------------------------------------------------- 1. 설계조건
    s1 = rep.section("1", "설계조건")
    it = rep.item
    it(s1, "구조물 형식", f"{n_cf}부벽식 프리캐스트 L형 옹벽 (PC 1개 L={inp.length:g} m)")
    it(s1, "하중 타입", lf["label"])
    it(s1, "적용 기준", "KDS 11 80 (옹벽), KDS 14 20 (콘크리트), 옹벽표준도작성연구보고서(1998), "
       + ("KDS 47" if inp.load_type == "rail" else "KDS 24"))
    it(s1, "토압 산정", "시행쐐기법 (상시·지진시, 가상배면)")
    it(s1, "전체 높이 H / 벽체 높이 Hs", f"{H:.3f} / {Hs:.3f}", "m", "Hs = H - D")
    it(s1, "저판 폭 B / 두께 D", f"{B:.3f} / {D:.3f}", "m")
    it(s1, "벽체 두께 t", t, "m")
    it(s1, "부벽 두께 / 간격 / 높이 / 하단 길이", f"{inp.cf_t:g} / {inp.cf_s:g} / {inp.cf_h:g} / {inp.cf_len:g}", "m")
    it(s1, "상단보 폭 / 높이", f"{inp.cap_w:g} / {inp.cap_h1:g}~{inp.cap_h2:g}", "m")
    it(s1, "활동방지벽 위치 / 두께 / 높이", f"{inp.key_x:g} / {inp.key_t:g} / {inp.key_h:g}", "m")
    it(s1, "저판 PC 구간 / 현장타설 구간", f"{inp.pc_len:g} / {max(B - inp.pc_len, 0):g}", "m")
    it(s1, "배면 경사 / 사면 높이", f"1 : {inp.slope_n:g} / {inp.slope_h:g}" if inp.slope_n > 0 else "수평", "m")
    it(s1, "콘크리트 fck (PC / 현타) / 철근 fy", f"{inp.fck:.0f} / {inp.fck_cip:.0f} / {inp.fy:.0f}", "MPa")
    it(s1, "콘크리트 단위중량 γc", gc, "kN/m³")
    it(s1, "뒷채움 γ / φ", f"{gs} / {inp.phi}", "kN/m³, °")
    it(s1, "기초지반 φ₂ / c / tanφB", f"{inp.phi_b} / {inp.c} / {inp.mu}")
    it(s1, "허용지지력 qa", inp.qa, "kN/m²")
    it(s1, "과재하중 q (지진시 비율)", f"{inp.q} ({inp.q_seismic_ratio:g})", "kN/m²")
    it(s1, "수평지진계수 kh", kh)
    it(s1, "하중계수 D / EV / EH / LS", f"{lf['D']} / {lf['EV']} / {lf['EH']} / {lf['LS']}")

    # ---------------------------------------------------------- 2. 하중
    s2 = rep.section("2", "하중 산정")
    h, w, h1, h2 = inp.haunch, inp.cap_w, inp.cap_h1, inp.cap_h2
    conc = [  # (번호, 이름, 면적 m²/m, x, y)
        ("①", "벽체", t * Hs, t / 2, D + Hs / 2),
        ("②", "부벽", 0.5 * inp.cf_h * inp.cf_len * r, t + inp.cf_len / 3, D + inp.cf_h / 3),
        ("③", "저판", B * D, B / 2, D / 2),
    ]
    if h > 0:
        conc.append(("④", "헌치", 0.5 * h * h * (1 - r), t + h / 3, D + h / 3))
    if w > 0 and h1 + h2 > 0:
        conc.append(("⑤", "상단보", (h1 + h2) / 2 * w, t + w * (h1 + 2 * h2) / (3 * (h1 + h2)),
                     H - (h1 * h1 + h1 * h2 + h2 * h2) / (3 * (h1 + h2))))
    if inp.key_h > 0:
        conc.append(("⑥", "활동방지벽", inp.key_t * inp.key_h, inp.key_x + inp.key_t / 2, -inp.key_h / 2))
    Wc = [(no, nm, gc * a, x, y) for no, nm, a, x, y in conc]
    for no, nm, wv, x, y in Wc:
        it(s2, f"자중 {no} {nm}", wv, "kN/m", f"γc×면적 (부벽은 ×tc/s={r:.3f}), x={x:.3f}, y={y:.3f} m")
    # 뒷채움 흙: 뒷굽 위 지표까지 기둥 - 콘크리트(부벽·헌치·상단보)
    n = 400
    dx = (B - t) / n
    As_ = Mx = My = 0.0
    for i in range(n):
        x = t + (i + 0.5) * dx
        hcol = gr.y(x) - D
        As_ += hcol * dx
        Mx += hcol * dx * x
        My += hcol * dx * (D + hcol / 2)
    for no, nm, a, x, y in conc:
        if no in ("②", "④", "⑤"):
            As_ -= a
            Mx -= a * x
            My -= a * y
    Ws, xs, ys = gs * As_, Mx / As_, My / As_
    it(s2, "뒷채움 흙 (뒷굽 위)", Ws, "kN/m", f"γ×(지표까지 기둥 - 부벽·헌치·상단보), x={xs:.3f}, y={ys:.3f} m")
    lq = mq = 0.0
    for i in range(n):
        x = t + (i + 0.5) * dx
        if gr.flat(x):
            lq += dx
            mq += dx * x
    Wq = inp.q * lq
    xq = mq / lq if lq > 0 else B
    it(s2, "과재하중 (뒷굽 위 평탄부)", Wq, "kN/m", f"q × 평탄부 길이 {lq:.3f} m, x={xq:.3f} m")

    beta_v = gr.slope_deg(B)
    dn = inp.delta_n if inp.delta_n >= 0 else beta_v
    de = inp.delta_e if inp.delta_e >= 0 else beta_v
    dn, de = min(dn, inp.phi), min(de, inp.phi)
    it(s2, "가상배면 지표 경사각 β", beta_v, "°", "가상배면에 작용할 때 벽면마찰각 δ = β (지침)")
    wn = trial_wedge(gr, B, 0.0, gs, inp.q, inp.phi, dn)
    it(s2, "[상시] 쐐기각 α / 쐐기 중량 W", f"{wn['alpha']:.1f}° / {wn['W']:.3f} kN/m", "",
       "W = 쐐기 흙 + 평탄부 과재하중")
    it(s2, "[상시] 가상배면 높이 H'", wn["H"], "m")
    it(s2, "[상시] 주동토압 Pa", wn["P"], "kN/m", f"W·sin(α-φ)/cos(α-φ-δ), δ={dn:.3f}°", "시행쐐기법")
    it(s2, "[상시] Ka / Kah / Kav", f"{wn['K']:.3f} / {wn['Kh']:.3f} / {wn['Kv']:.3f}", "", "Ka=2Pa/(γH'²)")
    it(s2, "[상시] 수평토압 Pah / 연직토압 Pav", f"{wn['Ph']:.3f} / {wn['Pv']:.3f}", "kN/m",
       f"Pah 작용높이 H'/3={wn['H'] / 3:.3f} m, Pav 작용점 x=B")
    we = None
    if kh > 0:
        we = trial_wedge(gr, B, 0.0, gs, inp.q * inp.q_seismic_ratio, inp.phi, de, kh)
        it(s2, "[지진시] 지진합성각 ω", math.degrees(math.atan(kh)), "°", "tan⁻¹(kh)")
        it(s2, "[지진시] 쐐기각 α / 쐐기 중량 W", f"{we['alpha']:.1f}° / {we['W']:.3f} kN/m", "")
        it(s2, "[지진시] 주동토압 Pae", we["P"], "kN/m", f"W·sin(α-φ+ω)/{{cos(α-φ-δ)·cosω}}, δ={de:.3f}°",
           "시행쐐기법")
        it(s2, "[지진시] Kae / Kaeh / Kaev", f"{we['K']:.3f} / {we['Kh']:.3f} / {we['Kv']:.3f}", "")
        it(s2, "[지진시] 수평토압 Paeh / 연직토압 Paev", f"{we['Ph']:.3f} / {we['Pv']:.3f}", "kN/m",
           f"Paeh 작용높이 H'/2={we['H'] / 2:.3f} m")

    # ---------------------------------------------------------- 3. 안정검토
    s3 = rep.section("3", "안정 검토")
    sumWc = sum(x[2] for x in Wc)
    sumMc = sum(x[2] * x[3] for x in Wc)
    tanb = inp.mu

    def sliding_res(V: float, e: float) -> tuple[float, float, dict]:
        Ae = max(B - 2 * abs(e), 0.0)
        no_key = inp.c * Ae + V * tanb
        if inp.key_h <= 0 or Ae <= 0:
            return no_key, no_key, {"A": Ae}
        A1 = min(inp.key_x, Ae)
        A2 = min(inp.key_t, max(Ae - inp.key_x, 0.0))
        A3 = max(Ae - inp.key_x - inp.key_t, 0.0)
        V1, V2, V3 = (a / Ae * V for a in (A1, A2, A3))
        hu = inp.c * A1 + V1 * math.tan(math.radians(inp.phi_b)) + (V2 + V3) * tanb
        return no_key, hu, {"A": Ae, "A1": A1, "A2": A2, "A3": A3, "V1": V1, "V2": V2, "V3": V3}

    def stability(case: str, wd: dict, q_ratio: float, seismic: bool) -> dict:
        crit = STABILITY_CRITERIA[case]
        tag = "상시" if case == "normal" else "지진시"
        V = sumWc + Ws + Wq * q_ratio + wd["Pv"]
        Mr = sumMc + Ws * xs + Wq * q_ratio * xq + wd["Pv"] * B
        yP = wd["H"] / 2 if seismic else wd["H"] / 3
        Hs_ = wd["Ph"]
        Mo = wd["Ph"] * yP
        if seismic:
            inert = [(kh * x[2], x[4]) for x in Wc] + [(kh * Ws, ys)]
            Hs_ += sum(f for f, _ in inert)
            Mo += sum(f * y for f, y in inert)
        it(s3, f"[{tag}] ΣH / ΣV / ΣMr / ΣMo", f"{Hs_:.3f} / {V:.3f} / {Mr:.3f} / {Mo:.3f}", "kN, kN·m")
        fs_ot = Mr / Mo if Mo > 0 else 99.0
        rep.check(s3, f"[{tag}] 전도 안전율", fs_ot, crit["ot_fs"], ">=", "", "ΣMr / ΣMo", "KDS 11 80")
        e = B / 2 - (Mr - Mo) / V
        rep.check(s3, f"[{tag}] 편심 |e| ≤ B·{crit['ecc']:.3f}", abs(e), B * crit["ecc"], "<=", "m",
                  "e = B/2 - (ΣMr-ΣMo)/ΣV", "KDS 11 80")
        no_key, hu, sl = sliding_res(V, e)
        fs0 = no_key / Hs_ if Hs_ > 0 else 99.0
        fs_sl = hu / Hs_ if Hs_ > 0 else 99.0
        if inp.key_h > 0:
            it(s3, f"[{tag}] 활동 안전율 (활동방지벽 미고려)", fs0, "",
               f"(c·A' + ΣV·tanφB)/ΣH, A'=B-2e={sl['A']:.3f} m")
            it(s3, f"[{tag}] 유효재하폭 A1 / A2 / A3", f"{sl.get('A1', 0):.3f} / {sl.get('A2', 0):.3f} / "
               f"{sl.get('A3', 0):.3f}", "m", "활동방지벽 앞 / 활동방지벽 / 뒤")
            rep.check(s3, f"[{tag}] 활동 안전율 (활동방지벽 고려)", fs_sl, crit["sl_fs"], ">=", "",
                      "Hu=(c·A1+V1·tanφ₂)+(V2+V3)·tanφB, Vi=Ai/A'·ΣV", "KDS 11 80")
        else:
            rep.check(s3, f"[{tag}] 활동 안전율", fs_sl, crit["sl_fs"], ">=", "", "(c·A' + ΣV·tanφB)/ΣH",
                      "KDS 11 80")
        if abs(e) <= B / 6:
            qmax, qmin = V / B * (1 + 6 * abs(e) / B), V / B * (1 - 6 * abs(e) / B)
            how = "ΣV/B(1±6e/B) 사다리꼴"
        else:
            qmax, qmin = 2 * V / (3 * max(B / 2 - abs(e), 1e-6)), 0.0
            how = "2ΣV/{3(B/2-e)} 삼각형"
        it(s3, f"[{tag}] 지반반력 qmax / qmin", f"{qmax:.3f} / {qmin:.3f}", "kN/m²", how)
        rep.check(s3, f"[{tag}] 지지력 qmax ≤ qa", qmax, inp.qa * crit["bearing_factor"], "<=", "kN/m²",
                  how, "KDS 11 50")
        return {"fs_ot": fs_ot, "e": e, "fs_sl": fs_sl, "fs_sl_no_key": fs0, "qmax": qmax, "qmin": qmin,
                "V": V, "H": Hs_, "Mr": Mr, "Mo": Mo}

    st_n = stability("normal", wn, 1.0, False)
    st_e = stability("seismic", we, inp.q_seismic_ratio, True) if we else None

    # ---------------------------------------------------------- 4. 단면검토
    s4 = rep.section("4", "단면 검토")
    EH = lf["EH"]
    l = inp.cf_s
    # 벽체 배면 토압계수 (실제 배면, δ=φ/3 상시, 0 지진시)
    ww = trial_wedge(gr, t, D, gs, inp.q, inp.phi, inp.phi / 3)
    it(s4, "[벽체] 상시 Kah (실제 배면, δ=φ/3)", ww["Kh"], "", f"시행쐐기 α={ww['alpha']:.1f}°")
    wwe = trial_wedge(gr, t, D, gs, inp.q * inp.q_seismic_ratio, inp.phi, 0.0, kh) if kh > 0 else None
    kae_w = wwe["Kh"] if wwe else 0.0
    if wwe:
        it(s4, "[벽체] 지진시 Kaeh (δ=0)", kae_w, "", f"시행쐐기 α={wwe['alpha']:.1f}°")
    kah_w = ww["Kh"]
    # (1) 부벽 구간 벽체: 부벽 사이 연속보 — 벽체 하단 토압강도
    pn, pe = kah_w * gs * Hs, kae_w * gs * Hs
    pu = max(EH * pn, pe)
    it(s4, "[벽체 부벽구간] 토압강도 p (상시 / 지진시)", f"{pn:.3f} / {pe:.3f}", "kN/m²", "Kah·γ·Hs")
    wall_r = design_flexure(s4, rep, "벽체 부벽구간", pu * l * l / 10, pu * l / 2, t, inp.fck, inp.fy,
                            inp.cover_exposed, inp.wall_bar, inp.wall_spacing, ms=pn * l * l / 10)
    rep.item(s4, "[벽체 부벽구간] 단면력 산식", "Mu = p·l²/10, Vu = p·l/2", "", f"l = 부벽간격 {l:g} m")
    # (2) 부벽 위 일반구간: 캔틸레버
    h2c = Hs - inp.cf_h
    wall2 = None
    vu_wall = pu * l / 2
    if h2c > 0.05:
        Mn2 = 0.5 * kah_w * gs * h2c ** 2 * h2c / 3
        Vn2 = 0.5 * kah_w * gs * h2c ** 2
        Me2 = 0.5 * kae_w * gs * h2c ** 2 * h2c / 2 + kh * gc * t * h2c * h2c / 2
        Ve2 = 0.5 * kae_w * gs * h2c ** 2 + kh * gc * t * h2c
        rep.item(s4, "[벽체 일반구간] 캔틸레버 높이", h2c, "m", "Hs - 부벽 높이")
        wall2 = design_flexure(s4, rep, "벽체 일반구간", max(EH * Mn2, Me2), max(EH * Vn2, Ve2), t, inp.fck,
                               inp.fy, inp.cover_exposed, inp.wall_bar, inp.wall_spacing, ms=Mn2)
        vu_wall = max(vu_wall, EH * Vn2, Ve2)
    # 벽체 전체 캔틸레버 모멘트 (뒷굽 모멘트 상한, 옹벽표준도작성연구보고서 1998)
    Mwall_n = 0.5 * kah_w * gs * Hs ** 2 * Hs / 3
    Mwall_e = 0.5 * kae_w * gs * Hs ** 2 * Hs / 2

    # (3) 저판
    xc = t + inp.cf_len
    dv = min(max(D - (inp.cover_soil + bar_dia(inp.base_bar) / 2) / 1000, 0.0), max(B - xc, 0.0))

    def base_forces(f: dict, wd: dict, q_ratio: float, seismic: bool) -> dict:
        V = f["D"] * sumWc + f["EV"] * Ws + f["LS"] * Wq * q_ratio + f["EH"] * wd["Pv"]
        Mr = f["D"] * sumMc + f["EV"] * Ws * xs + f["LS"] * Wq * q_ratio * xq + f["EH"] * wd["Pv"] * B
        Mo = f["EH"] * wd["Ph"] * (wd["H"] / 2 if seismic else wd["H"] / 3)
        if seismic:
            Mo += sum(kh * x[2] * x[4] for x in Wc) + kh * Ws * ys
        qf, e = _reaction(V, Mr, Mo, B)

        def down(x: float) -> float:
            return (f["D"] * gc * D + f["EV"] * gs * (gr.y(x) - D)
                    + (f["LS"] * inp.q * q_ratio if gr.flat(x) else 0.0))

        m = 120
        d1 = (xc - t) / m
        w1 = max((abs(down(t + (i + 0.5) * d1) - qf(t + (i + 0.5) * d1)) for i in range(m)), default=0.0)
        M2 = V2 = 0.0
        if B - xc > 1e-6:
            d2 = (B - xc) / m
            for i in range(m):
                x = xc + (i + 0.5) * d2
                wv = (down(x) - qf(x)) * d2
                if x >= xc + dv:            # 전단 위험단면: 지점(부벽 끝)에서 d 떨어진 곳
                    V2 += wv
                M2 += wv * (x - xc)
            V2 += f["EH"] * wd["Pv"]
            M2 += f["EH"] * wd["Pv"] * (B - xc)
        return {"w1": w1, "M2": M2, "V2": V2, "e": e}

    unit = {"D": 1.0, "EV": 1.0, "EH": 1.0, "LS": 1.0}
    bn, bs = base_forces(lf, wn, 1.0, False), base_forces(unit, wn, 1.0, False)
    be = base_forces(unit, we, inp.q_seismic_ratio, True) if we else {"w1": 0.0, "M2": 0.0, "V2": 0.0}
    w1 = max(bn["w1"], be["w1"])
    rep.item(s4, "[저판 부벽구간] 순하중 강도 w (계수 / 지진시)", f"{bn['w1']:.3f} / {be['w1']:.3f}", "kN/m²",
             "|상재흙·자중·과재 - 지반반력| 최대")
    slab_r = design_flexure(s4, rep, "저판 부벽구간", w1 * l * l / 10, w1 * l / 2, D, inp.fck, inp.fy,
                            inp.cover_soil, inp.slab_bar, inp.slab_spacing, ms=bs["w1"] * l * l / 10)
    heel_r = None
    if B - xc > 1e-6:
        cap_n, cap_e = EH * Mwall_n, Mwall_e
        m2n, m2e = bn["M2"], be["M2"]
        notes = []
        if m2n > cap_n:
            notes.append(f"상시 {m2n:.3f}→{cap_n:.3f}")
            m2n = cap_n
        if m2e > cap_e > 0:
            notes.append(f"지진시 {m2e:.3f}→{cap_e:.3f}")
            m2e = cap_e
        ms2 = min(bs["M2"], Mwall_n)
        rep.item(s4, "[저판 일반구간] 뒷굽 캔틸레버 길이", B - xc, "m", "B - t - 부벽 하단 길이")
        rep.item(s4, "[저판 일반구간] 전단 위험단면", dv, "m", "부벽 끝에서 d 떨어진 곳", "KDS 14 20 22 4.1.1")
        rep.item(s4, "[저판 일반구간] Mu 보정 (Muheel > Muwall → Muwall)",
                 ", ".join(notes) if notes else "보정 없음", "kN·m/m", "", "옹벽표준도작성연구보고서(1998)")
        heel_r = design_flexure(s4, rep, "저판 일반구간(뒷굽)", max(m2n, m2e), max(abs(bn["V2"]), abs(be["V2"])),
                                D, inp.fck, inp.fy, inp.cover_soil, inp.base_bar, inp.base_spacing, ms=ms2)

    # (4) 부벽 (T형보, 저판 위치)
    Pn_cf = 0.5 * kah_w * gs * Hs ** 2 * l
    Mn_cf = Pn_cf * Hs / 3
    in_e = [x for x in Wc if x[0] in ("①", "②", "④")]
    Pe_cf = (0.5 * kae_w * gs * Hs ** 2 + sum(kh * x[2] for x in in_e)) * l
    Me_cf = (0.5 * kae_w * gs * Hs ** 2 * Hs / 2 + sum(kh * x[2] * (x[4] - D) for x in in_e)) * l
    alpha = math.atan2(inp.cf_h, inp.cf_len)
    hcf = (inp.cf_len + t / 2) * math.sin(alpha) * 1000
    dcf = hcf - inp.cover_exposed - bar_dia(inp.cf_bar) / 2
    b_eff = min(inp.cf_s, inp.cf_t + 16 * t, Hs / 4) * 1000
    rep.item(s4, "[부벽] 경사각 α / 유효높이", f"{math.degrees(alpha):.3f}° / {hcf:.1f} mm", "",
             "α=tan⁻¹(부벽높이/하단길이), h=(하단길이+t/2)·sinα")
    rep.item(s4, "[부벽] 수평력 (상시 / 지진시)", f"{Pn_cf:.3f} / {Pe_cf:.3f}", "kN", "벽체 토압 × 부벽간격 (+관성력)")
    cf_r = tbeam_check(s4, rep, "부벽", max(EH * Mn_cf, Me_cf), max(EH * Pn_cf, Pe_cf), b_eff, inp.cf_t * 1000,
                       t * 1000, dcf, inp.fck, inp.fy, inp.cf_bar, inp.cf_n, ms=Mn_cf)

    # (5) 활동방지벽
    key_r = None
    if inp.key_h > 0:
        tp2 = math.tan(math.radians(inp.phi_b))

        def key_force(V: float, Hh: float, e: float) -> float:
            _, hu, sl = sliding_res(V, e)
            if hu <= 0 or "A1" not in sl:
                return 0.0
            return (inp.c * sl["A1"] + sl["V1"] * (tp2 - tanb) + sl["V2"] * tanb) * Hh / hu

        Vf = lf["D"] * sumWc + lf["EV"] * Ws + lf["LS"] * Wq + lf["EH"] * wn["Pv"]
        HTn = key_force(Vf, EH * wn["Ph"], bn["e"])
        HTs = key_force(st_n["V"], st_n["H"], st_n["e"])
        HTe = key_force(st_e["V"], st_e["H"], st_e["e"]) if st_e else 0.0
        HT = max(HTn, HTe)
        rep.item(s4, "[활동방지벽] 수평력 HT (계수 / 사용 / 지진시)", f"{HTn:.3f} / {HTs:.3f} / {HTe:.3f}", "kN/m",
                 "HT={c·A1+V1(tanφ₂-tanφB)+V2·tanφB}·HB/Hu")
        key_r = design_flexure(s4, rep, "활동방지벽", HT * inp.key_h / 2, HT, inp.key_t, inp.fck_cip, inp.fy,
                               inp.cover_soil, inp.key_bar, inp.key_spacing, ms=HTs * inp.key_h / 2)

    # (6) 결합부 (벽체-저판 연직철근 전단마찰)
    as_v = REBAR[inp.dist_bar][0] * 1000 / inp.dist_spacing
    rep.check(s4, f"[결합부] 벽체 연직철근 {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ Vu/(φ·fy·μ)", as_v,
              vu_wall * 1000 / (0.75 * inp.fy * 1.0), ">=", "mm²/m", f"Vu={vu_wall:.3f} kN/m, φ=0.75, μ=1.0",
              "KDS 14 20 22 4.6 (전단마찰)")
    # (7) 배력철근
    rep.check(s4, f"[배력철근] 벽체 연직 {inp.dist_bar}@{inp.dist_spacing:.0f} ≥ 수축·온도 철근", as_v,
              0.0018 * 400 / inp.fy * 1000 * t * 1000, ">=", "mm²/m", "0.0018×400/fy×b×h", "KDS 14 20 50 4.6")

    # ---------------------------------------------------------- 도면/내역 연계 데이터
    cf_area = 0.5 * inp.cf_h * inp.cf_len
    hyp = math.hypot(inp.cf_h, inp.cf_len)
    rise = gr.y(B + 0.2) - H
    rep.geometry = {
        "type": "cfwall", "H": H * 1000, "B": B * 1000, "D": D * 1000, "t": t * 1000,
        "cf_t": inp.cf_t * 1000, "cf_s": inp.cf_s * 1000, "cf_h": inp.cf_h * 1000, "cf_len": inp.cf_len * 1000,
        "haunch": h * 1000, "cap_w": w * 1000, "cap_h1": h1 * 1000, "cap_h2": h2 * 1000,
        "key_x": inp.key_x * 1000, "key_t": inp.key_t * 1000, "key_h": inp.key_h * 1000,
        "pc_len": inp.pc_len * 1000, "slope_n": inp.slope_n, "slope_h": inp.slope_h * 1000,
        "length": inp.length * 1000, "n_cf": n_cf,
        "Htot": H * 1000 + inp.key_h * 1000 + rise * 1000,
        # 단면(일반구간)에 없는 부벽 콘크리트 — 내역에 더한다 (PC 1개당)
        "extra_concrete_m3": cf_area * inp.cf_t * n_cf,
        "extra_form_m2": (2 * cf_area + hyp * inp.cf_t) * n_cf,
    }
    rep.rebar = {
        "cover_soil": inp.cover_soil, "cover_exposed": inp.cover_exposed,
        "wall": {"bar": inp.wall_bar, "spacing": inp.wall_spacing},
        "base": {"bar": inp.base_bar, "spacing": inp.base_spacing},
        "slab": {"bar": inp.slab_bar, "spacing": inp.slab_spacing},
        "key": {"bar": inp.key_bar, "spacing": inp.key_spacing} if inp.key_h > 0 else None,
        "dist": {"bar": inp.dist_bar, "spacing": inp.dist_spacing},
        "cf": {"bar": inp.cf_bar, "n": int(inp.cf_n), "n_cf": n_cf},
    }
    out = rep.to_dict()
    out["key_results"] = {"stability_normal": st_n, "stability_seismic": st_e, "wedge_normal": wn,
                          "wedge_seismic": we, "wall": wall_r, "wall_top": wall2, "slab": slab_r,
                          "heel": heel_r, "counterfort": cf_r, "key": key_r}
    return out
