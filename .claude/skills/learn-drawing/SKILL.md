---
name: learn-drawing
description: 샘플 도면(DXF/PDF/이미지)과 프로젝트 지시사항을 학습해 작도 프로파일에 반영한다. "이 도면 스타일로", "지시사항 반영해줘", 샘플 도면을 올리며 학습을 요청할 때 사용.
---

# 도면학습 · 지시사항 반영

1. 샘플 파일 경로를 확인한다 (DWG는 DXF로 변환을 요청).
2. 지시사항이 있으면 먼저 해석만 해 본다:
   `python -c "from drawmatch.learn import parse_instructions as p; import json,sys; print(json.dumps(p(open(sys.argv[1]).read()),ensure_ascii=False,indent=1))" 지시사항.txt`
3. `unparsed`에 남은 문장이 있으면 사용자에게 보여 준다. 작도 규칙이면 `drawmatch/learn.py`의 `INSTRUCTION_RULES`에 정규식을 추가하고 `tests/test_drawmatch.py::test_instruction_parser`에 사례를 넣는다. 규칙이 아닌 메모면 그대로 둔다.
4. 학습 실행:
   `python -m drawmatch learn <파일들> --instructions-file <지시사항> --profile workspace/profile.json`
   (처음부터 다시 하려면 `--reset`)
5. 학습 결과 표를 보고한다: 규칙 / 값 / 출처(지시사항·학습·기본표준). 샘플끼리 값이 다르면 중앙값을 썼다고 알린다.
6. 검증: 샘플 하나를 `python -m drawmatch check <샘플.dxf> --profile workspace/profile.json`으로 검사하고, 새로 생성한 도면도 검사해 적용률이 100%인지 확인한다. 100%가 아니면 어긋난 항목과 원인을 설명한다.
