"""HOLD 상태와 승인 차단 게이트 (잇츠한강 PC 설계 개발 규칙).

- 현재 산출물은 모두 예비(HOLD) 산출이다. 승인 출력은 항상 차단한다 — 기술자 검토·검증된 엔진 전 시공 사용 금지.
- HOLD 사유는 세 갈래로 기록한다.
  1) 입력 HOLD: 미입력(null) 값, 사용자가 확인하지 않은 현장값 — 임의 보완하지 않고 '기본값으로 예비 계산'임을 표시
  2) 미구현 검토: 형식별로 아직 계산하지 않는 한계상태·시공단계 (계산서에 없는 것을 있는 것처럼 보이지 않게)
  3) 검증 필요: 실제 CAD 열기, 적용 기준 판(版)·조항 원문 확인
"""
from __future__ import annotations

from .calc.calc_meta import field_meta

STATUS = "HOLD"
STAMP = "HOLD — 예비 산출 · 시공 사용 금지 (기술자 검토 전)"

# 모든 형식 공통 미구현 항목
COMMON_LIMITS = [
    "제작·탈형·인양·적치·운반·설치 단계 검토 미구현",
    "인양앵커·인서트·배수홀·연결부 상세 미반영",
    "간격유지철근·철근 가공형상(a,b,c)·절곡·정착길이 집계 미구현 (철근상세표는 길이·본수·중량만)",
]
KIND_LIMITS = {
    "lwall": ["전체안정(사면활동) 미구현", "벽체 변위 검토 미구현"],
    "platform": ["전체안정(사면활동) 미구현", "벽체 변위 검토 미구현"],
    "cfwall": ["전체안정(사면활동) 미구현", "벽체 변위 검토 미구현", "배수불량(배면 수압) 조건 미고려",
               "부벽-벽체·저판 철근 정착 검토 미구현"],
    "uflume": ["균열폭 직접 산정 미구현 (철근간격 규정으로 대체)"],
    "pcbox": ["PC 분절 이음부·전단키 검토 미구현"],
    "vwall": ["수평지반반력계수 kh를 N값 경험식으로 산정 — 지반조사 정수로 확인 필요 (N값만으로 확정 금지)",
              "PC 패널-H파일 연결부(플랜지 걸침) 검토 미구현", "차량 충돌하중 미고려"],
    "cpole": ["전주 접합부(앵커볼트) 검토 미구현"],
    "walkway": ["앵커 제품 허용값은 제조사 자료 확인 필요"],
}
VERIFY = [
    "실제 CAD 프로그램에서 DXF 열기 확인 (자동 재읽기·감사만 수행)",
    "적용 기준 판(版)·조항 원문 확인 (KDS/KCS/발주처 시방서)",
]


def evaluate(result: dict, missing: dict | None = None, dxf_check: dict | None = None) -> dict:
    """계산 결과로 HOLD 사유를 정리한다. missing: 미입력(null)으로 들어와 기본값으로 예비 계산한 {키: 기본값}."""
    kind = result["kind"]
    meta = field_meta(kind)
    missing = dict(missing or {})
    extra = missing.pop("_hold", [])
    input_hold = [f"미입력 → 기본값 {v} 으로 예비 계산: {meta.get(k, (k,))[0]}" for k, v in missing.items()]
    input_hold += list(extra)
    input_hold += [f"현장값 미확인: {n}" for n in result.get("needs_input", [])]
    verify = list(VERIFY)
    if dxf_check and not dxf_check.get("ok", True):
        verify.insert(0, f"DXF 재읽기 감사 오류 {dxf_check.get('errors')}건 — 도면 파일 확인")
    return {"status": STATUS, "approval_allowed": False, "stamp": STAMP,
            "input_hold": input_hold, "limitations": COMMON_LIMITS + KIND_LIMITS.get(kind, []),
            "verify": verify}


def split_missing(Inp, params: dict) -> tuple[dict, dict]:
    """값이 None(미입력)인 키를 빼고 {키: 기본값}으로 돌려준다 — 계산은 기본값으로 하되 HOLD에 올린다."""
    from dataclasses import asdict
    defaults = asdict(Inp())
    extra = list(params.get("_hold") or [])          # 입력 항목이 아닌 HOLD 사유 (예: 기준 판 미지정)
    clean = {k: v for k, v in params.items() if v is not None and not k.startswith("_")}
    missing = {k: defaults.get(k) for k, v in params.items() if v is None and k in defaults}
    if extra:
        missing["_hold"] = extra
    return clean, missing


def approve(*args, **kwargs):
    """승인본 생성은 차단한다 (기술자 서명·검증된 엔진·승인 워크플로 구축 전)."""
    raise RuntimeError("승인 출력 차단: 예비 산출 전용 — 기술자 검토 및 검증된 엔진 구축 전 승인본을 만들 수 없습니다.")
