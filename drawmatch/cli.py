"""명령줄 도구: python -m drawmatch <명령> ..."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .standards import Profile


def _load_json(path: str | None) -> dict:
    return json.loads(Path(path).read_text("utf-8")) if path else {}


def _imported_params(files: list[str], kind: str) -> tuple[dict, dict]:
    from .importer import import_sources
    r = import_sources(files, kind=kind)
    params = {k: v["value"] for k, v in r["params"].items() if v["confidence"] != "check"}
    if r.get("load_type"):
        params["load_type"] = r["load_type"]
    return params, r


def cmd_run(a):
    from .project import run_project
    params = _load_json(a.params)
    from .design_input import from_design_input, is_design_input
    if is_design_input(params):                     # 공통 설계 입력 JSON (스타터 양식)
        try:
            kind, params, info = from_design_input(params)
        except ValueError as e:
            print(f"[오류] {e}")
            return 2
        if a.type and a.type != kind:
            print(f"[주의] --type {a.type} 대신 설계 입력 type {info['type']} → {kind} 사용")
        a.type = kind
        print(f"[설계 입력] {info['type']} → {kind}, 미입력(null) {len(info['null'])}개 HOLD"
              + (f", 미사용 항목: {', '.join(info['unused'])}" if info["unused"] else ""))
    a.type = a.type or "lwall"
    if a.from_files:
        imp, r = _imported_params(a.from_files, a.type)
        params = imp | params          # --params로 준 값이 우선
        print(f"[불러오기] 입력값 {len(imp)}개, 형상 치수 {r['dims']['found']}/{r['dims']['total']} 찾음"
              + (f", 기존 계산서 N.G 줄 {len(r['ng_rows'])}개" if r["ng_rows"] else ""))
    try:
        s = run_project(a.type, params, a.out, Profile.load(a.profile) if a.profile else None,
                        a.length, _load_json(a.prices) or None, preview=not a.no_preview, auto_fix=a.auto_fix)
    except ValueError as e:
        print(f"[오류] 계산할 수 없습니다: {e}")
        return 2
    rev = s.get("revision")
    if rev:
        print(f"[자동 수정] {rev['summary_text']}")
        for u in rev["unresolved"]:
            print(f"   미해결  {u['name']} — {u['reason']}")
    c = s["calc"]["summary"]
    print(f"[구조계산] {c['count_ok']}/{c['count']} O.K" + (f", N.G {c['count_ng']}건" if c["count_ng"] else ""))
    for ng in c["ng"]:
        print(f"   N.G  {ng['name']}: {ng['value']} {ng['op']} {ng['limit']} {ng['unit']}")
    print(f"[도면] 축척 1:{s['drawing']['scale']:.0f}, 표준 적용률 {s['compliance']['rate']}%")
    print(f"[일치검사] 도면↔계산서·내역 {s['match']['rate']}%")
    print(f"[내역] {s['quantities']['n_pc']}{s['quantities'].get('unit', '개')}, 합계 {s['quantities']['total']:,.0f} 원 (예시 단가)")
    if s["calc"]["needs_input"]:
        print("[확인 필요 현장값] " + ", ".join(s["calc"]["needs_input"]))
    g = s.get("gate")
    if g:
        print(f"[{g['status']}] {g['stamp']}")
        for line in g["input_hold"]:
            print(f"   입력  {line}")
        print(f"   미구현 검토 {len(g['limitations'])}건, 검증 필요 {len(g['verify'])}건 — 계산서 'HOLD' 시트 참조")
    dc = s.get("dxf_check")
    if dc:
        print(f"[DXF] {dc.get('version')} ({dc.get('codepage')}) 재읽기 감사 " + ("이상 없음" if dc.get("ok") else f"오류 {dc.get('errors')}건")
              + " — 실제 CAD 열기 확인 필요")
    print("출력:", ", ".join(str(Path(a.out) / f) for f in s["files"].values() if f))


def cmd_lessons(a):
    from . import lessons as L
    if a.add:
        x = L.record(case=a.add, rule=a.rule or "", cause=a.cause or "", category=a.category)
        print(f"[기록] {x['id']} {x['case']}")
    if a.review:
        x = L.review(a.review, not a.wrong)
        print(f"[복습] {x['id']} {'X → 내일 다시' if a.wrong else 'O'} · 다음 복습 {x['next_review']}")
    if a.drill:
        res = L.drill()
        for d in res:
            print(f"{'O' if d['ok'] else 'X 재발'}  {d['id']:<22} {d['case']}" + ("" if d["ok"] else f"  → {d['wrong']}"))
        bad = sum(not d["ok"] for d in res)
        print(f"[연습] 재현 {len(res)}건 중 재발 {bad}건")
        if bad:
            return 1
    if not (a.add or a.review or a.drill):
        items = L.load() if a.all else L.due()
        st = L.stats()
        print(f"[오류 사례] 전체 {st['total']} · 오늘 복습 {st['due']} · 익힘 {st['mastered']}  {st['by_category']}")
        for x in items:
            print(f"\n[{x['id']}] ({x['category']}) {x['case']}")
            print(f"   Q. {x['question']}")
            if a.answers:
                print(f"   A. {x['answer']}\n   규칙: {x['rule']}")
        if items and not a.answers:
            print("\n답과 규칙 보기: --answers · 결과 기록: --review ID [--wrong]")
    L.save(L.load())
    return 0


def cmd_import(a):
    from .importer import learn_alias
    for spec in a.learn or []:
        lab, _, key = spec.partition("=")
        learn_alias(lab, key.strip(), a.kind if a.kind != "auto" else None)
        print(f"[학습] '{lab.strip()}' → {key.strip() or '(삭제)'}")
    if not a.files:
        return
    params, r = _imported_params(a.files, a.kind)
    print(f"[형식] {r['kind']}  [하중] {r['load_type'] or '인식 못 함'}")
    for k, v in r["params"].items():
        print(f"  {'?' if v['confidence'] == 'check' else ' '} {k:14s} {v['value']!s:>10}  {v['note'] or ''}")
    d = r["dims"]
    print(f"[전체 치수] 형상 {d['found']}/{d['total']} 찾음" + (f", 유도 {', '.join(d['derived'])}" if d["derived"] else ""))
    for row in d["rows"]:
        if row["status"] == "못 찾음":
            print(f"   못 찾음  {row['label']} ({row['key']}) — 기본값 {row['value']} 사용")
    for c in d["checks"]:
        print(f"   {'O.K' if c['ok'] else 'N.G'}  {c['name']}: {c['detail']}")
    for n in r["ng_rows"]:
        print(f"[기존 N.G] {n}")
    for u in r["unmatched"][:20]:
        print(f"[인식 못 함] {u['label']} = {u['value']} {u['unit']}  (학습: --learn \"{u['label']}=키\")")
    if a.save:
        Path(a.save).write_text(json.dumps(params, ensure_ascii=False, indent=1), "utf-8")
        print("저장:", a.save)


def cmd_learn(a):
    from .learn import build_profile
    text = a.instructions or ""
    if a.instructions_file:
        text += "\n" + Path(a.instructions_file).read_text("utf-8")
    base = Profile.load(a.profile) if a.profile and Path(a.profile).exists() and not a.reset else None
    prof, rep = build_profile(a.files, text, base)
    prof.save(a.profile)
    print(json.dumps({"learned": rep["learned"], "instructions": rep["instructions"]["rules"],
                      "unparsed": [u["line"] for u in rep["instructions"]["unparsed"]]},
                     ensure_ascii=False, indent=2))
    print(f"프로파일 저장: {a.profile}")


def cmd_check(a):
    from .compliance import check_compliance
    r = check_compliance(a.dxf, Profile.load(a.profile) if a.profile else None)
    for c in r["checks"]:
        print(f"{'O' if c['ok'] else 'X'}  {c['label']:<16} 기준={c['expected']}  도면={c['actual']}  ({c['source']})")
    print(f"적용률 {r['rate']}% ({r['n_ok']}/{r['n']})")
    return 0 if r["rate"] == 100 else 1


def cmd_compare(a):
    from .match import compare_drawings, visual_diff
    r = compare_drawings(a.a, a.b)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    if a.diff:
        v = visual_diff(a.a, a.b, a.diff)
        print(f"시각 비교: 차이 비율 {v['diff_ratio']*100:.2f}% → {v['image']}")
    return 0 if r["identical"] else 1


def cmd_serve(a):
    import uvicorn
    uvicorn.run("drawmatch.web.app:app", host=a.host, port=a.port, reload=False)


def main(argv=None):
    p = argparse.ArgumentParser(prog="drawmatch", description="구조계산·도면학습·도면생성·내역산출·일치검사")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="구조계산→도면→내역→검사 일괄 실행")
    r.add_argument("--type", choices=sorted(__import__("drawmatch.calc", fromlist=["CALCULATORS"]).CALCULATORS), default=None,
                   help="구조물 형식 (기본 lwall, 설계 입력 JSON이면 그 type)")
    r.add_argument("--params", help="입력값 JSON 파일")
    r.add_argument("--prices", help="단가 JSON 파일")
    r.add_argument("--profile", help="작도 프로파일 JSON")
    r.add_argument("--length", type=float, default=20.0, help="시공 연장 m")
    r.add_argument("--out", default="workspace/out")
    r.add_argument("--no-preview", action="store_true")
    r.add_argument("--from", dest="from_files", nargs="+", help="기존 계산서·내역서 파일에서 입력값 불러오기")
    r.add_argument("--auto-fix", action="store_true", help="N.G면 안정→단면 순서로 자동 수정해 수정본 생성")
    r.set_defaults(fn=cmd_run)

    ls = sub.add_parser("lessons", help="오류 사례 복습(간격 반복)·재발 연습·기록")
    ls.add_argument("--all", action="store_true", help="복습일과 상관없이 전체 보기")
    ls.add_argument("--answers", action="store_true", help="답과 규칙도 보기")
    ls.add_argument("--review", metavar="ID", help="복습 결과 기록 (기본 맞힘)")
    ls.add_argument("--wrong", action="store_true", help="--review와 함께: 틀림 → 1일 뒤 다시")
    ls.add_argument("--drill", action="store_true", help="재현 입력으로 실제 코드를 돌려 재발 확인 (재발 시 종료코드 1)")
    ls.add_argument("--add", metavar="사례", help="새 오류 사례 기록")
    ls.add_argument("--rule", help="--add와 함께: 앞으로의 규칙")
    ls.add_argument("--cause", help="--add와 함께: 원인")
    ls.add_argument("--category", default="기타", help="불러오기/계산/도면/내역/기타")
    ls.set_defaults(fn=cmd_lessons)

    im = sub.add_parser("import", help="기존 계산서·내역서에서 입력값 인식·전체 치수 확인 (라벨 학습)")
    im.add_argument("files", nargs="*")
    im.add_argument("--kind", default="auto")
    im.add_argument("--learn", nargs="+", metavar="라벨=키", help="인식 못 한 라벨을 입력 키로 학습 (예: '벽 높이=H')")
    im.add_argument("--save", help="인식한 입력값을 JSON으로 저장 (run --params에 사용)")
    im.set_defaults(fn=cmd_import)

    l = sub.add_parser("learn", help="샘플 도면·지시사항 학습 → 프로파일")
    l.add_argument("files", nargs="*")
    l.add_argument("--instructions", help="지시사항 문장 (줄바꿈/; 구분)")
    l.add_argument("--instructions-file")
    l.add_argument("--profile", default="workspace/profile.json")
    l.add_argument("--reset", action="store_true", help="기존 프로파일 무시")
    l.set_defaults(fn=cmd_learn)

    c = sub.add_parser("check", help="DXF 도면 표준 적용률 검사")
    c.add_argument("dxf")
    c.add_argument("--profile")
    c.set_defaults(fn=cmd_check)

    m = sub.add_parser("compare", help="두 도면 비교 (DXF/PDF/이미지)")
    m.add_argument("a")
    m.add_argument("b")
    m.add_argument("--diff", help="시각 비교 PNG 출력 경로")
    m.set_defaults(fn=cmd_compare)

    s = sub.add_parser("serve", help="웹 대시보드 실행")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)

    a = p.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
