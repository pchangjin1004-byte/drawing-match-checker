"""단면 철근 배치 — 도면 작도와 철근상세표/내역 산출이 같은 데이터를 쓴다 (불일치 원천 차단).

좌표 mm, 단면 원점은 구조물 좌하단.
"""
from __future__ import annotations

import math

from ..calc.common import REBAR, bar_dia

END_COVER = 50.0  # 부재 길이방향 끝 피복 mm


def _plen(pts: list[tuple[float, float]]) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _count(length: float, spacing: float) -> int:
    return int(math.floor((length - 2 * END_COVER) / spacing)) + 1


def _dots_along(pts, spacing, side_offset, skip_ends=True):
    """polyline을 따라 spacing 간격으로 점 좌표 (주철근 안쪽으로 side_offset 이동)."""
    out = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        L = math.dist((x1, y1), (x2, y2))
        if L < 1:
            continue
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        nx, ny = -uy * side_offset, ux * side_offset
        # 설계 간격 그대로 배치하고 남는 길이는 양 끝 간격에 나눈다 (끝 간격 ≤ 설계 간격, 치수 n@s=L이 정확히 맞음)
        n = max(math.ceil(L / spacing - 1e-6), 1)
        if n >= 2:
            ts = [(L - (n - 2) * spacing) / 2 + spacing * k for k in range(n - 1)]
            ts = ([0.0] + ts + [L]) if not skip_ends else ts
        else:
            ts = [] if skip_ends else [0.0, L]
        for t in ts:
            out.append((x1 + ux * t + nx, y1 + uy * t + ny))
    return out


LWALL_LIKE = ("lwall", "platform")


def _clean(pts):
    out = [pts[0]]
    for p in pts[1:]:
        if math.dist(p, out[-1]) > 1e-6:
            out.append(p)
    if math.dist(out[0], out[-1]) < 1e-6:
        out.pop()
    return out


def section_loops(g: dict) -> list[tuple[list[tuple[float, float]], bool]]:
    """콘크리트 단면 폐합선 목록 [(좌표, 구멍여부)] (mm). 도면 작도·수량 산출 공용."""
    t = g["type"]
    if t in LWALL_LIKE:
        H, B, D, toe, t1, t2 = g["H"], g["B"], g["D"], g["toe"], g["t_top"], g["t_bot"]
        xb = toe + t2
        return [(_clean([(0, 0), (B, 0), (B, D), (xb, D), (xb, H), (xb - t1, H), (toe, D), (0, D)]), False)]
    if t == "cfwall":
        return [(_clean(cfwall_outline(g)), False)]
    if t == "uflume":
        B, H, tw, tb = g["B"], g["H"], g["tw"], g["tb"]
        return [(_clean([(0, 0), (B, 0), (B, H), (B - tw, H), (B - tw, tb), (tw, tb), (tw, H), (0, H)]), False)]
    if t == "pcbox":
        B, H, tw, tb, Hi, h = g["B"], g["H"], g["tw"], g["tb"], g["Hi"], g["haunch"]
        x0, x1, y0, y1 = tw, B - tw, tb, tb + Hi
        inner = [(x0 + h, y0), (x1 - h, y0), (x1, y0 + h), (x1, y1 - h), (x1 - h, y1), (x0 + h, y1),
                 (x0, y1 - h), (x0, y0 + h)]
        return [(_clean([(0, 0), (B, 0), (B, H), (0, H)]), False), (_clean(inner), True)]
    if t == "vwall":
        tp, De, H, pe = g["tp"], g["De"], g["H"], g["panel_embed"]
        return [(_clean([(0, De - pe), (tp, De - pe), (tp, De + H), (0, De + H)]), False)]
    if t == "cpole":
        B, Ht = g["B"], g["H"]
        return [(_clean([(0, 0), (B, 0), (B, Ht), (0, Ht)]), False)]
    if t == "walkway":
        bt, bh, Lc, tr, tt = g["back_t"], g["back_h"], g["Lc"], g["t_root"], g["t_tip"]
        return [(_clean([(0, 0), (bt, 0), (bt, bh - tr), (bt + Lc, bh - tt), (bt + Lc, bh), (0, bh)]), False)]
    raise ValueError(f"알 수 없는 형식: {t}")


def section_outline(g: dict) -> list[tuple[float, float]]:
    """외곽 폐합선 (구멍 제외)."""
    return section_loops(g)[0][0]


