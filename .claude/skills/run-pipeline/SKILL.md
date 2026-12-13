---
name: run-pipeline
description: 구조계산→도면생성→내역산출→검사를 일괄 실행하고 결과를 요약한다. "계산 돌려줘", "도면 만들어줘", "내역 뽑아줘", 입력값(높이·폭·하중 등)을 주며 실행을 요청할 때 사용.
---

# 일괄 실행

1. 형식 확인: L형 옹벽(`lwall`) / U형 수로(`uflume`), 하중 타입 철도(`rail`)/도로(`road`). 모르면 묻는다.
2. 사용자가 준 값으로 `workspace/params_<이름>.json`을 만든다. 키는 `drawmatch/calc/lwall.py`·`uflume.py`의 Input 데이터클래스 필드명을 쓴다. 단위: 형상 m, 철근 간격·피복 mm.
3. 현장값(γ, φ, c, qa, μ, cb, q, hw, kh)을 사용자가 주지 않았으면 기본값으로 돌리되 결과에 "확인 필요"로 분명히 알린다. 사용자가 확인한 값은 `"confirmed": [키...]`에 넣는다.
4. 프로파일이 있으면 같이 쓴다:
   `python -m drawmatch run --type <형식> --params <json> --length <연장> --profile workspace/profile.json --out workspace/<이름>`
5. `workspace/<이름>/project.json`을 읽어 보고한다:
   - N.G 항목 (값/허용값)과 개선안 (예: 활동 부족 → 저판 폭 증가 또는 전단키)
   - 사용자가 N.G 수정을 원하면 `--auto-fix`로 다시 돌려 수정본을 만든다 (3.안정→4.단면, 현장값은 안 바꿈). `project.json`의 `revision.changes`(전→후)와 `unresolved`(미해결·이유)를 보고한다
   - 기존 계산서에서 시작하면 먼저 `python -m drawmatch import <파일>`로 인식값·전체 치수(못 찾음·불일치)를 확인하고, `run --from <파일>`로 실행한다
   - 도면 표준 적용률 %, 도면↔계산서·내역 일치율 % (100% 미만이면 원인)
   - PC 개수, 공사비 합계 (예시 단가임을 명시)
   - 생성 파일 경로 (계산서 xlsx, 일반도 dxf/png, 내역서 xlsx)
6. 일반도 PNG를 사용자에게 보낸다.
7. 판정은 참고용이며 설계자 확인이 필요하다고 한 줄 덧붙인다.
