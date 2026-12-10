"""구조계산 공통: 재료, 철근표, 하중계수(철도/도로), 판정기준, 토압, 단면설계 (KDS 14 20 강도설계법).

단위: kN, m, MPa (철근 직경·피복은 mm)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

GAMMA_W = 9.81  # 물 단위중량 kN/m3

# 이형철근 공칭단면적(mm2), 단위중량(kg/m)
REBAR = {
    "D10": (71.33, 0.560), "D13": (126.7, 0.995), "D16": (198.6, 1.56),
    "D19": (286.5, 2.25), "D22": (387.1, 3.04), "D25": (506.7, 3.98),
    "D29": (642.4, 5.04), "D32": (794.2, 6.23),
}


def bar_dia(name: str) -> float:
    return float(name.upper().lstrip("D"))


# 하중계수 — 철도/도로 전환. 현장/발주처 기준과 다르면 입력값으로 덮어쓴다.
LOAD_FACTORS = {
    "road": {"label": "도로 (KDS 24 / KDS 14 20)", "D": 1.25, "EV": 1.35, "EH": 1.5, "LS": 1.75, "WA": 1.0},
    "rail": {"label": "철도 (KDS 47 / KR CODE 2012)", "D": 1.3, "EV": 1.3, "EH": 1.5, "LS": 1.8, "WA": 1.0},
}

# 안정 판정 기준 (KDS 11 80 옹벽 관례값). 입력으로 변경 가능.
STABILITY_CRITERIA = {
    "normal": {"ot_fs": 2.0, "ecc": 1 / 6, "sl_fs": 1.5, "bearing_factor": 1.0},
    "seismic": {"ot_fs": 1.5, "ecc": 1 / 3, "sl_fs": 1.1, "bearing_factor": 1.5},
}


# ---------------------------------------------------------------- 결과 기록
@dataclass
class CalcReport:
    kind: str
    title: str
    sections: list[dict] = field(default_factory=list)
    geometry: dict = field(default_factory=dict)
    rebar: dict = field(default_factory=dict)
    inputs: dict = field(default_factory=dict)
    needs_input: list[str] = field(default_factory=list)
    extras: list[dict] = field(default_factory=list)  # 말뚝·앵커 등 추가 내역 (per_unit: PC 1개/1개소당)

    def section(self, no: str, title: str) -> dict:
        s = {"no": no, "title": title, "items": [], "checks": []}
        self.sections.append(s)
        return s

    @staticmethod
    def item(sec: dict, name: str, value: Any, unit: str = "", formula: str = "", ref: str = "",
             symbol: str = "") -> Any:
        v = round(value, 4) if isinstance(value, float) else value
        sec["items"].append({"name": name, "symbol": symbol, "value": v, "unit": unit,
                             "formula": formula, "ref": ref})
        return value

    @staticmethod
    def check(sec: dict, name: str, value: float, limit: float, op: str = ">=", unit: str = "",
              formula: str = "", ref: str = "") -> bool:
        ok = value >= limit - 1e-9 if op == ">=" else value <= limit + 1e-9
        sec["checks"].append({"name": name, "value": round(value, 3), "limit": round(limit, 3),
                              "op": op, "unit": unit, "ok": bool(ok), "formula": formula, "ref": ref})
        return ok

    def summary(self) -> dict:
        checks = [dict(c, section=s["title"]) for s in self.sections for c in s["checks"]]
        ng = [c for c in checks if not c["ok"]]
        return {"ok": not ng, "count": len(checks), "count_ok": len(checks) - len(ng),
                "count_ng": len(ng), "ng": ng}

    def to_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title, "inputs": self.inputs,
                "sections": self.sections, "summary": self.summary(), "geometry": self.geometry,
                "rebar": self.rebar, "needs_input": self.needs_input,
                "extras": self.extras}


# ---------------------------------------------------------------- 토압
def ka_rankine(phi_deg: float, beta_deg: float = 0.0) -> float:
    """랭킨 주동토압계수 (배면 경사 β)."""
    phi, beta = math.radians(phi_deg), math.radians(beta_deg)
    if beta_deg <= 0:
        return (1 - math.sin(phi)) / (1 + math.sin(phi))
    cb, cp = math.cos(beta), math.cos(phi)
    root = math.sqrt(max(cb * cb - cp * cp, 0.0))
    return cb * (cb - root) / (cb + root)


def k0_jaky(phi_deg: float) -> float:
    return 1 - math.sin(math.radians(phi_deg))


def kae_mononobe(phi_deg: float, kh: float, beta_deg: float = 0.0, delta_deg: float = 0.0) -> float:
    """모노노베-오카베 지진시 주동토압계수 (연직 배면, kv=0)."""
    phi, beta, delta = (math.radians(x) for x in (phi_deg, beta_deg, delta_deg))
    theta = math.atan(kh)
    if phi - beta - theta <= 0:
        raise ValueError("φ-β-θ ≤ 0 : 지진시 토압 계산 불가 (kh 또는 배면경사 확인)")
    num = math.cos(phi - theta) ** 2
    root = math.sqrt(math.sin(phi + delta) * math.sin(phi - beta - theta)
                     / (math.cos(delta + theta) * math.cos(beta)))
    return num / (math.cos(theta) * math.cos(delta + theta) * (1 + root) ** 2)


def lateral_pressure(height: float, gamma: float, k: float, c: float, q: float,
                     hw: float = 0.0, gamma_sat: float | None = None, n: int = 400):
    """깊이방향 수치적분으로 수평력과 저면 기준 모멘트팔을 구한다.

    height: 가상배면 높이(m), hw: 저면 위 지하수위 높이(m)
    반환: dict(P_soil, y_soil, P_q, y_q, P_w, y_w) — y는 저면에서의 작용높이
    """
    gamma_sat = gamma_sat or gamma + 1.0
    dz = height / n
    ps = ms = pq = mq = 0.0
    sv = 0.0
    for i in range(n):
        z = (i + 0.5) * dz              # 상단에서 깊이
        y = height - z                  # 저면에서 높이
        g_eff = (gamma_sat - GAMMA_W) if y < hw else gamma
        sv_mid = sv + g_eff * dz / 2
        sv += g_eff * dz
        p_soil = max(k * sv_mid - 2 * c * math.sqrt(k), 0.0)
        ps += p_soil * dz
        ms += p_soil * dz * y
        pq += k * q * dz
        mq += k * q * dz * y
    pw = 0.5 * GAMMA_W * hw * hw
    return {
        "P_soil": ps, "y_soil": ms / ps if ps else 0.0,
        "P_q": pq, "y_q": mq / pq if pq else 0.0,
        "P_w": pw, "y_w": hw / 3,
    }


# ---------------------------------------------------------------- 단면설계
def design_flexure(sec: dict, rep: CalcReport, label: str, mu: float, vu: float, t: float,
                   fck: float, fy: float, cover_mm: float, bar: str, spacing_mm: float,
                   ms: float | None = None, kappa_cr: float = 210.0) -> dict:
    """폭 1m 단면의 휨·전단·균열 검토. mu kN·m/m, vu kN/m, t m, ms 사용하중 모멘트."""
    b = 1000.0
    db = bar_dia(bar)
    d = t * 1000 - cover_mm - db / 2
    if d <= 0:
        raise ValueError(f"입력값 오류 — [{label}] 피복({cover_mm:.0f} mm)이 두께({t*1000:.0f} mm)보다 커서 유효깊이가 없음")
    as_prov = REBAR[bar][0] * 1000 / spacing_mm
    phi_f, phi_v = 0.85, 0.75
    beta1 = 0.80 if fck <= 40 else max(0.80 - 0.02 * (fck - 40) / 10, 0.70)

    mu_nmm = abs(mu) * 1e6
    rn = mu_nmm / (phi_f * b * d * d)
    disc = 1 - 2 * rn / (0.85 * fck)
    rho = 0.85 * fck / fy * (1 - math.sqrt(disc)) if disc > 0 else 99.0  # 단면 부족
    as_req = rho * b * d
    as_min = max(0.25 * math.sqrt(fck) / fy, 1.4 / fy) * b * d
    as_need = min(max(as_req, as_min), 4 / 3 * as_req) if as_req < as_min else as_req
    as_shrink = 0.002 * b * t * 1000 if fy < 400 else 0.0018 * 400 / fy * b * t * 1000

    a = as_prov * fy / (0.85 * fck * b)
    phi_mn = phi_f * as_prov * fy * (d - a / 2) / 1e6
    c_na = a / beta1
    eps_t = 0.0033 * (d - c_na) / c_na if c_na > 0 else 1.0
    phi_vc = phi_v * (1 / 6) * math.sqrt(fck) * b * d / 1000
    # 사용하중 철근응력 (균열환산단면). ms 미지정 시 2/3fy 근사 (KDS 14 20 30)
    if ms is not None:
        ec = 8500 * (fck + (4 if fck <= 40 else 6 if fck < 60 else 0.1 * fck)) ** (1 / 3)
        n_ratio = 200000 / ec
        rn_ = as_prov / (b * d) * n_ratio
        k = math.sqrt(2 * rn_ + rn_ * rn_) - rn_
        fs = max(abs(ms) * 1e6 / (as_prov * (1 - k / 3) * d), 1.0)
        fs_note = f"fs=Ms/(As·j·d)={fs:.1f} MPa"
    else:
        fs = 2 / 3 * fy
        fs_note = "fs=2/3fy"
    cc = cover_mm  # 순피복(인장철근 표면~콘크리트 표면)
    s_max = min(375 * (kappa_cr / fs) - 2.5 * cc, 300 * (kappa_cr / fs))

    tag = f"[{label}] "
    rep.item(sec, tag + "유효깊이 d", d, "mm", f"t-피복-db/2 = {t*1000:.0f}-{cover_mm:.0f}-{db/2:.1f}")
    rep.item(sec, tag + "계수휨모멘트 Mu", abs(mu), "kN·m/m")
    rep.item(sec, tag + "계수전단력 Vu", abs(vu), "kN/m")
    rep.item(sec, tag + "소요철근량 As,req", as_need, "mm²/m", "ρ=0.85fck/fy(1-√(1-2Rn/0.85fck)), 최소철근 고려",
             "KDS 14 20 20")
    rep.item(sec, tag + f"배근 {bar}@{spacing_mm:.0f}", as_prov, "mm²/m")
    rep.check(sec, tag + "휨강도 φMn ≥ Mu", phi_mn, abs(mu), ">=", "kN·m/m",
              "φAs·fy(d-a/2)", "KDS 14 20 20")
    rep.check(sec, tag + "철근량 As ≥ As,req", as_prov, as_need, ">=", "mm²/m", "", "KDS 14 20 20 4.2")
    rep.check(sec, tag + "인장지배 εt ≥ 0.005", eps_t, 0.005, ">=", "", "0.0033(d-c)/c", "KDS 14 20 20 4.1")
    rep.check(sec, tag + "전단강도 φVc ≥ Vu", phi_vc, abs(vu), ">=", "kN/m",
              "φ(1/6)√fck·bw·d", "KDS 14 20 22")
    if ms is not None:
        rep.item(sec, tag + "사용 모멘트 Ms", abs(ms), "kN·m/m")
    rep.check(sec, tag + "균열 철근간격 s ≤ smax", spacing_mm, s_max, "<=", "mm",
              f"min(375κcr/fs-2.5Cc, 300κcr/fs), {fs_note}, κcr={kappa_cr:.0f}", "KDS 14 20 30 4.2.3")
    return {"d": d, "as_req": as_need, "as_prov": as_prov, "as_shrink": as_shrink,
            "phi_mn": phi_mn, "phi_vc": phi_vc, "s_max": s_max, "fs": fs}


# ---------------------------------------------------------------- 입력 검증
# 0 이상이면 되는 항목 (나머지 수치 항목은 0보다 커야 한다)
NONNEG_FIELDS = {
    "toe", "c", "cb", "q", "hw", "kh", "beta", "q_seismic_ratio", "w_pave", "haunch", "impact",
    "M0", "H0", "V0", "wind", "top_proj", "passive_ratio", "panel_embed", "hp_head_depth", "hp_gwl_depth",
    "w_finish", "rail_h", "Hc", "P_live",
    "slope_n", "slope_h", "key_h", "key_x", "cap_w", "cap_h1", "cap_h2", "pc_len",
}
# -1 = 자동 (예: 가상배면 벽면마찰각 δ = 지표 경사각 β)
AUTO_FIELDS = {"delta_n", "delta_e"}
FIELD_NAMES_KO = {
    "H": "높이 H", "B": "폭 B", "D": "두께/근입 D", "t_top": "벽체 상단 두께", "t_bot": "벽체 하단 두께",
    "fck": "콘크리트 fck", "fy": "철근 fy", "phi": "내부마찰각 φ", "beta": "배면 경사 β", "length": "PC 1개 길이",
    "mu": "마찰계수 μ", "kh": "수평지진계수 kh", "gamma": "흙 단위중량 γ",
}


def validate_input(inp, checks: list[tuple[bool, str]] | None = None) -> None:
    """입력값 검증 — 문제가 있으면 항목을 모두 모아 한국어 ValueError로 알린다."""
    from dataclasses import fields

    errs = []
    for f in fields(inp):
        v = getattr(inp, f.name)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            if f.name.endswith("_bar") and v not in REBAR:
                errs.append(f"{f.name}: 철근 규격 '{v}' 없음 ({', '.join(REBAR)})")
            continue
        if not math.isfinite(v):
            errs.append(f"{FIELD_NAMES_KO.get(f.name, f.name)}: 숫자가 아님")
        elif f.name in AUTO_FIELDS:
            if v < 0 and v != -1:
                errs.append(f"{f.name} = {v}: 0 이상 또는 -1(자동)")
        elif f.name in NONNEG_FIELDS:
            if v < 0:
                errs.append(f"{FIELD_NAMES_KO.get(f.name, f.name)} = {v}: 0 이상이어야 함")
        elif v <= 0:
            errs.append(f"{FIELD_NAMES_KO.get(f.name, f.name)} = {v}: 0보다 커야 함")
    phi = getattr(inp, "phi", None)
    if phi is not None and not (0 < phi < 50):
        errs.append(f"내부마찰각 φ = {phi}: 0~50° 범위여야 함")
    if phi is not None and getattr(inp, "beta", 0) >= (phi or 0) > 0:
        errs.append(f"배면 경사 β = {inp.beta}: φ({phi}°)보다 작아야 함")
    if hasattr(inp, "mu") and not (0 < inp.mu <= 1.5):
        errs.append(f"마찰계수 μ = {inp.mu}: 0~1.5 범위여야 함")
    if hasattr(inp, "kh") and inp.kh >= 0.5:
        errs.append(f"수평지진계수 kh = {inp.kh}: 0.5 미만이어야 함")
    if hasattr(inp, "q_seismic_ratio") and inp.q_seismic_ratio > 1:
        errs.append("지진시 상재 비율: 0~1 범위여야 함")
    if hasattr(inp, "load_type") and inp.load_type not in LOAD_FACTORS:
        errs.append(f"하중 타입 '{inp.load_type}': road 또는 rail")
    if getattr(inp, "fck", 1) > 0 and getattr(inp, "fy", 1) > 0 and inp.fck > 100:
        errs.append(f"콘크리트 fck = {inp.fck}: 100 MPa 이하로 입력")
    for ok, msg in checks or []:
        if not ok:
            errs.append(msg)
    if errs:
        raise ValueError("입력값 오류 — " + "; ".join(errs))
