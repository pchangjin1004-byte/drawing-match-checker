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
        n = max(int(L // spacing), 1)
        step = L / n
        for i in range(n + 1):
            if skip_ends and (i == 0 or i == n):
                continue
            out.append((x1 + ux * step * i + nx, y1 + uy * step * i + ny))
    return out


def section_outline(g: dict) -> list[tuple[float, float]]:
    """단면 외곽 (반시계, mm). 도면 작도·수량 산출 공용."""
    if g["type"] == "lwall":
        H, B, D, toe, t1, t2 = g["H"], g["B"], g["D"], g["toe"], g["t_top"], g["t_bot"]
        xb = toe + t2
        pts = [(0, 0), (B, 0), (B, D), (xb, D), (xb, H), (xb - t1, H), (toe, D), (0, D)]
    else:
        B, H, tw, tb = g["B"], g["H"], g["tw"], g["tb"]
        pts = [(0, 0), (B, 0), (B, H), (B - tw, H), (B - tw, tb), (tw, tb), (tw, H), (0, H)]
    out = [pts[0]]
    for p in pts[1:]:
        if math.dist(p, out[-1]) > 1e-6:
            out.append(p)
    if math.dist(out[0], out[-1]) < 1e-6:
        out.pop()
    return out


def polygon_area(pts) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2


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


def bars_for(result: dict) -> list[dict]:
    g, rb = result["geometry"], result["rebar"]
    bars = lwall_bars(g, rb) if g["type"] == "lwall" else uflume_bars(g, rb)
    for b in bars:
        b["unit_kg"] = REBAR[b["bar"]][1]
        b["total_m"] = b["length"] / 1000 * b["count"]
        b["total_kg"] = b["total_m"] * b["unit_kg"]
    return bars
