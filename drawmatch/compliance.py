"""도면 표준 적용률 검사 — DXF가 프로파일(지시사항/학습/기본표준) 규칙을 몇 % 지키는지 항목별로 판정."""
from __future__ import annotations

import re
from pathlib import Path

from .learn import ARROW_ALIASES, dim_colors, learn_dxf, resolve_color, clean_dim_text
from .standards import COLOR_NAMES, RULE_LABELS, Profile, rebar_dim_regex


def _close(a, b, tol=0.05):
    try:
        return abs(float(a) - float(b)) <= tol + 1e-9
    except (TypeError, ValueError):
        return str(a).upper() == str(b).upper()


def check_compliance(dxf_path: str | Path, profile: Profile | None = None) -> dict:
    import ezdxf
    from ezdxf.entities import Dimension

    profile = profile or Profile()
    R = profile.rules
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    lm = R.get("layer_map", {})
    Lname = lambda logical: lm.get(logical, logical)
    checks = []

    def add(key, label, expected, actual, ok, detail="", source=None):
        checks.append({"key": key, "label": label, "expected": expected, "actual": actual,
                       "ok": bool(ok), "source": source or profile.source_of(key), "detail": detail})

    dims = [e for e in msp if isinstance(e, Dimension)]
    d = R["dim"]
    # 축척: 지시사항이 있으면 그 값, 없으면 도면에 표기된 축척(S=1:xx)과 DIMSCALE이 같아야 한다
    exp_scale = R["scale"]
    scale_src = None
    if "scale" not in profile.instructions:
        scale_src = "도면 표기"
        for e in msp.query("TEXT"):
            m = re.search(r"S\s*=\s*1\s*:\s*(\d+)", e.dxf.text)
            if m:
                exp_scale = float(m.group(1))
                break
    attr_map = [("scale", "dimscale", exp_scale), ("dim.text_height", "dimtxt", d["text_height"]),
                ("dim.ext_offset", "dimexo", d["ext_offset"]), ("dim.ext_extend", "dimexe", d["ext_extend"]),
                ("dim.arrow_size", "dimasz", d["arrow_size"]), ("dim.decimals", "dimdec", d["decimals"])]
    if dims:
        for key, attr, exp in attr_map:
            vals = [e.override().get(attr, None) for e in dims]
            bad = [v for v in vals if not _close(v, exp)]
            add(key, RULE_LABELS.get(key, key), exp, vals[0] if not bad else bad[0], not bad,
                f"치수 {len(dims)}개 중 {len(dims)-len(bad)}개 일치",
                source=scale_src if key == "scale" else None)
        arrows = []
        for e in dims:
            ov = e.override()
            blk = (ov.get("dimblk", "") or ov.get("dimblk1", "") or "").upper().lstrip("_")
            arrows.append(ARROW_ALIASES.get(blk, blk or "CLOSED_FILLED"))
        bad = [a for a in arrows if a != d["arrow"].upper()]
        add("dim.arrow", RULE_LABELS["dim.arrow"], d["arrow"], bad[0] if bad else arrows[0], not bad,
            f"치수 {len(dims)}개 중 {len(dims)-len(bad)}개 일치")
        on_layer = sum(1 for e in dims if e.dxf.layer == Lname("DIM"))
        add("layers.DIM", "치수 레이어", Lname("DIM"), f"{on_layer}/{len(dims)}", on_layer == len(dims))
        # 치수선·치수보조선·치수 문자 색
        cname = lambda c: f"{c} ({COLOR_NAMES.get(c, '')})" if c is not None else "-"
        dc = [dim_colors(doc, e) for e in dims]
        for key in ("color.dim_line", "color.dim_ext", "color.dim_text"):
            exp = int(R["color"][key.split(".")[1]])
            bad = [c[key] for c in dc if c[key] != exp]
            add(key, RULE_LABELS[key], cname(exp), cname(bad[0] if bad else exp), not bad,
                f"치수 {len(dims)}개 중 {len(dims)-len(bad)}개 일치")
        # 철근 간격 치수 표기
        rd = R.get("rebar_dim", {})
        rtexts = [clean_dim_text(e.dxf.get("text", "")) for e in dims if "@" in (e.dxf.get("text", "") or "")]
        if rd.get("enabled", True) and (rtexts or profile.source_of("rebar_dim.format") != "기본표준"):
            rx = rebar_dim_regex(rd.get("format", "{bar}@{s}"))
            bad = [t for t in rtexts if not rx.match(t.strip())]
            add("rebar_dim.format", RULE_LABELS["rebar_dim.format"], rd.get("format"),
                (bad[0] if bad else rtexts[0]) if rtexts else "철근 간격 치수 없음", bool(rtexts) and not bad,
                f"철근 간격 치수 {len(rtexts)}개 중 {len(rtexts)-len(bad)}개 일치")
        lr = learn_dxf(dxf_path)["learned"].get("dim", {})
        if "row_spacing" in lr:
            add("dim.row_spacing", RULE_LABELS["dim.row_spacing"], d["row_spacing"], lr["row_spacing"],
                _close(lr["row_spacing"], d["row_spacing"], 0.3))
        if "first_offset" in lr:
            add("dim.first_offset", RULE_LABELS["dim.first_offset"], d["first_offset"], lr["first_offset"],
                _close(lr["first_offset"], d["first_offset"], 0.5))
    else:
        add("dim", "치수 존재", "1개 이상", 0, False)

    # 문자 높이
    scale = float(R["scale"]) if dims == [] else float(dims[0].override().get("dimscale", R["scale"]) or 1)
    heights = [round((e.dxf.height if e.dxftype() == "TEXT" else e.dxf.char_height) / scale, 2)
               for e in msp.query("TEXT MTEXT")]
    t = R["text"]
    add("text.note_height", RULE_LABELS["text.note_height"], t["note_height"],
        f'{heights.count(t["note_height"])}개 문자', t["note_height"] in heights, "해당 높이 문자 개수")
    add("text.title_height", RULE_LABELS["text.title_height"], t["title_height"], max(heights or [0]),
        t["title_height"] in heights)

    # 레이어 체계
    for logical in ("OUTLINE", "REBAR", "DIM", "TEXT"):
        name = Lname(logical)
        n = len(msp.query(f'*[layer=="{name}"]'))
        add(f"layers.{logical}.exists", f"레이어 {logical}→{name}", "사용", n, n > 0)

    # 구조물(외형선) 색
    out_ents = list(msp.query(f'LWPOLYLINE LINE POLYLINE ARC[layer=="{Lname("OUTLINE")}"]'))
    if out_ents:
        exp = int(R["color"]["outline"])
        cols = [resolve_color(doc, e) for e in out_ents]
        bad = [c for c in cols if c != exp]
        add("color.outline", RULE_LABELS["color.outline"], f"{exp} ({COLOR_NAMES.get(exp, '')})",
            f"{(bad[0] if bad else exp)} ({COLOR_NAMES.get(bad[0] if bad else exp, '')})", not bad,
            f"외형선 {len(cols)}개 중 {len(cols)-len(bad)}개 일치")

    # 주기의 피복 표기가 규칙과 일치하는지
    note = " ".join(e.dxf.text for e in msp.query("TEXT") if "피복" in e.dxf.text)
    # 피복은 구조물마다 다르므로 지시사항/학습으로 명시된 경우에만 판정
    explicit_cover = any(profile.source_of(f"rebar.{k}") == "지시사항" for k in ("cover_soil", "cover_exposed"))
    if note and explicit_cover:
        nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*mm", note)]
        rb = R["rebar"]
        add("rebar.cover_soil", RULE_LABELS["rebar.cover_soil"], rb["cover_soil"], nums,
            rb["cover_soil"] in nums)
        add("rebar.cover_exposed", RULE_LABELS["rebar.cover_exposed"], rb["cover_exposed"], nums,
            rb["cover_exposed"] in nums)

    n_ok = sum(c["ok"] for c in checks)
    return {"file": str(dxf_path), "checks": checks, "n": len(checks), "n_ok": n_ok,
            "rate": round(100.0 * n_ok / len(checks), 1) if checks else 0.0}
