---
name: check-drawing
description: 도면 검토 — DXF 표준 적용률 검사, 개정 전/후 또는 구조도/시공도 비교(DXF·PDF·이미지), 도면과 계산서·내역 대조. "도면 비교", "차이 찾아줘", "표준 맞는지 봐줘"에 사용.
---

# 도면 검토

- 표준 적용률: `python -m drawmatch check <x.dxf> --profile workspace/profile.json`
  → X 항목마다 기준값/도면값/출처를 표로 정리
- 두 도면 비교: `python -m drawmatch compare <A> <B> --diff workspace/diff.png`
  → A에만/B에만 있는 치수·문자, 레이어별 객체 수 차이를 정리하고 diff.png(빨강=A만, 파랑=B만)를 사용자에게 보낸다
- 도면↔계산서·내역 대조: `drawmatch.match.check_drawing_vs_calc(dxf, calc_result, quantities)` 사용. 계산 결과는 `workspace/<프로젝트>/project.json`의 `calc`, `quantities`
- 이미지 도면은 OCR 엔진(tesseract)이 없으면 시각 비교만 된다고 알린다
- 결과는 "불일치 n건"을 먼저, 그다음 세부 목록 순서로 보고한다
