---
name: design-review
description: 설계 검토 — 원본 자료부터 독립 검증해 계산서/도면/집계/견적 차이표와 HOLD 목록을 만든다. 사용자가 /design-review로 직접 부를 때만 사용.
disable-model-invocation: true
---
# 설계 검토 (HOLD · 독립 검증)

규칙은 CLAUDE.md '설계 검토 규칙'을 따른다. 승인본은 만들지 않는다 — 결과는 항상 HOLD.

1. **입력 정리**: 원본(계산서·도면·내역서·설계 입력 JSON)은 읽기 전용. JSON이면 `python -m drawmatch run --params in.json …`(null → HOLD), 계산서면 `--from x.pdf`
2. **실행**: `python -m drawmatch run --type <형식> … --out workspace/review` → 요약의 [HOLD]·[DXF] 줄 확인
3. **분야 검토**: 에이전트 structural · geotechnical · rebar · cad · cost 에 각자 분야를 맡긴다 (필요한 것만)
4. **독립 검증**: independent-review 에이전트로 주요 항목 재계산 → 차이표
5. **형식별 확인**
   - 2부벽·L/역L: 활동·전도·지지력, 휨·전단·균열. 활동 N.G면 활동방지벽 대안. 전체안정·변위·정착은 미구현 → HOLD
   - H파일 직벽(vwall): 토압·수압·차량하중, 근입(βDe)·두부변위·강재 응력·PC 패널. **N값만으로 지반정수 확정 금지**. 연결부 미구현 → HOLD
   - 모든 형식: 제작·탈형·인양·적치·운반·설치 단계, 배수불량, 적용 지진 조건 — 미구현이면 HOLD 목록에
6. **보고**: 차이표, HOLD 목록(입력/미구현/검증 필요), 실제 CAD 열기 확인 필요, 기준 판·조항 확인 필요
7. **학습**: 이번 검토에서 나온 실수를 `python -m drawmatch lessons --add …`로 기록, `lessons --drill`로 재발 확인

판정은 참고용이며 최종 책임은 설계자 확인이 필요하다.