def section_area(g: dict) -> float:
    return sum((-1 if hole else 1) * polygon_area(p) for p, hole in section_loops(g))


def polygon_area(pts) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2


def cfwall_outline(g: dict) -> list[tuple[float, float]]:
    """2부벽식 옹벽 일반구간(부벽 사이) 단면: 저판·활동방지벽·벽체·헌치·상단보. 부벽은 작도선으로 따로."""
    H, B, D, t = g["H"], g["B"], g["D"], g["t"]
    h, w, h1, h2 = g["haunch"], g["cap_w"], g["cap_h1"], g["cap_h2"]
    pts = [(0, 0)]
    if g["key_h"] > 0:
        kx, kt, kh = g["key_x"], g["key_t"], g["key_h"]
        pts += [(kx, 0), (kx, -kh), (kx + kt, -kh), (kx + kt, 0)]
    pts += [(B, 0), (B, D)]
    pts += [(t + h, D), (t, D + h)] if h > 0 else [(t, D)]
    pts += [(t, H - h1), (t + w, H - h2), (t + w, H)] if w > 0 and h1 > 0 else [(t, H)]
    pts.append((0, H))
    return pts


def cfwall_counterfort(g: dict) -> list[tuple[float, float]]:
    """부벽 외곽 (벽체 배면·저판 상면에 붙은 삼각형의 빗변)."""
    return [(g["t"], g["D"] + g["cf_h"]), (g["t"] + g["cf_len"], g["D"])]


def cfwall_bars(g: dict, rb: dict) -> list[dict]:
    H, B, D, t = g["H"], g["B"], g["D"], g["t"]
    L = g["length"]
    cs, ce = rb["cover_soil"], rb["cover_exposed"]
    w_, b_, s_, d_, cf = rb["wall"], rb["base"], rb["slab"], rb["dist"], rb["cf"]
    dbw, dbb, dbs, dbd = (bar_dia(x["bar"]) for x in (w_, b_, s_, d_))
    bars: list[dict] = []
    yt = D - cs - dbb / 2                       # 저판 상면 횡방향 철근
    yb = cs + dbd / 2                           # 저판 하면 횡방향 철근
    # V1 벽체 연직철근 (배력) — 저판 하면까지 내려 뒷굽 방향 정착
    xw = t - ce - dbw / 2                       # 벽체 수평 주철근(점) — 배면 쪽
    xv = xw - (dbw + dbd) / 2
    ld = 40 * dbd
    _mk_main(bars, L, "V1", d_, [(xv, H - ce), (xv, yb + dbd), (min(xv + ld, B - cs), yb + dbd)],
             "벽체 연직철근 (배력)")
    # F1 저판 상면 (뒷굽 캔틸레버 주철근) — 양끝 갈고리
    hook = 12 * dbb
    _mk_main(bars, L, "F1", b_, [(ce, yt - hook), (ce, yt), (B - cs, yt), (B - cs, yt - hook)], "저판 상면 주철근")
    # F2 저판 하면 횡방향 (배력)
    _mk_main(bars, L, "F2", d_, [(ce, yb + 12 * dbd), (ce, yb), (B - cs, yb), (B - cs, yb + 12 * dbd)],
             "저판 하면 철근")
    # K1 활동방지벽 U형 철근
    if g["key_h"] > 0 and rb.get("key"):
        k = rb["key"]
        dbk = bar_dia(k["bar"])
        kx, kt, kh = g["key_x"], g["key_t"], g["key_h"]
        x1, x2 = kx + cs + dbk / 2, kx + kt - cs - dbk / 2
        ytop = yt - (dbb + dbk) / 2
        _mk_main(bars, L, "K1", k, [(x1, ytop), (x1, -kh + cs + dbk / 2), (x2, -kh + cs + dbk / 2), (x2, ytop)],
                 "활동방지벽 철근")
    # C1 부벽 인장 주철근 (빗변 평행) — 부벽 1개당 n개 × 부벽 수
    dbc = bar_dia(cf["bar"])
    (ax, ay), (bx, by) = cfwall_counterfort(g)
    Lh = math.dist((ax, ay), (bx, by))
    o = ce + dbc / 2
    nx, ny = -(ay - by) / Lh * o, -(bx - ax) / Lh * o      # 빗변 안쪽(벽체·저판 쪽) 법선
    a2, b2 = (ax + nx, ay + ny), (bx + nx, by + ny)
    ybot = yb + dbd + dbc / 2
    pts = [(a2[0], min(a2[1] + 40 * dbc, H - ce)), a2, b2, (b2[0], ybot), (min(b2[0] + 40 * dbc, B - cs), ybot)]
    bars.append({"mark": "C1", "bar": cf["bar"], "kind": "main", "desc": f"부벽 주철근 ({cf['n']}개/부벽)",
                 "points": pts, "length": _plen(pts), "count": cf["n"] * cf["n_cf"], "spacing": g["cf_s"],
                 "db": dbc, "label": True, "strip": False})
    # 점(길이방향) 철근
    _mk_dots(bars, L, "W1", w_, _dots_along([(xw, D), (xw, H)], w_["spacing"], 0.0), "벽체 수평 주철근")
    off = (dbb + dbs) / 2
    _mk_dots(bars, L, "S1", s_, _dots_along([(ce, yt), (B - cs, yt)], s_["spacing"], -off), "저판 상면 길이방향 주철근")
    off2 = (dbd + dbs) / 2
    _mk_dots(bars, L, "S2", s_, _dots_along([(ce, yb), (B - cs, yb)], s_["spacing"], off2),
             "저판 하면 길이방향 주철근", label=False)
    return bars


