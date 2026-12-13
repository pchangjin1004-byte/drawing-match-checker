"""대시보드 표시용 메타 (형식 이름, 선택형 입력)."""
from .piles import H_PILES

KIND_NAMES = {"lwall": "L형 옹벽", "uflume": "U형 수로", "pcbox": "PC 박스", "vwall": "직벽식 옹벽",
              "cpole": "전철주 기초", "walkway": "안전점검로", "platform": "저·고상홈 기초",
              "cfwall": "2부벽식 옹벽"}
CHOICES = {"pile": list(H_PILES), "platform_type": {"low": "저상홈", "high": "고상홈"},
           "use_helical": {"true": "사용", "false": "미사용"}}


def site_keys(kind: str) -> list[str]:
    """형식별 현장 확인 필요 입력 키 (계산 모듈의 SITE_DEPENDENT)."""
    import importlib
    mod = {"platform": "lwall"}.get(kind, kind)
    return list(importlib.import_module(f"drawmatch.calc.{mod}").SITE_DEPENDENT)


# 입력 항목 표시정보: (라벨, 단위, 그룹, 현장값 여부)
FIELD_META = {
    "project": ("공사명", "", "일반", False), "load_type": ("하중 타입", "", "일반", False),
    "H": ("전체 높이 H", "m", "형상", False), "t_top": ("벽체 상단 두께", "m", "형상", False),
    "t_bot": ("벽체 하단 두께", "m", "형상", False), "B": ("저판 폭 B", "m", "형상", False),
    "toe": ("앞굽 길이", "m", "형상", False), "D": ("저판 두께 D", "m", "형상", False),
    "W_in": ("내폭", "m", "형상", False), "Hw": ("내측 높이", "m", "형상", False),
    "tw": ("측벽 두께", "m", "형상", False), "tb": ("저판 두께", "m", "형상", False),
    "length": ("PC 1개 길이", "m", "형상", False),
    "fck": ("콘크리트 fck", "MPa", "재료", False), "fy": ("철근 fy", "MPa", "재료", False),
    "gamma_c": ("콘크리트 단위중량", "kN/m³", "재료", False),
    "gamma": ("흙 단위중량 γ", "kN/m³", "지반·하중", True), "gamma_sat": ("포화 단위중량", "kN/m³", "지반·하중", True),
    "phi": ("내부마찰각 φ", "°", "지반·하중", True), "c": ("점착력 c", "kPa", "지반·하중", True),
    "beta": ("배면 경사 β", "°", "지반·하중", False), "qa": ("허용지지력 qa", "kN/m²", "지반·하중", True),
    "mu": ("저판 마찰계수 μ", "", "지반·하중", True), "cb": ("저판 부착력 cb", "kPa", "지반·하중", True),
    "q": ("상재하중 q", "kN/m²", "지반·하중", True), "hw": ("지하수위 (저판 하면 위)", "m", "지반·하중", True),
    "kh": ("수평지진계수 kh", "", "지반·하중", True), "q_seismic_ratio": ("지진시 상재 비율", "", "지반·하중", False),
    "cover_soil": ("피복 (흙 접함)", "mm", "철근", False), "cover_exposed": ("피복 (노출)", "mm", "철근", False),
}
FIELD_META.update({
    # PC 박스
    "Wi": ("내폭", "m", "형상", False), "Hi": ("내공 높이", "m", "형상", False),
    "tt": ("상부 슬래브 두께", "m", "형상", False), "haunch": ("헌치", "m", "형상", False),
    "Hc": ("토피", "m", "지반·하중", True), "w_pave": ("포장/도상 하중", "kN/m²", "지반·하중", False),
    "P_live": ("활하중 (도로 후륜/철도 축중)", "kN", "지반·하중", True), "impact": ("충격계수", "", "지반·하중", True),
    "defl_limit": ("처짐 목표", "mm", "지반·하중", False),
    # 직벽식
    "De": ("H-PILE 근입깊이", "m", "형상", True), "tp": ("PC 벽판 두께", "m", "형상", False),
    "panel_embed": ("벽판 근입", "m", "형상", False), "spacing": ("H-PILE 간격", "m", "형상", False),
    "pile": ("H-PILE 규격", "", "형상", False), "fa_steel": ("강재 허용휨응력", "MPa", "재료", False),
    "N": ("지반 N값", "", "지반·하중", True), "disp_limit": ("허용 두부변위", "mm", "지반·하중", True),
    # 전철주 기초
    "M0": ("전철주 반력 모멘트 M0", "kN·m", "하중", True), "H0": ("전철주 반력 수평력 H0", "kN", "하중", True),
    "V0": ("전철주 연직력 V0", "kN", "하중", False), "pole_h": ("전주 높이", "m", "하중", False),
    "pole_b": ("전주 폭", "m", "하중", False), "wind": ("설계 풍압", "kN/m²", "하중", True),
    "L": ("기초 길이 L (선로방향)", "m", "형상", False), "top_proj": ("지표 위 돌출", "m", "형상", False),
    "passive_ratio": ("수동토압 감소계수", "", "지반·하중", False),
    # 점검로
    "Lc": ("캔틸레버 길이", "m", "형상", False), "t_root": ("고정단 두께", "m", "형상", False),
    "t_tip": ("끝단 두께", "m", "형상", False), "back_h": ("부착판 높이", "m", "형상", False),
    "back_t": ("부착판 두께", "m", "형상", False), "w_finish": ("마감/그레이팅", "kN/m²", "하중", False),
    "q_crowd": ("군집하중", "kN/m²", "하중", True), "rail_h": ("난간 수평하중", "kN/m", "하중", False),
    "rail_height": ("난간 높이", "m", "하중", False), "defl_ratio": ("처짐 한계 L/", "", "하중", False),
    "n_anchor": ("앵커 수 (PC 1개)", "본", "앵커", False), "anchor_z": ("앵커 상하 간격", "m", "앵커", False),
    "Ta": ("앵커 허용인장 (제품)", "kN", "앵커", True), "Va": ("앵커 허용전단 (제품)", "kN", "앵커", True),
    # 승강장
    "platform_type": ("승강장 형식", "", "일반", False),
    # 헬리컬파일
    "use_helical": ("헬리컬파일 보강", "", "헬리컬파일", False), "hp_count": ("말뚝 수 (1개소)", "본", "헬리컬파일", False),
    "hp_per_row": ("열별 본수 (PC 1개, 2열)", "본", "헬리컬파일", False), "hp_edge": ("끝단~말뚝 중심", "m", "헬리컬파일", False),
    "hp_shaft_d": ("강관 외경", "mm", "헬리컬파일", False), "hp_shaft_t": ("강관 두께", "mm", "헬리컬파일", False),
    "hp_fy": ("강관 fy", "MPa", "헬리컬파일", False), "hp_helix": ("헬릭스 직경 (아래부터, 쉼표)", "mm", "헬리컬파일", False),
    "hp_helix_spacing": ("헬릭스 간격", "m", "헬리컬파일", False), "hp_length": ("근입 길이", "m", "헬리컬파일", False),
    "hp_head_depth": ("말뚝 두부 깊이", "m", "헬리컬파일", False), "hp_disp_limit": ("허용 수평변위", "mm", "헬리컬파일", False),
    "hp_gwl_depth": ("지하수위 깊이 (0=없음)", "m", "헬리컬파일", True),
})
for k in ("stem", "heel", "toe", "dist", "wall", "slab", "slab_top", "out", "in", "panel", "main"):
    name = {"stem": "벽체 주철근", "heel": "뒷굽 주철근", "toe": "앞굽 철근", "dist": "배력철근",
            "wall": "측벽 주철근", "slab": "저판 하면", "slab_top": "저판 상면", "out": "외측(우각부) 주철근",
            "in": "내측(중앙) 주철근", "panel": "벽판 수평 주철근", "main": "주철근"}[k]
    FIELD_META[f"{k}_bar"] = (f"{name} 규격", "", "철근", False)
    FIELD_META[f"{k}_spacing"] = (f"{name} 간격", "mm", "철근", False)
