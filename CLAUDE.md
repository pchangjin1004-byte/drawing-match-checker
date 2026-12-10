# drawing-match-checker — Claude Code 작업 안내

구조계산 → 도면학습 → 도면생성 → 내역산출 → 일치검사를 하나의 데이터로 잇는 도면 자동화 도구.
사용자는 한국어로 소통하는 토목/구조(PC 구조물) 실무자다. 답변과 UI 문구는 한국어로 쓴다.

## 명령
- 설치: `pip install -r requirements.txt` (미리보기 한글 폰트: `apt-get install -y fonts-nanum`)
- 테스트: `python -m pytest -q` — 변경 후 항상 실행
- 일괄 실행: `python -m drawmatch run --type lwall|cfwall|uflume|pcbox|vwall|cpole|walkway|platform --params p.json --length 40 --out workspace/out` (기존 계산서에서: `--from x.xlsx`, N.G 자동 수정: `--auto-fix`)
- 불러오기 확인: `python -m drawmatch import x.xlsx [--learn "라벨=키"] [--save p.json]`
- 학습: `python -m drawmatch learn samples/*.dxf --instructions-file 지시사항.txt --profile workspace/profile.json`
- 적용률 검사: `python -m drawmatch check x.dxf --profile workspace/profile.json` (100% 아니면 종료코드 1)
- 비교: `python -m drawmatch compare a.dxf b.dxf --diff diff.png`
- 대시보드: `python -m drawmatch serve --port 8000`

## 구조
- `drawmatch/calc/` 구조계산. `common.py`(재료·철근표·하중계수 `LOAD_FACTORS`·판정기준·토압·`design_flexure`), 형식별 `lwall.py` `cfwall.py`(2부벽식, 시행쐐기법 `trial_wedge`) `uflume.py` `pcbox.py` `vwall.py` `cpole.py` `walkway.py` `platform.py`, `frame.py`(골조 강성도법), `piles.py`(H형강표·kh·Chang·헬리컬파일), `calc_meta.py`(대시보드 표시, 형식별 이름 `KIND_FIELD_META`), `report.py`(엑셀). 새 형식은 `calc/__init__.py`의 `CALCULATORS`에 등록
- `drawmatch/drawing/rebar.py` 단면 외곽·철근 배치 — 도면·철근상세표·내역이 **모두 이 데이터를 쓴다** (중복 계산 금지)
- `drawmatch/drawing/generate.py` DXF 작도 (`drawing_spec` + `draw_generic`로 새 형식 추가), `layout.py` 철근 라벨 자동 배치(지시선↔치수선 비교차), `render.py` PNG 미리보기
- `drawmatch/standards.py` 기본 작도 표준과 `Profile` (우선순위: 지시사항 > 학습 > 기본표준)
- `drawmatch/learn.py` 샘플 학습 + 지시사항 해석(`INSTRUCTION_RULES` 정규식 표)
- `drawmatch/importer.py` 기존 계산서·내역서(xlsx·PDF·docx·이미지 OCR·붙여넣은 글)에서 입력값·결과값 인식(`INPUT_PATTERNS`/`RESULT_PATTERNS` 정규식 표, 단위 환산) + 철근 표기·표 머리글·전체 치수 정합(`check_dimensions`)·라벨 학습(`learn_alias`, workspace/import_aliases.json) + `compare_reference`
- `drawmatch/revise.py` N.G 자동 수정(3.안정→4.단면, 설계 변수만 조정·현장값 불변, `run_project(auto_fix=True)` → 수정본 + 수정내역 시트)
- `drawmatch/compliance.py` 표준 적용률, `match.py` 일치검사, `quantity.py` 수량·내역, `project.py` 통합 파이프라인
- `drawmatch/web/` FastAPI + 단일 `static/index.html`
- `workspace/` 실행 산출물 (git 제외)

## 규칙
- 단위: 계산 kN·m·MPa, 도면 mm(1:1). 치수 규칙 값은 출력(종이) mm이고 모형공간에는 축척을 곱한다
- 치수는 반드시 `Drafter.hdim/vdim`으로 그려 치수 스타일 `DM-STD` 하나를 쓴다. 규칙이 바뀌면 프로파일만 고친다
- 현장값(토질정수·상재하중·지하수위·지진계수·파일 조건)은 고정값으로 넣지 않는다. 입력으로 두고 `SITE_DEPENDENT`에 올린다
- 계산 항목은 `CalcReport.item/check`로 기록하고 산식·기준 조항(KDS)을 같이 적는다
- 피복 등 설계값은 지시사항으로 명시된 경우에만 계산 입력을 덮어쓴다 (샘플에서 학습한 값은 참고용)
- 판정은 참고용이며 최종 책임은 설계자 확인이 필요하다는 문구를 결과물에 유지한다
- 내역 단가는 예시값 — 실제 단가를 지어내지 않는다
- 기능을 추가하면 `tests/test_drawmatch.py`에 정상/불일치 검출 테스트를 함께 추가한다

## 프로젝트 스킬 (`.claude/skills/`)
- `/run-pipeline` 계산→도면→내역→검사 일괄 실행과 결과 요약
- `/learn-drawing` 샘플 도면·지시사항 학습
- `/check-drawing` 표준 적용률·도면 비교·도면↔계산서 대조
- `/add-structure` 새 구조물 형식 추가 절차
