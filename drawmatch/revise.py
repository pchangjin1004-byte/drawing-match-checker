"""N.G 자동 수정 — 3.안정검토 → 4.단면검토 순서로 설계 변수(형상·철근)를 단계적으로 조정해 O.K를 만든다.

원칙
- 현장값(토질정수·상재하중·지하수위·지진계수·허용지지력·파일 지반조건)과 하중은 절대 바꾸지 않는다.
  바꾸는 것은 설계자가 정하는 값뿐: 저판 폭·두께, 벽체 두께, 철근 규격·간격, 근입깊이, 말뚝 규격·간격·본수.
- 매 단계 후보 조정을 모두 계산해 보고, 'N.G 부족량 감소 / 비용'이 가장 큰 것 하나를 고른다
  (철근 간격 → 철근 규격 → 두께 → 저판 폭 순으로 싸다).
- 1단계(안정)에서는 안정·말뚝 검토만 보고, 2단계(단면)에서는 단면검토를 보되 1단계 결과가 다시 N.G가 되지 않게 한다.
- 조정으로 해결되지 않는 항목은 그대로 두고 이유를 남긴다. 결과는 참고용이며 설계자 확인이 필요하다.
"""
from __future__ import annotations

from dataclasses import asdict

from .calc import CALCULATORS
from .calc.calc_meta import field_meta, site_keys
from .calc.common import REBAR
from .calc.piles import H_PILES

BARS = list(REBAR)
SPACINGS = [300.0, 250.0, 200.0, 175.0, 150.0, 125.0, 100.0]
PILES = list(H_PILES)

# 형식별 철근 그룹 (접두어 → {prefix}_bar, {prefix}_spacing)
BAR_GROUPS = {
    "lwall": ["stem", "heel", "toe", "dist"], "platform": ["stem", "heel", "toe", "dist"],
    "uflume": ["wall", "slab", "slab_top", "dist"], "pcbox": ["out", "in", "dist"],
    "vwall": ["panel", "dist"], "cpole": ["main", "dist"], "walkway": ["main", "dist"],
    "cfwall": ["wall", "base", "slab", "key", "dist"],
}
# 형식별 형상 조정: (키, 증분, 한계, 비용, 조건) — 조건은 입력 dict를 받아 이 조정을 쓸지 정한다
GEOM_MOVES = {
    "lwall": [("B", 0.1, 12.0, 4.0, None), ("t_bot", 0.05, 1.2, 3.0, None), ("D", 0.05, 1.2, 3.0, None),
              ("toe", 0.1, 4.0, 4.0, lambda p: p.get("toe", 0) > 0)],
    "platform": [("B", 0.1, 6.0, 4.0, None), ("t_bot", 0.05, 0.8, 3.0, None), ("D", 0.05, 0.8, 3.0, None),
                 ("hp_length", 0.5, 15.0, 3.0, lambda p: p.get("use_helical")),
                 ("hp_per_row", 1, 3, 5.0, lambda p: p.get("use_helical"))],
    "uflume": [("tw", 0.025, 0.5, 3.0, None), ("tb", 0.025, 0.6, 3.0, None)],
    "pcbox": [("tt", 0.025, 0.8, 3.0, None), ("tb", 0.025, 0.8, 3.0, None), ("tw", 0.025, 0.8, 3.0, None)],
    "vwall": [("De", 0.5, 20.0, 3.0, None), ("spacing", -0.25, 1.0, 3.0, None), ("tp", 0.025, 0.4, 3.0, None),
              ("pile", "next", None, 3.0, None)],
    "cpole": [("B", 0.1, 4.0, 4.0, None), ("L", 0.1, 4.0, 4.0, None), ("D", 0.1, 4.0, 3.0, None),
              ("hp_count", 1, 8, 4.0, lambda p: p.get("use_helical")),
              ("hp_length", 0.5, 15.0, 3.0, lambda p: p.get("use_helical"))],
    "walkway": [("n_anchor", 2, 12, 2.0, None), ("t_root", 0.025, 0.5, 3.0, None)],
    "cfwall": [("B", 0.1, 12.0, 4.0, None), ("D", 0.05, 1.2, 3.0, None), ("t_wall", 0.03, 0.4, 3.0, None),
               ("key_h", 0.1, 1.5, 2.5, lambda p: p.get("key_h", 0) > 0), ("cf_t", 0.05, 0.6, 3.0, None),
               ("cf_n", 1, 6, 1.5, None)],
}
MAX_STEPS = 80
PILE_KEYS = {"pile", "spacing", "hp_count", "hp_per_row", "hp_length"}


