"""대시보드 표시용 메타 (형식 이름, 선택형 입력)."""
from .piles import H_PILES

KIND_NAMES = {"lwall": "L형 옹벽", "uflume": "U형 수로", "pcbox": "PC 박스", "vwall": "직벽식 옹벽",
              "cpole": "전철주 기초", "walkway": "안전점검로", "platform": "저·고상홈 기초"}
CHOICES = {"pile": list(H_PILES), "platform_type": {"low": "저상홈", "high": "고상홈"},
           "use_helical": {"true": "사용", "false": "미사용"}}


def site_keys(kind: str) -> list[str]:
    """형식별 현장 확인 필요 입력 키 (계산 모듈의 SITE_DEPENDENT)."""
    import importlib
    mod = {"platform": "lwall"}.get(kind, kind)
    return list(importlib.import_module(f"drawmatch.calc.{mod}").SITE_DEPENDENT)
