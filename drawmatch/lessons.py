"""오류 사례 기록 · 간격 반복 학습 (잇츠한강 규칙: 의식적 연습·능동적 회상·간격 반복·실전 프로젝트).

- 기록: 무엇이 틀렸고(case) 왜(cause) 앞으로 어떻게 하는지(rule). 회상 질문(question)과 답(answer)을 같이 둔다.
- 간격 반복: 복습 간격 1→3→7→14→30→60일. 맞히면 다음 단계, 틀리면 1일로 돌아간다.
- 의식적 연습(drill): 재현 입력(probe)이 있는 사례는 실제 코드로 다시 돌려 같은 실수가 재발하지 않는지 자동 확인한다.
- 자동 기록: 불러오기 라벨 학습(learn_alias), N.G 자동 수정(revise) 결과가 사례로 쌓인다.
저장 위치: workspace/lessons.json (DRAWMATCH_WORKSPACE). 처음 열면 실제 과거 오인식 사례로 채운다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

INTERVALS = [1, 3, 7, 14, 30, 60]

# 실제로 겪은 오인식 사례 (기존 계산서 불러오기). probe 행을 읽었을 때 forbid 값이 나오면 재발이다.
SEED = [
    {"id": "imp-rebar-h", "category": "불러오기",
     "case": "철근 행 '1 단 | : H | 13 | C.T.C 125'에서 옹벽높이 H=13 으로 읽음",
     "cause": "철근 기호 H(SD400 표기)를 높이 라벨 H로 오인",
     "rule": "철근 표기(H13·D13·C.T.C)가 있는 행은 형상 치수로 읽지 않는다",
     "question": "'H | 13 | C.T.C 125' 행의 H는 무엇인가?", "answer": "철근 지름 13mm (H13 = D13), 높이가 아님",
     "probe": {"kind": "cfwall", "rows": ["옹벽높이(H) = | 6.000 | m", "1 단 | : H | 13 | - | C.T.C 125 | = | 1,013.416"],
               "expect": {"H": 6.0}}},
    {"id": "imp-list-no", "category": "불러오기",
     "case": "'내부마찰각 (1) | : | 35.0'에서 φ=1 로 읽음",
     "cause": "OCR로 φ가 (1)로 바뀐 표기를 값으로 오인",
     "rule": "라벨 괄호 안의 한 자리 숫자는 기호(φ 등)로 보고 값은 구분자 뒤에서 찾는다",
     "question": "'내부마찰각 (1) : 35.0'의 φ 값은?", "answer": "35.0°",
     "probe": {"kind": "cfwall", "rows": ["2) 뒷채움 흙의 내부마찰각 (1) | : | 35.0 | °"], "expect": {"phi": 35.0}}},
    {"id": "imp-load-table", "category": "불러오기",
     "case": "하중조합표 '구 분 | D | H | L | E / COMB1 | 1.2 | 1.6' 에서 저판두께 D=1.2, H=1.6 으로 읽음",
     "cause": "하중 기호(D 고정·H 토압·L 활·E 지진)를 단면 치수 머리글로 오인",
     "rule": "COMB·하중계수 표의 D/H/L/E 열은 치수가 아니다",
     "question": "하중조합표의 D 열은 무엇인가?", "answer": "고정하중 계수 (저판 두께 아님)",
     "probe": {"kind": "cfwall", "rows": ["구 분 | D | H | L | E", "COMB1 | 1.2 | 1.6 | 1.6"],
               "expect": {"D": None, "H": None}}},
    {"id": "imp-toe-note", "category": "불러오기",
     "case": "'qmax = 299.632 kN/m² ( 앞 굽 )' 에서 앞굽 길이 toe 를 읽음",
     "cause": "결과 행 끝의 위치 설명 '(앞굽)'을 앞굽 치수 라벨로 오인",
     "rule": "괄호 속 위치 설명(앞굽·뒷굽)은 라벨이 아니다 — 결과값 행은 입력으로 읽지 않는다",
     "question": "'qmax … ( 앞 굽 )'의 '앞굽'은?", "answer": "지반반력이 생기는 위치 설명",
     "probe": {"kind": "cfwall", "rows": ["qmax | = | 299.632 | kN/m² ( 앞 굽 )"], "expect": {"toe": None}}},
    {"id": "imp-surcharge-result", "category": "불러오기",
     "case": "결과표 '과재하중 | 2.340 | 2.190 | 5.125' 에서 상재하중 q=2.34 로 읽음",
     "cause": "하중 결과표(수평력·모멘트)의 행 이름을 입력 라벨로 오인",
     "rule": "입력 q는 '과재 사하중+활하중' 입력 행에서만 읽는다 (값 여러 개인 결과 행 제외)",
     "question": "과재하중 결과 행의 2.340은?", "answer": "상재하중에 의한 수평력 등 결과값 (입력 q 아님)",
     "probe": {"kind": "cfwall", "rows": ["2) 과재 활하중(ql) | : | 13.000 | KN/㎡", "과재하중 | 2.340 | 2.190 | 5.125"],
               "expect": {"q": 13.0}}},
    {"id": "imp-section-table", "category": "불러오기",
     "case": "단면 검토표 'B(mm) | H(mm) | d(mm) / 1000.0 | 150.0' 에서 저판폭 B=1.0, H=0.15 로 읽음",
     "cause": "단면 검토용 단위폭(1000mm)·부재두께 표를 전체 형상 치수로 오인",
     "rule": "단면 검토표의 B·H는 단위폭·부재두께 — 단원(벽체/기초) 두께로만 쓴다",
     "question": "단면 검토표의 B=1000은?", "answer": "단위폭 1m (저판 폭 아님)",
     "probe": {"kind": "cfwall", "rows": ["B(mm) | H(mm) | d(mm) | 피복(mm) | Mu(kN.m)",
                                          "1000.0 | 150.0 | 100.0 | 50.0 | 9.504"], "expect": {"B": None, "H": None}}},
    {"id": "imp-form-length", "category": "불러오기",
     "case": "형식 변환 시 계산서의 '옹벽연장 L'과 PC 구간 길이가 같은 키(length)로 겹쳐 덮어씀",
     "cause": "형식마다 같은 이름 키의 의미가 다름 (단위 연장 vs PC 구간)",
     "rule": "형식 변환(to_cfwall 등)은 키 의미를 대조하고 참고 치수(__)로 따로 둔다",
     "question": "2부벽 PC 구간 길이는 어느 키인가?", "answer": "pc_len (length는 단위 연장)"},
    {"id": "geo-n-only", "category": "계산",
     "case": "N값만 있고 내부마찰각이 없는 입력에서 φ를 경험식으로 정해 계산을 확정할 뻔함",
     "cause": "현장 지반정수 미확인 상태에서 임의 보완",
     "rule": "N값만으로 지반정수를 확정하지 않는다 — 미입력은 HOLD로 남기고 기본값 예비 계산임을 표시",
     "question": "φ=null, N=10 인 입력은 어떻게 처리하나?", "answer": "HOLD: 기본값으로 예비 계산하고 지반조사 정수 요청"},
]


def _path() -> Path:
    return Path(os.environ.get("DRAWMATCH_WORKSPACE", "workspace")) / "lessons.json"


def _today(today=None) -> dt.date:
    if today is None:
        return dt.date.today()
    return today if isinstance(today, dt.date) else dt.date.fromisoformat(str(today))


def load() -> list[dict]:
    p = _path()
    if p.exists():
        return json.loads(p.read_text("utf-8"))
    t = dt.date.today().isoformat()
    return [dict(x, source="seed", created=t, level=0, next_review=t, history=[]) for x in SEED]


def save(lessons: list[dict]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(lessons, ensure_ascii=False, indent=1), "utf-8")


def record(case: str, rule: str, cause: str = "", question: str = "", answer: str = "",
           category: str = "기타", source: str = "", probe: dict | None = None, today=None) -> dict:
    """사례를 기록한다. 같은 case가 있으면 다시 복습 대상으로 돌린다 (재발)."""
    lessons, t = load(), _today(today).isoformat()
    for x in lessons:
        if x["case"] == case:
            x.update(level=0, next_review=t)
            x["history"].append({"date": t, "event": "재발"})
            save(lessons)
            return x
    n = sum(1 for x in lessons if x["id"].startswith("L")) + 1
    item = {"id": f"L{n:03d}", "category": category, "case": case, "cause": cause, "rule": rule,
            "question": question or f"규칙: {rule[:30]}…?", "answer": answer or rule, "source": source,
            "created": t, "level": 0, "next_review": t, "history": []}
    if probe:
        item["probe"] = probe
    lessons.append(item)
    save(lessons)
    return item


def due(today=None) -> list[dict]:
    t = _today(today).isoformat()
    return [x for x in load() if x["next_review"] <= t]


def review(lesson_id: str, ok: bool, today=None) -> dict:
    """능동적 회상 결과를 기록하고 다음 복습일을 정한다."""
    lessons, t = load(), _today(today)
    for x in lessons:
        if x["id"] == lesson_id:
            x["level"] = min(x["level"] + 1, len(INTERVALS) - 1) if ok else 0
            gap = INTERVALS[x["level"]] if ok else INTERVALS[0]
            x["next_review"] = (t + dt.timedelta(days=gap)).isoformat()
            x["history"].append({"date": t.isoformat(), "event": "O" if ok else "X"})
            save(lessons)
            return x
    raise KeyError(f"사례 없음: {lesson_id}")


def drill() -> list[dict]:
    """재현 입력이 있는 사례를 실제로 다시 돌려 재발 여부를 확인한다 (의식적 연습)."""
    from .importer import extract
    out = []
    for x in load():
        pr = x.get("probe")
        if not pr:
            continue
        got = {k: v["value"] for k, v in extract(pr["rows"], kind=pr.get("kind")).get("params", {}).items()}
        bad = {k: got.get(k) for k, want in pr["expect"].items() if got.get(k) != want}
        out.append({"id": x["id"], "case": x["case"], "ok": not bad, "wrong": bad})
    return out


def stats(today=None) -> dict:
    ls, t = load(), _today(today).isoformat()
    return {"total": len(ls), "due": sum(1 for x in ls if x["next_review"] <= t),
            "mastered": sum(1 for x in ls if x["level"] >= 4),
            "by_category": {c: sum(1 for x in ls if x["category"] == c) for c in sorted({x["category"] for x in ls})}}