def deficiency(c: dict) -> float:
    """검토 항목의 부족 비율 (O.K면 0)."""
    v, lim = float(c["value"]), float(c["limit"])
    den = max(abs(lim), 1e-9)
    d = (lim - v) / den if c["op"] == ">=" else (v - lim) / den
    return min(max(d, 0.0), 3.0)


def _is_stability(sec_no: str) -> bool:
    return sec_no != "4"


def _score(result: dict, phase: str) -> float:
    s = 0.0
    for sec in result["sections"]:
        stab = _is_stability(sec["no"])
        w = (1.0 if stab else 0.0) if phase == "stability" else (20.0 if stab else 1.0)
        if not w:
            continue
        for c in sec["checks"]:
            if not c["ok"]:
                s += w * (0.2 + deficiency(c))
    return s


def _ng(result: dict) -> list[dict]:
    return [{"section": f"{s['no']}.{s['title']}", "name": c["name"], "value": c["value"], "op": c["op"],
             "limit": c["limit"], "unit": c["unit"]}
            for s in result["sections"] for c in s["checks"] if not c["ok"]]


def _candidates(kind: str, p: dict) -> list[tuple[str, object, float]]:
    """(키, 새 값, 비용) 후보 목록."""
    out = []
    site = set(site_keys(kind))
    for g in BAR_GROUPS.get(kind, []):
        kb, ks = f"{g}_bar", f"{g}_spacing"
        if kb not in p or ks not in p:
            continue
        if g == "toe" and p.get("toe", 0) <= 0:
            continue
        s = float(p[ks])
        smaller = [x for x in SPACINGS if x < s - 1e-6]
        if smaller:
            out.append((ks, smaller[0], 1.0))
        b = p[kb]
        if b in BARS and BARS.index(b) + 1 < len(BARS):
            out.append((kb, BARS[BARS.index(b) + 1], 1.3))
    for key, step, lim, cost, cond in GEOM_MOVES.get(kind, []):
        if key not in p or key in site or (cond and not cond(p)):
            continue
        v = p[key]
        if step == "next":
            if v in PILES and PILES.index(v) + 1 < len(PILES):
                out.append((key, PILES[PILES.index(v) + 1], cost))
            continue
        nv = round(v + step, 4) if isinstance(step, float) else int(v) + int(step)
        if (step > 0 and nv <= lim + 1e-9) or (step < 0 and nv >= lim - 1e-9):
            out.append((key, nv, cost))
    return out


def _calc(kind: str, p: dict):
    Inp, fn = CALCULATORS[kind]
    try:
        return fn(Inp.from_dict(p))
    except (ValueError, ArithmeticError, TypeError, KeyError):
        return None


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _total(r: dict) -> float:
    return _score(r, "section")


def _trim(kind: str, p0: dict, p: dict, r: dict) -> tuple[dict, dict]:
    """O.K(또는 같은 수준)를 유지하는 범위에서 늘린 값을 되돌린다: 형상은 한 단계씩, 철근은 최소 철근량 조합."""
    cur = _total(r)
    steps = {key: step for key, step, *_ in GEOM_MOVES.get(kind, []) if isinstance(step, (int, float))}
    for key, step in steps.items():
        while key in p and p[key] != p0[key]:
            back = round(p[key] - step, 4) if isinstance(step, float) else int(p[key]) - int(step)
            if (step > 0 and back < p0[key] - 1e-9) or (step < 0 and back > p0[key] + 1e-9):
                break
            q = dict(p, **{key: back})
            rq = _calc(kind, q)
            if rq is None or _total(rq) > cur + 1e-9:
                break
            p, r, cur = q, rq, _total(rq)
    for g in BAR_GROUPS.get(kind, []):
        kb, ks = f"{g}_bar", f"{g}_spacing"
        if kb not in p or (p[kb] == p0[kb] and p[ks] == p0[ks]) or p[kb] not in BARS or p0[kb] not in BARS:
            continue
        i0, i1 = sorted((BARS.index(p0[kb]), BARS.index(p[kb])))
        sps = [x for x in SPACINGS if min(p[ks], p0[ks]) - 1e-6 <= x <= max(p[ks], p0[ks]) + 1e-6] or [p[ks]]
        best = (REBAR[p[kb]][0] / p[ks], -p[ks], p, r)
        for b in BARS[i0:i1 + 1]:
            for sp in sps:
                area = REBAR[b][0] / sp
                if (area, -sp) >= best[:2]:
                    continue
                q = dict(p, **{kb: b, ks: sp})
                rq = _calc(kind, q)
                if rq is not None and _total(rq) <= cur + 1e-9:
                    best = (area, -sp, q, rq)
        p, r = best[2], best[3]
        cur = _total(r)
    return p, r


