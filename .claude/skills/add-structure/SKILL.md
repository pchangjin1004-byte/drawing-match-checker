---
name: add-structure
description: 새 구조물 형식(PC 박스, 직벽식 옹벽, 2부벽, 점검로, 전철주 기초, 저상홈·고상홈 등)의 구조계산·도면·내역을 추가할 때 사용.
---

# 구조물 형식 추가

L형 옹벽(`lwall.py`)을 본보기로 같은 구조를 따른다.

1. `drawmatch/calc/<형식>.py`
   - `@dataclass <형식>Input` (형상 m, 재료, 현장값, 철근 규격/간격, `confirmed`, `from_dict`)
   - `SITE_DEPENDENT` 사전에 현장값 키와 이름
   - `calc_<형식>(inp)`: `CalcReport`로 섹션 1 설계조건 / 2 하중 / 3 안정 / 4 단면. 단면은 `design_flexure`에 계수모멘트와 사용모멘트(`ms`)를 같이 넘긴다. 하중계수는 `LOAD_FACTORS[inp.load_type]`
   - `rep.geometry`(mm, `type` 필수), `rep.rebar` 채우기
2. `calc/__init__.py`의 `CALCULATORS`, `calc/report.py`의 `KIND_LABEL`에 등록
3. `drawing/rebar.py`: `section_outline`에 외곽 분기, `<형식>_bars` 함수, `bars_for` 분기
4. `drawing/generate.py`: `draw_<형식>` (외곽·철근·`hdim/vdim` 치수·라벨), `KIND_TITLE`, `generate_drawing` 분기
5. `match.py`의 `expected_dims`에 검사할 치수
6. `web/app.py`의 `FIELD_META`에 새 입력 필드 라벨, 대시보드 `#kindSeg`에 버튼
7. 테스트: 손계산 대조 1개, N.G 검출 1개, `run_project` 적용률·일치율 100% 확인
8. `python -m pytest -q` 통과 후 PNG를 렌더해 눈으로 확인하고 사용자에게 보낸다