def lwall_bars(g: dict, rb: dict) -> list[dict]:
    H, B, D, toe, t1, t2 = g["H"], g["B"], g["D"], g["toe"], g["t_top"], g["t_bot"]
    Lseg = g["length"]
    cs, ce = rb["cover_soil"], rb["cover_exposed"]
    xb = toe + t2
    bars: list[dict] = []

    def main(mark, spec, pts, desc):
        db = bar_dia(spec["bar"])
        n = _count(Lseg, spec["spacing"])
        L = _plen(pts)
        bars.append({"mark": mark, "bar": spec["bar"], "kind": "main", "desc": desc, "points": pts,
                     "length": L, "count": n, "spacing": spec["spacing"], "db": db})

    s, h, dsp = rb["stem"], rb["heel"], rb["dist"]
    dbs = bar_dia(s["bar"])
    ld = 40 * dbs
    # W1 벽체 배면 주철근 (저판 하단까지 내려 뒷굽 방향 정착)
    x = xb - cs - dbs / 2
    y0 = cs + bar_dia((rb.get("toe") or rb["heel"])["bar"]) + dbs / 2
    main("W1", s, [(x, H - ce), (x, y0), (min(x + ld, B - cs), y0)], "벽체 배면 주철근")
    # W2 벽체 전면 철근 (경사면 평행)
    fx0, fx1 = toe + ce, toe + (t2 - t1) + ce
    main("W2", dsp | {"spacing": s["spacing"] * 2}, [(fx1, H - ce), (fx0, D), (fx0, y0)],
         "벽체 전면 철근")
    dbh = bar_dia(h["bar"])
    # F1 저판 상면 (뒷굽 주철근) — 양끝 하향 갈고리
    yt = D - cs - dbh / 2
    hook = 12 * dbh
    main("F1", h, [(ce, yt - hook), (ce, yt), (B - cs, yt), (B - cs, yt - hook)], "저판 상면 주철근")
    # F2 저판 하면
    tspec = rb.get("toe") or h
    dbt = bar_dia(tspec["bar"])
    yb = cs + dbt / 2
    main("F2", tspec, [(ce, yb + 12 * dbt), (ce, yb), (B - cs, yb), (B - cs, yb + 12 * dbt)], "저판 하면 철근")

    # 배력철근 (단면에서는 점) — 길이방향
    dd = bar_dia(dsp["bar"])
    off = (dbs + dd) / 2
    groups = [
        ("D1", [(x, H - ce - 50), (x, D)], -off, "벽체 배면 배력"),
        ("D2", [(fx1, H - ce - 50), (fx0, D)], off, "벽체 전면 배력"),
        ("D3", [(ce, yt), (B - cs, yt)], -off, "저판 상면 배력"),
        ("D4", [(ce, yb), (B - cs, yb)], off, "저판 하면 배력"),
    ]
    for mark, pts, o, desc in groups:
        dots = _dots_along(pts, dsp["spacing"], o)
        L = Lseg - 2 * END_COVER
        bars.append({"mark": mark, "bar": dsp["bar"], "kind": "dist", "desc": desc, "dots": dots,
                     "points": [], "length": L, "count": len(dots), "spacing": dsp["spacing"], "db": dd})
    return bars