def _reason(kind: str, c: dict) -> str:
    name = c["name"]
    if "근입" in name and "De" in site_keys(kind):
        return "근입깊이 De는 현장값(파일 조건)이라 자동으로 바꾸지 않음 — 설계자가 정해 다시 실행"
    if any(w in name for w in ("지지력", "지반반력")):
        return "형상 조정으로 해결되지 않음 — 허용지지력(현장값) 재검토·지반개량·말뚝 보강 등 설계자 검토 필요"
    if not c["section"].startswith("4."):
        return "형상·말뚝 조정 범위 안에서 해결되지 않음 — 설계자 검토 필요"
    return "철근·두께 조정 한계 — 단면 형식 변경 등 설계자 검토 필요"


def auto_revise(kind: str, params: dict, max_steps: int = MAX_STEPS) -> dict:
    """N.G 항목이 없어질 때까지 설계 변수를 조정한다. 반환: 수정 전·후 입력, 변경 목록, 단계 기록."""
    Inp, _ = CALCULATORS[kind]
    p0 = asdict(Inp.from_dict(params))
    r0 = _calc(kind, p0)
    if r0 is None:
        raise ValueError("입력값으로 계산할 수 없어 자동 수정을 할 수 없습니다 — 입력값을 확인하세요")
    p, r = dict(p0), r0
    steps: list[dict] = []
    for phase, title in (("stability", "3.안정 검토"), ("section", "4.단면 검토")):
        n = 0
        while _score(r, phase) > 0 and n < max_steps:
            base = _score(r, phase)
            best = None
            for key, nv, cost in _candidates(kind, p):
                q = dict(p, **{key: nv})
                rq = _calc(kind, q)
                if rq is None:
                    continue
                gain = base - _score(rq, phase)
                if gain <= 1e-9:
                    continue
                rate = gain / cost
                if best is None or rate > best[0] + 1e-12:
                    best = (rate, key, nv, q, rq)
            if best is None:
                break
            _, key, nv, q, rq = best
            steps.append({"phase": title, "key": key, "label": field_meta(kind).get(key, (key,))[0],
                          "before": p[key], "after": nv, "ng_left": rq["summary"]["count_ng"]})
            p, r = q, rq
            n += 1

    p, r = _trim(kind, p0, p, r)
    changes = []
    for k in p0:
        if p0[k] != p[k]:
            meta = field_meta(kind).get(k, (k, ""))
            changes.append({"key": k, "label": meta[0], "unit": meta[1], "before": p0[k], "after": p[k],
                            "check": "파일 조건 — 현장·시공성 확인" if k in PILE_KEYS else ""})
    ng_after = _ng(r)
    unresolved = [dict(c, reason=_reason(kind, c)) for c in ng_after]
    return {
        "kind": kind, "revised": bool(changes),
        "ok_before": r0["summary"]["ok"], "ok_after": r["summary"]["ok"],
        "count_ng_before": r0["summary"]["count_ng"], "count_ng_after": r["summary"]["count_ng"],
        "ng_before": _ng(r0), "ng_after": ng_after, "unresolved": unresolved,
        "params_before": p0, "params_after": p, "changes": changes, "steps": steps,
        "summary_text": (
            "N.G 없음 — 수정하지 않았습니다." if r0["summary"]["ok"] else
            (f"N.G {r0['summary']['count_ng']}건 → {r['summary']['count_ng']}건 "
             f"(변경 {len(changes)}개: " + ", ".join(f"{c['label']} {_fmt(c['before'])}→{_fmt(c['after'])}"
                                                   for c in changes) + ")")),
        "note": "현장값(토질정수·상재하중·지하수위·지진계수·허용지지력)은 바꾸지 않았습니다. "
                "자동 수정은 참고용이며 최종 책임은 설계자 확인이 필요합니다.",
    }
