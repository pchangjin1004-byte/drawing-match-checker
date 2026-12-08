"""명령줄 도구: python -m drawmatch <명령> ..."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .standards import Profile


def _load_json(path: str | None) -> dict:
    return json.loads(Path(path).read_text("utf-8")) if path else {}


def cmd_run(a):
    from .project import run_project
    s = run_project(a.type, _load_json(a.params), a.out, Profile.load(a.profile) if a.profile else None,
                    a.length, _load_json(a.prices) or None, preview=not a.no_preview)
    c = s["calc"]["summary"]
    print(f"[구조계산] {c['count_ok']}/{c['count']} O.K" + (f", N.G {c['count_ng']}건" if c["count_ng"] else ""))
    for ng in c["ng"]:
        print(f"   N.G  {ng['name']}: {ng['value']} {ng['op']} {ng['limit']} {ng['unit']}")
    print(f"[도면] 축척 1:{s['drawing']['scale']:.0f}, 표준 적용률 {s['compliance']['rate']}%")
    print(f"[일치검사] 도면↔계산서·내역 {s['match']['rate']}%")
    print(f"[내역] {s['quantities']['n_pc']}{s['quantities'].get('unit', '개')}, 합계 {s['quantities']['total']:,.0f} 원 (예시 단가)")
    if s["calc"]["needs_input"]:
        print("[확인 필요 현장값] " + ", ".join(s["calc"]["needs_input"]))
    print("출력:", ", ".join(str(Path(a.out) / f) for f in s["files"].values() if f))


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
    r.add_argument("--type", choices=sorted(__import__("drawmatch.calc", fromlist=["CALCULATORS"]).CALCULATORS), default="lwall")
    r.add_argument("--params", help="입력값 JSON 파일")
    r.add_argument("--prices", help="단가 JSON 파일")
    r.add_argument("--profile", help="작도 프로파일 JSON")
    r.add_argument("--length", type=float, default=20.0, help="시공 연장 m")
    r.add_argument("--out", default="workspace/out")
    r.add_argument("--no-preview", action="store_true")
    r.set_defaults(fn=cmd_run)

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