def uflume_bars(g: dict, rb: dict) -> list[dict]:
    W, Hw, tw, tb, B, H = g["W_in"], g["Hw"], g["tw"], g["tb"], g["B"], g["H"]
    Lseg = g["length"]
    cs, ce = rb["cover_soil"], rb["cover_exposed"]
    bars: list[dict] = []

    def main(mark, spec, pts, desc):
        n = _count(Lseg, spec["spacing"])
        bars.append({"mark": mark, "bar": spec["bar"], "kind": "main", "desc": desc, "points": pts,
                     "length": _plen(pts), "count": n, "spacing": spec["spacing"],
                     "db": bar_dia(spec["bar"])})

    wsp, ssp, stp, dsp = rb["wall"], rb["slab"], rb["slab_top"], rb["dist"]
    # U1 외측 U형 철근 (측벽 외측 + 저판 하면)
    o = cs + bar_dia(wsp["bar"]) / 2
    main("U1", wsp, [(o, H - ce), (o, o), (B - o, o), (B - o, H - ce)], "외측 U형 주철근")
    # U2 내측 U형 철근 (측벽 내측 + 저판 상면)
    i = ce + bar_dia(stp["bar"]) / 2
    main("U2", stp, [(tw - i, H - ce), (tw - i, tb - i), (B - tw + i, tb - i), (B - tw + i, H - ce)],
         "내측 U형 철근")
    dd = bar_dia(dsp["bar"])
    off = (bar_dia(wsp["bar"]) + dd) / 2
    groups = [
        ("D1", [(o, H - ce), (o, o), (B - o, o), (B - o, H - ce)], off, "외측 배력"),
        ("D2", [(tw - i, H - ce), (tw - i, tb - i), (B - tw + i, tb - i), (B - tw + i, H - ce)], -off, "내측 배력"),
    ]
    for mark, pts, of, desc in groups:
        dots = _dots_along(pts, dsp["spacing"], of)
        bars.append({"mark": mark, "bar": dsp["bar"], "kind": "dist", "desc": desc, "dots": dots,
                     "points": [], "length": Lseg - 2 * END_COVER, "count": len(dots),
                     "spacing": dsp["spacing"], "db": dd})
    return bars


def _mk_main(bars, Lseg, mark, spec, pts, desc, closed_lap=False):
    db = bar_dia(spec["bar"])
    L = _plen(pts) + (40 * db if closed_lap else 0)
    bars.append({"mark": mark, "bar": spec["bar"], "kind": "main", "desc": desc, "points": pts,
                 "length": L, "count": _count(Lseg, spec["spacing"]), "spacing": spec["spacing"], "db": db,
                 "label": True})


def _mk_dots(bars, Lseg, mark, spec, dots, desc, label=True):
    bars.append({"mark": mark, "bar": spec["bar"], "kind": "dist", "desc": desc, "dots": dots, "points": [],
                 "length": Lseg - 2 * END_COVER, "count": len(dots), "spacing": spec["spacing"],
                 "db": bar_dia(spec["bar"]), "label": label})


def _rect(x0, y0, x1, y1, close=True):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return pts + [pts[0]] if close else pts


def pcbox_bars(g: dict, rb: dict) -> list[dict]:
    B, H, tw, tb, tt = g["B"], g["H"], g["tw"], g["tb"], g["tt"]
    L = g["length"]
    cs, ce = rb["cover_soil"], rb["cover_exposed"]
    o, i, d = rb["out"], rb["in"], rb["dist"]
    bars: list[dict] = []
    oo = cs + bar_dia(o["bar"]) / 2
    outer = _rect(oo, oo, B - oo, H - oo)
    _mk_main(bars, L, "O1", o, outer, "외측 폐합 주철근", closed_lap=True)
    ii = ce + bar_dia(i["bar"]) / 2
    inner = _rect(tw - ii, tb - ii, B - tw + ii, H - tt + ii)
    _mk_main(bars, L, "I1", i, inner, "내측 폐합 주철근", closed_lap=True)
    off = (bar_dia(o["bar"]) + bar_dia(d["bar"])) / 2
    _mk_dots(bars, L, "D1", d, _dots_along(outer, d["spacing"], off), "외측 배력")
    _mk_dots(bars, L, "D2", d, _dots_along(inner, d["spacing"], -off), "내측 배력")
    return bars


