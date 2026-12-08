"""말뚝 공통: H형강 단면표, 수평지반반력계수, Chang 방법 수평 거동, 헬리컬파일 지지력.

단위: kN, m (단면 성질 입력은 cm·mm 표기를 변환해 쓴다)
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# KS D 3502 압연 H형강 (A cm², Ix cm⁴, Zx cm³, 단위중량 kg/m, 높이 mm, 폭 mm)
H_PILES = {
    "H-200x200x8x12": (63.53, 4720, 472, 49.9, 200, 200),
    "H-250x250x9x14": (92.18, 10800, 867, 72.4, 250, 250),
    "H-300x300x10x15": (119.8, 20400, 1360, 94.0, 300, 300),
    "H-350x350x12x19": (173.9, 40300, 2300, 137.0, 350, 350),
    "H-400x400x13x21": (218.7, 66600, 3330, 172.0, 400, 400),
}
E_STEEL = 2.0e8  # kN/m²


def kh_from_n(n_value: float, width_m: float, ei: float, alpha: float = 1.0) -> tuple[float, float]:
    """수평지반반력계수 kh (kN/m³) — 환산재하폭 B_H=√(D/β) 반복 계산 (KDS 11 50 / 도로교 기초).

    E0 = 2800·N (kN/m²), kh0 = α·E0/0.3, kh = kh0·(B_H/0.3)^(-3/4)
    반환: (kh, β)
    """
    e0 = 2800.0 * max(n_value, 1.0)
    kh0 = alpha * e0 / 0.3
    bh = width_m
    kh = beta = 0.0
    for _ in range(50):
        kh = kh0 * (bh / 0.3) ** (-0.75)
        beta = (kh * width_m / (4 * ei)) ** 0.25
        bh_new = math.sqrt(width_m / beta)
        if abs(bh_new - bh) < 1e-6:
            break
        bh = bh_new
    return kh, beta


def chang_free_head(h_load: float, h_arm: float, ei: float, beta: float) -> dict:
    """Chang 방법 (반무한장, 두부 자유). h_load 수평력 kN, h_arm 지표면 위 작용높이 m.

    Mmax = H/(2β)·√((1+2βh)²+1)·exp(-atan(1/(1+2βh)))
    δ_top = H/(3EIβ³)·((1+βh)³ + 1/2), δ_ground = H(1+βh)/(2EIβ³)
    """
    bh = beta * h_arm
    mmax = h_load / (2 * beta) * math.sqrt((1 + 2 * bh) ** 2 + 1) * math.exp(-math.atan(1 / (1 + 2 * bh)))
    d_top = h_load / (3 * ei * beta ** 3) * ((1 + bh) ** 3 + 0.5)
    d_gl = h_load * (1 + bh) / (2 * ei * beta ** 3)
    lm = math.atan(1 / (1 + 2 * bh)) / beta  # 최대모멘트 발생 깊이
    return {"Mmax": mmax, "d_top": d_top, "d_ground": d_gl, "depth_Mmax": lm, "L_req": 3 / beta}


def nq_bearing(phi_deg: float) -> float:
    """지지력계수 Nq = e^(π tanφ)·tan²(45+φ/2)."""
    p = math.radians(phi_deg)
    return math.exp(math.pi * math.tan(p)) * math.tan(math.radians(45) + p / 2) ** 2


@dataclass
class HelicalSpec:
    shaft_d: float = 89.1         # 강관 외경 mm
    shaft_t: float = 6.5          # 두께 mm
    corrosion: float = 1.0        # 부식 두께 mm (외면)
    fy: float = 355.0             # MPa (STK490 상당)
    helix: tuple = (300.0, 350.0)  # 헬릭스 직경 mm (아래→위)
    helix_spacing: float = 1.0    # 헬릭스 간격 m
    length: float = 6.0           # 근입 길이 m (최하단 헬릭스 깊이)
    fs_geo: float = 2.0           # 지반 지지력 안전율
    fs_steel: float = 1.67        # 강재 안전율 (ASD)


def helical_capacity(hp: HelicalSpec, gamma: float, phi: float, c: float, hw_depth: float | None = None,
                     gamma_sat: float | None = None, z0: float = 0.0) -> dict:
    """헬리컬파일 개별 지지 방식 (Individual bearing). 주면마찰은 무시(보수적).

    Qult = Σ A_net,i·(c·Nc + q'_i·Nq),  Nc=9,  인발은 최상단 헬릭스 깊이 ≥ 5D 일 때 같은 값, 미만이면 50%
    """
    nq = nq_bearing(phi)
    gsat = gamma_sat or gamma + 1.0

    def sigma_v(z: float) -> float:
        if hw_depth is None or z <= hw_depth:
            return gamma * z
        return gamma * hw_depth + (gsat - 9.81) * (z - hw_depth)

    ds = hp.shaft_d / 1000
    q_comp = 0.0
    rows = []
    for i, dh in enumerate(hp.helix):
        z = hp.length - i * hp.helix_spacing          # 말뚝 두부에서 깊이
        a = math.pi / 4 * ((dh / 1000) ** 2 - ds ** 2)
        qult = c * 9.0 + sigma_v(z0 + z) * nq          # 지표면에서 깊이로 유효응력
        rows.append({"depth": z, "D": dh, "A": a, "q": qult, "Q": a * qult})
        q_comp += a * qult
    top = rows[-1]
    shallow = top["depth"] < 5 * top["D"] / 1000
    q_tens = q_comp * (0.5 if shallow else 1.0)
    t_eff = hp.shaft_t - hp.corrosion
    d_eff = hp.shaft_d - 2 * hp.corrosion
    a_s = math.pi / 4 * (d_eff ** 2 - (d_eff - 2 * t_eff) ** 2)  # mm²
    i_s = math.pi / 64 * (d_eff ** 4 - (d_eff - 2 * t_eff) ** 4)  # mm⁴
    p_steel = a_s * hp.fy / hp.fs_steel / 1000  # kN
    return {
        "Nq": nq, "helices": rows, "Qu_comp": q_comp, "Qu_tens": q_tens, "shallow_top": shallow,
        "Qa_comp": min(q_comp / hp.fs_geo, p_steel), "Qa_tens": min(q_tens / hp.fs_geo, p_steel),
        "P_steel": p_steel, "EI": E_STEEL * i_s * 1e-12, "A_steel_mm2": a_s, "D_m": d_eff / 1000,
    }


def helical_from_inputs(inp) -> HelicalSpec:
    """Input 데이터클래스의 hp_* 필드 → HelicalSpec."""
    helix = tuple(float(x) for x in str(inp.hp_helix).replace(" ", "").split(",") if x)
    return HelicalSpec(shaft_d=inp.hp_shaft_d, shaft_t=inp.hp_shaft_t, fy=inp.hp_fy, helix=helix,
                       helix_spacing=inp.hp_helix_spacing, length=inp.hp_length)


def helical_checks(rep, sec, inp, p_max: float, p_min: float, h_per_pile: float, label: str = "") -> dict:
    """헬리컬파일 압축·인발·수평 검토를 리포트에 기록."""
    hp = helical_from_inputs(inp)
    gwl = inp.hp_gwl_depth if inp.hp_gwl_depth > 0 else None
    cap = helical_capacity(hp, inp.gamma, inp.phi, inp.c, gwl, getattr(inp, "gamma_sat", None),
                           z0=inp.hp_head_depth)
    it, ck = rep.item, rep.check
    tag = f"[헬리컬파일{label}] "
    it(sec, tag + "규격", f"Φ{hp.shaft_d}×{hp.shaft_t}t, 헬릭스 {', '.join(f'{d:.0f}' for d in hp.helix)} mm, L={hp.length} m")
    it(sec, tag + "지지력계수 Nq", cap["Nq"], "", "e^(πtanφ)·tan²(45+φ/2)")
    for h in cap["helices"]:
        it(sec, tag + f"헬릭스 D{h['D']:.0f} (깊이 {h['depth']:.2f} m)", h["Q"], "kN", "A_net·(9c + q'·Nq)")
    it(sec, tag + "극한 압축지지력 Qu", cap["Qu_comp"], "kN", "Σ 개별 헬릭스 지지력 (주면마찰 무시)")
    it(sec, tag + "강관 허용축력", cap["P_steel"], "kN", "As·fy/1.67 (부식 1mm 공제)")
    if cap["shallow_top"]:
        it(sec, tag + "인발 감소", "최상단 헬릭스 깊이 < 5D → 인발 50% 적용")
    it(sec, tag + "말뚝 최대 / 최소 축력", f"{p_max:.2f} / {p_min:.2f}", "kN")
    ck(sec, tag + "압축 P ≤ Qa", p_max, cap["Qa_comp"], "<=", "kN", "min(Qu/FS, 강재)", "ICC-ES AC358 / KDS 11 50")
    if p_min < 0:
        ck(sec, tag + "인발 T ≤ Qa,t", -p_min, cap["Qa_tens"], "<=", "kN", "min(Qu,t/FS, 강재)", "ICC-ES AC358")
    kh, beta = kh_from_n(inp.N, cap["D_m"], cap["EI"])
    ch = chang_free_head(h_per_pile, 0.0, cap["EI"], beta)
    it(sec, tag + "수평지반반력계수 kh", kh, "kN/m³", "E0=2800N, kh0=E0/0.3, kh=kh0(B_H/0.3)^-3/4")
    ck(sec, tag + "수평변위 δ ≤ δa", ch["d_ground"] * 1000, inp.hp_disp_limit, "<=", "mm",
       "H(1+βh)/(2EIβ³) (Chang)", "KDS 11 50")
    d_eff = cap["D_m"] * 1000
    t_eff = hp.shaft_t - hp.corrosion
    z_s = math.pi / 32 * (d_eff ** 4 - (d_eff - 2 * t_eff) ** 4) / d_eff  # mm³
    ck(sec, tag + "강관 휨응력 ≤ fa", ch["Mmax"] * 1e6 / z_s, hp.fy / 1.67, "<=", "MPa", "Mmax/Z", "KDS 14 31")
    ck(sec, tag + "근입 βL ≥ 3", beta * hp.length, 3.0, ">=", "", "반무한장 가정", "KDS 11 50")
    return {"cap": cap, "beta": beta, "kh": kh, "chang": ch, "spec": hp}


# Input 데이터클래스에 붙여 쓰는 헬리컬파일 필드 기본값
HELICAL_FIELDS = {
    "hp_shaft_d": 89.1, "hp_shaft_t": 6.5, "hp_fy": 355.0, "hp_helix": "300,350",
    "hp_helix_spacing": 1.0, "hp_length": 6.0, "hp_head_depth": 0.0, "hp_disp_limit": 15.0,
    "hp_gwl_depth": 0.0,   # 지표면에서 지하수위 깊이 m (0 = 지하수 없음)
}


def _helical_input_checks(inp) -> list[tuple[bool, str]]:
    """헬리컬파일 입력 검증 항목 (validate_input에 넘김)."""
    if not getattr(inp, "use_helical", False):
        return []
    try:
        helix = [float(x) for x in str(inp.hp_helix).replace(" ", "").split(",") if x]
    except ValueError:
        return [(False, f"헬릭스 직경 '{inp.hp_helix}': 쉼표로 구분한 숫자 (예: 300,350)")]
    t_eff = inp.hp_shaft_t - 1.0
    return [
        (bool(helix), "헬릭스 직경을 1개 이상 입력"),
        (all(h > inp.hp_shaft_d for h in helix), "헬릭스 직경은 강관 외경보다 커야 함"),
        (t_eff > 0 and 2 * t_eff < inp.hp_shaft_d - 2, "강관 두께가 부식 공제(1 mm) 후 남지 않거나 외경에 비해 큼"),
        ((len(helix) - 1) * inp.hp_helix_spacing < inp.hp_length, "헬릭스 배치 길이가 근입 길이를 넘음"),
    ]