FIELD_META.update({
    # 2부벽식 옹벽
    "t_wall": ("벽체 두께", "m", "형상", False), "cf_t": ("부벽 두께", "m", "형상", False),
    "cf_s": ("부벽 간격", "m", "형상", False), "cf_h": ("부벽 높이 (저판 상면부터)", "m", "형상", False),
    "cf_len": ("부벽 하단 길이 (벽체 배면부터)", "m", "형상", False),
    "cap_w": ("상단보 폭", "m", "형상", False), "cap_h1": ("상단보 높이 (벽체 쪽)", "m", "형상", False),
    "cap_h2": ("상단보 높이 (배면 쪽)", "m", "형상", False),
    "key_x": ("활동방지벽 위치 (전면부터)", "m", "형상", False), "key_t": ("활동방지벽 두께", "m", "형상", False),
    "key_h": ("활동방지벽 높이 (0=없음)", "m", "형상", False), "pc_len": ("저판 PC 구간 길이", "m", "형상", False),
    "slope_n": ("배면 경사 1:n (0=수평)", "", "지반·하중", False), "slope_h": ("사면 높이", "m", "지반·하중", False),
    "fck_cip": ("현장타설 fck (활동방지벽)", "MPa", "재료", False),
    "phi_b": ("기초지반 내부마찰각 φ₂", "°", "지반·하중", True),
    "delta_n": ("가상배면 벽면마찰각 δ 상시 (-1=β)", "°", "지반·하중", False),
    "delta_e": ("가상배면 벽면마찰각 δ 지진시 (-1=β)", "°", "지반·하중", False),
    "base_bar": ("저판 상면 주철근 규격", "", "철근", False), "base_spacing": ("저판 상면 주철근 간격", "mm", "철근", False),
    "key_bar": ("활동방지벽 철근 규격", "", "철근", False), "key_spacing": ("활동방지벽 철근 간격", "mm", "철근", False),
    "cf_bar": ("부벽 주철근 규격", "", "철근", False), "cf_n": ("부벽 주철근 개수 (부벽 1개당)", "개", "철근", False),
})

# 형식마다 뜻이 다른 키의 표시 이름
KIND_FIELD_META = {
    "cfwall": {
        "mu": ("저판 마찰계수 tanφB", "", "지반·하중", True), "c": ("기초지반 점착력 c", "kPa", "지반·하중", True),
        "q": ("과재하중 q (사하중+활하중)", "kN/m²", "지반·하중", True),
        "q_seismic_ratio": ("지진시 과재하중 비율", "", "지반·하중", False),
        "wall_bar": ("벽체 수평 주철근 규격", "", "철근", False), "wall_spacing": ("벽체 수평 주철근 간격", "mm", "철근", False),
        "slab_bar": ("저판 길이방향 주철근 규격", "", "철근", False),
        "slab_spacing": ("저판 길이방향 주철근 간격", "mm", "철근", False),
        "dist_bar": ("배력철근 (벽체 연직·저판 하면) 규격", "", "철근", False),
        "dist_spacing": ("배력철근 간격", "mm", "철근", False),
    },
}


def field_meta(kind: str | None = None) -> dict:
    """형식별 입력 항목 표시정보 (공통 + 형식 전용 이름)."""
    return FIELD_META | KIND_FIELD_META.get(kind or "", {})