def vwall_bars(g: dict, rb: dict) -> list[dict]:
    tp, De, H, pe = g["tp"], g["De"], g["H"], g["panel_embed"]
    L = g["length"]
    ce, cs = rb["cover_exposed"], rb["cover_soil"]
    p, d = rb["panel"], rb["dist"]
    y0, y1 = De - pe, De + H
    bars: list[dict] = []
    dd = bar_dia(d["bar"])
    xf, xb = ce + dd / 2, tp - cs - dd / 2
    _mk_main(bars, L, "V1", d, [(xf, y0 + ce), (xf, y1 - ce)], "전면 연직 배력철근")
    bars[-1]["label"] = False
    _mk_main(bars, L, "V2", d, [(xb, y0 + ce), (xb, y1 - ce)], "배면 연직 배력철근")
    bars[-1]["label"] = False
    off = (dd + bar_dia(p["bar"])) / 2
    _mk_dots(bars, L, "P1", p, _dots_along([(xf, y0), (xf, y1)], p["spacing"], -off), "전면 수평 주철근", True)
    _mk_dots(bars, L, "P2", p | {"spacing": p["spacing"] * 2},
             _dots_along([(xb, y0), (xb, y1)], p["spacing"] * 2, off), "배면 수평 철근")
    return bars


def cpole_bars(g: dict, rb: dict) -> list[dict]:
    B, Ht = g["B"], g["H"]
    L = g["length"]
    cs = rb["cover_soil"]
    m, d = rb["main"], rb["dist"]
    bars: list[dict] = []
    c = cs + bar_dia(m["bar"]) / 2
    _mk_main(bars, L, "M1", m, [(c, Ht - c), (c, c), (B - c, c), (B - c, Ht - c)], "연직 U형 주철근")
    _mk_main(bars, L, "M2", d, [(c, Ht - c - 60), (B - c, Ht - c - 60)], "상단 수평 철근")
    off = (bar_dia(m["bar"]) + bar_dia(d["bar"])) / 2
    loop = [(c, Ht - c), (c, c), (B - c, c), (B - c, Ht - c)]
    dots = _dots_along(loop, d["spacing"], off)
    _mk_dots(bars, L, "H1", d, dots, "수평 띠철근 (폐합)")
    # 띠철근은 평면상 폐합 — 단면의 좌·우 점 한 쌍이 1개. 길이 = 둘레 + 정착
    hb = bars[-1]
    n_side = sum(1 for x, _ in dots if x < B / 2 and abs(x - c - off) < 1)
    hb["count"] = max(n_side, 1)
    hb["length"] = 2 * ((B - 2 * c) + (L - 2 * c)) + 2 * 10 * bar_dia(d["bar"])
    return bars


def walkway_bars(g: dict, rb: dict) -> list[dict]:
    bt, bh, Lc, tr, tt = g["back_t"], g["back_h"], g["Lc"], g["t_root"], g["t_tip"]
    L = g["length"]
    ce = rb["cover_exposed"]
    m, d = rb["main"], rb["dist"]
    bars: list[dict] = []
    c = ce + bar_dia(m["bar"]) / 2
    top = [(bt + Lc - c, bh - c), (c, bh - c), (c, c + 50)]
    _mk_main(bars, L, "M1", m, top, "상면 주철근 (부착판 정착)")
    cb = ce + bar_dia(d["bar"]) / 2
    bot = [(bt - c, cb), (bt - c, bh - tr + cb), (bt + Lc - c, bh - tt + cb)]
    _mk_main(bars, L, "B1", d, bot, "하면 철근")
    bars[-1]["label"] = False
    off = (bar_dia(m["bar"]) + bar_dia(d["bar"])) / 2
    _mk_dots(bars, L, "D1", d, _dots_along(top[:2], d["spacing"], off), "상면 배력")
    return bars


def bars_for(result: dict) -> list[dict]:
    g, rb = result["geometry"], result["rebar"]
    fn = {"lwall": lwall_bars, "platform": lwall_bars, "uflume": uflume_bars, "pcbox": pcbox_bars,
          "vwall": vwall_bars, "cpole": cpole_bars, "walkway": walkway_bars, "cfwall": cfwall_bars}[g["type"]]
    bars = fn(g, rb)
    for b in bars:
        b["unit_kg"] = REBAR[b["bar"]][1]
        b["total_m"] = b["length"] / 1000 * b["count"]
        b["total_kg"] = b["total_m"] * b["unit_kg"]
    return bars
