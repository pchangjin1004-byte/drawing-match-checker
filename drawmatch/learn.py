"""도면 학습 — 샘플 도면(DXF/PDF/이미지)과 프로젝트 지시사항에서 작도 규칙을 추출해 프로파일로 만든다.

학습 대상: 치수 스타일(문자높이·보조선 띄움/연장·끝표시·DIMSCALE), 치수선 줄 간격, 첫 치수선 거리,
문자 높이(주기/제목), 레이어 체계, 글꼴, 주기(지시사항) 문장, 치수값 목록.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .standards import Profile, rebar_dim_format_from_sample, set_path, thousands_sep_from_sample

LAYER_KEYWORDS = {
    "OUTLINE": ["OUTLINE", "OUT", "외곽", "외형", "CONC", "CON"],
    "REBAR": ["REBAR", "BAR", "철근", "RBAR"],
    "DIM": ["DIM", "치수"],
    "TEXT": ["TEXT", "TXT", "문자", "주기", "NOTE"],
    "CENTER": ["CENTER", "CEN", "중심"],
    "HATCH": ["HATCH", "해치", "지반"],
    "TABLE": ["TABLE", "표"],
    "BORDER": ["BORDER", "도곽", "FORM", "TITLE"],
}

ARROW_ALIASES = {
    "DOT": "DOT", "점": "DOT", "DOTSMALL": "DOTSMALL", "": "CLOSED_FILLED",
    "CLOSED_FILLED": "CLOSED_FILLED", "화살표": "CLOSED_FILLED", "ARROW": "CLOSED_FILLED",
    "OBLIQUE": "OBLIQUE", "사선": "OBLIQUE", "ARCHTICK": "ARCHTICK", "틱": "ARCHTICK",
}


# ======================================================================= 지시사항
_NUM = r"([0-9]+(?:\.[0-9]+)?)"

# 색 이름 → ACI 번호
COLOR_WORDS = [
    (r"빨강|빨간|붉은|적색|레드|red", 1), (r"노랑|노란|황색|yellow", 2), (r"초록|녹색|그린|green", 3),
    (r"하늘|청록|cyan", 4), (r"파랑|파란|청색|블루|blue", 5), (r"자홍|보라|magenta", 6),
    (r"흰|백색|검정|검은|흑색|white|black", 7), (r"회색|gray|grey", 8),
]
_COLOR_RX = re.compile("|".join(f"(?:{rx})" for rx, _ in COLOR_WORDS) + r"|(?:색|color)\s*(?:번호)?\s*[:=]?\s*(\d{1,3})",
                       re.I)
# 색을 받는 대상 (위에서부터; '치수'만 있으면 치수선·보조선 둘 다)
COLOR_TARGETS = [
    (r"치수\s*보조선|보조선", ["color.dim_ext"]),
    (r"치수\s*(?:문자|글자|텍스트|숫자)", ["color.dim_text"]),
    (r"치수선", ["color.dim_line"]),
    (r"구조물|외형선|외곽선|외형|외곽|콘크리트\s*선|단면\s*선", ["color.outline"]),
    (r"치수(?!\s*(?:보조|선|문자|글자|텍스트|숫자))", ["color.dim_line", "color.dim_ext"]),
]


def color_code(word: str) -> int | None:
    m = re.fullmatch(r"(?:색|color)\s*(?:번호)?\s*[:=]?\s*(\d{1,3})", word.strip(), re.I)
    if m:
        return int(m.group(1))
    for rx, code in COLOR_WORDS:
        if re.search(rx, word, re.I):
            return code
    return None


def parse_colors(line: str) -> list[tuple[str, int]]:
    """'치수선 치수보조선은 붉은색 구조물 파랑색' → 색 앞에 나온 대상들에 그 색을 준다."""
    out, start = [], 0
    for m in _COLOR_RX.finditer(line):
        seg = line[start:m.start()]
        code = color_code(m.group(0))
        taken = []
        for rx, keys in COLOR_TARGETS:
            for mm in re.finditer(rx, seg):
                if any(a <= mm.start() < b for a, b in taken):
                    continue
                taken.append((mm.start(), mm.end()))
                out += [(k, code) for k in keys]
        start = m.end()
    seen = {}
    for k, v in out:
        seen[k] = v
    return list(seen.items())
INSTRUCTION_RULES: list[tuple[str, str, Any]] = [
    (r"(?:축척|스케일|scale|S\s*=)\s*:?\s*1\s*[:/]\s*([0-9]+)", "scale", float),
    (r"치수\s*(?:문자|글자|텍스트)\s*(?:높이|크기)?\s*[:=]?\s*" + _NUM, "dim.text_height", float),
    (r"(?:치수)?\s*보조선\s*(?:띄움|띄우기|이격|간격|오프셋|offset)\s*[:=]?\s*" + _NUM, "dim.ext_offset", float),
    (r"(?:치수)?\s*보조선\s*(?:연장|돌출|연장길이)\s*[:=]?\s*" + _NUM, "dim.ext_extend", float),
    (r"치수선\s*(?:줄|행|단|열)?\s*간격\s*[:=]?\s*" + _NUM, "dim.row_spacing", float),
    (r"첫\s*(?:번째)?\s*치수선\s*(?:거리|간격|위치)?\s*[:=]?\s*" + _NUM, "dim.first_offset", float),
    (r"(?:끝\s*표시|화살표)\s*(?:크기)\s*[:=]?\s*" + _NUM, "dim.arrow_size", float),
    (r"치수\s*소수\s*(?:점)?\s*(?:자리)?\s*[:=]?\s*([0-9])", "dim.decimals", int),
    (r"(?:주기|노트|note)\s*(?:문자|글자)?\s*(?:높이|크기)\s*[:=]?\s*" + _NUM, "text.note_height", float),
    (r"(?:제목|타이틀|title)\s*(?:문자|글자)?\s*(?:높이|크기)\s*[:=]?\s*" + _NUM, "text.title_height", float),
    (r"(?:라벨|명칭)\s*(?:문자|글자)?\s*(?:높이|크기)\s*[:=]?\s*" + _NUM, "text.label_height", float),
    (r"피복.*?(?:흙|토사|지중)[^0-9]*" + _NUM, "rebar.cover_soil", float),
    (r"피복.*?(?:노출|외부|공기)[^0-9]*" + _NUM, "rebar.cover_exposed", float),
    (r"(?:글꼴|폰트|font)\s*[:=]?\s*([\w.\-]+\.(?:ttf|shx|otf))", "text.font", str),
]


def parse_instructions(text: str) -> dict:
    """한국어 지시사항 문장을 프로파일 규칙으로 변환. 해석 못 한 줄도 돌려준다."""
    rules: dict = {}
    parsed, unparsed = [], []
    for raw in re.split(r"[\n;]+", text or ""):
        line = raw.strip(" -•·\t")
        if not line:
            continue
        hit = []
        for pat, path, conv in INSTRUCTION_RULES:
            m = re.search(pat, line, re.IGNORECASE)
            if m:
                val = conv(m.group(1))
                set_path(rules, path, val)
                hit.append((path, val))
        # 끝 표시 종류
        m = re.search(r"(?:끝\s*표시|화살표|치수선\s*(?:양\s*)?끝|양\s*끝)\s*[:=]?\s*(?:은|는)?\s*(점|dot|화살표|arrow|사선|oblique|틱|archtick)",
                      line, re.IGNORECASE)
        if m:
            key = m.group(1).upper()
            val = ARROW_ALIASES.get(key, ARROW_ALIASES.get(m.group(1), "DOT"))
            set_path(rules, "dim.arrow", val)
            hit.append(("dim.arrow", val))
        # 색: "치수선 빨강", "구조물 파랑색"
        for key, code in parse_colors(line):
            set_path(rules, key, code)
            hit.append((key, code))
        # 철근 간격 치수 표기: "치수선에 D19@200", "철근 간격 표기 10@200=2000"
        m = re.search(r"([DH]\d+\s*@\s*\d+(?:\s*\(\s*\d+\s*@\s*\d+\s*=\s*[\d,.]+\s*\))?|\d+\s*@\s*\d+\s*=\s*[\d,.]+"
                      r"(?:\s*\(\s*[DH]\d+\s*\))?|(?:CTC|C\.T\.C)\s*\d+)", line, re.I)
        if m and re.search(r"치수|표기|간격|배근", line):
            fmt = rebar_dim_format_from_sample(m.group(1))
            if fmt:
                set_path(rules, "rebar_dim.format", fmt)
                set_path(rules, "rebar_dim.enabled", True)
                hit += [("rebar_dim.format", fmt)]
                sp = thousands_sep_from_sample(m.group(1))
                if sp:   # 예시 '10@150=1.500' → 천단위 '.'
                    set_path(rules, "dim.thousands_sep", sp)
                    hit.append(("dim.thousands_sep", sp))
        # 천단위 구분: "천단위 점", "천단위 콤마", "천단위 구분 없음"
        m = re.search(r"천\s*단위\s*(?:구분)?\s*(?:은|는|을|를)?\s*(점|마침표|콤마|쉼표|없음|안\s*함|\.|,)", line)
        if m:
            sp = {"점": ".", "마침표": ".", ".": ".", "콤마": ",", "쉼표": ",", ",": ","}.get(m.group(1), "")
            set_path(rules, "dim.thousands_sep", sp)
            hit.append(("dim.thousands_sep", sp))
        # 철근 표기: "원 안에 4-2 넣고 H13 표기" → 원형 기호 라벨 + 규격 머리글자
        if re.search(r"원\s*(?:안|속|형)", line) and re.search(r"철근|기호|표기", line):
            set_path(rules, "rebar.label_style", "bubble")
            hit.append(("rebar.label_style", "bubble"))
        m = re.search(r"(?<![\w@])([HD])\d{2}(?!\s*@)\s*(?:로|으로)?\s*표기", line)
        if m:
            set_path(rules, "rebar.bar_prefix", m.group(1))
            hit.append(("rebar.bar_prefix", m.group(1)))
        if re.search(r"지시선.{0,20}(?:겹치지|안\s*겹|피해|회피|깔끔)", line):
            set_path(rules, "rebar.leader_avoid", True)
            hit.append(("rebar.leader_avoid", True))
        if re.search(r"철근\s*(?:간격)?\s*치수\s*(?:없음|사용\s*안|미사용|빼)", line):
            set_path(rules, "rebar_dim.enabled", False)
            hit.append(("rebar_dim.enabled", False))
        # 축척 자동: "도면 크기에 맞게 자동 조정", "축척 자동"
        if re.search(r"(?:도면\s*크기|용지|시트|축척|스케일).{0,12}(?:맞게|맞춰|자동)|자동\s*(?:축척|스케일)", line):
            set_path(rules, "scale_mode", "auto")
            hit.append(("scale_mode", "auto"))
        # 피복 공통 (흙/노출 구분 없음)
        if re.search(r"피복", line) and not any(p.startswith("rebar.") for p, _ in hit):
            m = re.search(r"피복\s*(?:두께)?\s*[:=]?\s*" + _NUM, line)
            if m:
                v = float(m.group(1))
                set_path(rules, "rebar.cover_soil", v)
                set_path(rules, "rebar.cover_exposed", v)
                hit += [("rebar.cover_soil", v), ("rebar.cover_exposed", v)]
        # 레이어 매핑: "레이어 치수=DIM-K" / "치수 레이어: D-DIM"
        m = re.search(r"(외곽|외형|철근|치수|문자|중심|해치|표|도곽)\s*레이어\s*[:=]?\s*([\w\-]+)", line) or \
            re.search(r"레이어\s*(외곽|외형|철근|치수|문자|중심|해치|표|도곽)\s*[:=]\s*([\w\-]+)", line)
        if m:
            logical = {"외곽": "OUTLINE", "외형": "OUTLINE", "철근": "REBAR", "치수": "DIM", "문자": "TEXT",
                       "중심": "CENTER", "해치": "HATCH", "표": "TABLE", "도곽": "BORDER"}[m.group(1)]
            rules.setdefault("layer_map", {})[logical] = m.group(2)
            hit.append((f"layer_map.{logical}", m.group(2)))
        (parsed if hit else unparsed).append({"line": line, "rules": hit})
    return {"rules": rules, "parsed": parsed, "unparsed": unparsed}


# ======================================================================= DXF
def _median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def _cluster_rows(values: list[float], tol: float) -> list[float]:
    vals = sorted(values)
    rows: list[list[float]] = []
    for v in vals:
        if rows and abs(v - rows[-1][-1]) <= tol:
            rows[-1].append(v)
        else:
            rows.append([v])
    return [sum(r) / len(r) for r in rows]


def resolve_color(doc, entity, value=None) -> int | None:
    """색 값(0=BYBLOCK, 256=BYLAYER)을 실제 ACI 번호로. value가 없으면 엔티티 색."""
    v = entity.dxf.get("color", 256) if value is None else value
    if v in (None, 0, 256):
        v = entity.dxf.get("color", 256)
        if v in (0, 256):
            try:
                v = abs(doc.layers.get(entity.dxf.layer).dxf.color)
            except Exception:
                return None
    return int(v)


def dim_colors(doc, e) -> dict:
    ov = e.override()
    return {"color.dim_line": resolve_color(doc, e, ov.get("dimclrd", 0)),
            "color.dim_ext": resolve_color(doc, e, ov.get("dimclre", 0)),
            "color.dim_text": resolve_color(doc, e, ov.get("dimclrt", 0))}


def learn_dxf(path: str | Path) -> dict:
    import ezdxf
    from ezdxf.entities import Dimension

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    obs: dict[str, list] = defaultdict(list)
    layer_use: dict[str, Counter] = defaultdict(Counter)
    dim_values = []
    texts = []
    arrows = Counter()
    # 치수선 위치 (방향별) — 줄 간격 학습
    h_lines: dict[tuple, list] = defaultdict(list)
    v_lines: dict[tuple, list] = defaultdict(list)
    first_offsets = []
    colors: dict[str, Counter] = defaultdict(Counter)
    rebar_fmts = Counter()
    seps = Counter()          # 천단위 구분 ('.', ',', '' = 구분 없음)
    circles = []              # 원형 기호 라벨 후보 (중심, 반지름, 색)

    for e in msp:
        t = e.dxftype()
        layer_use[t][e.dxf.layer] += 1
        if isinstance(e, Dimension):
            ov = e.override()
            scale = ov.get("dimscale", 1.0) or 1.0
            obs["scale"].append(scale)
            obs["dim.text_height"].append(ov.get("dimtxt", None))
            obs["dim.ext_offset"].append(ov.get("dimexo", None))
            obs["dim.ext_extend"].append(ov.get("dimexe", None))
            obs["dim.arrow_size"].append(ov.get("dimasz", None))
            obs["dim.text_gap"].append(ov.get("dimgap", None))
            obs["dim.decimals"].append(ov.get("dimdec", None))
            blk = (ov.get("dimblk", "") or ov.get("dimblk1", "") or "").upper().lstrip("_")
            arrows[ARROW_ALIASES.get(blk, blk or "CLOSED_FILLED")] += 1
            for k, v in dim_colors(doc, e).items():
                if v is not None:
                    colors[k][v] += 1
            fmt = rebar_dim_format_from_sample(e.dxf.get("text", "") or "")
            if fmt:
                rebar_fmts[fmt] += 1
            try:
                mv = e.get_measurement()
                dim_values.append(round(mv, 3))
            except Exception:
                mv = None
            dtxt = (e.dxf.get("text", "") or "").strip()
            if mv is not None and abs(mv) >= 1000 and dtxt in ("", "<>"):
                seps[""] += 1                                   # 측정값 그대로 → 2000
            elif dtxt:
                sp = thousands_sep_from_sample(dtxt)
                if sp:
                    seps[sp] += 1
            dimtype = e.dimtype & 7
            if dimtype in (0, 1):
                angle = round(e.dxf.get("angle", 0.0)) % 180
                dp = e.dxf.defpoint
                p1, p2 = e.dxf.get("defpoint2"), e.dxf.get("defpoint3")
                if p1 is None or p2 is None:
                    continue
                if angle == 0:
                    side = "below" if dp.y < min(p1.y, p2.y) else "above"
                    h_lines[(side, round(scale, 3))].append(dp.y)
                    first_offsets.append(min(abs(dp.y - p1.y), abs(dp.y - p2.y)) / scale)
                elif angle == 90:
                    side = "left" if dp.x < min(p1.x, p2.x) else "right"
                    v_lines[(side, round(scale, 3))].append(dp.x)
                    first_offsets.append(min(abs(dp.x - p1.x), abs(dp.x - p2.x)) / scale)
        elif t in ("TEXT", "MTEXT"):
            h = e.dxf.char_height if t == "MTEXT" else e.dxf.height
            content = e.plain_text() if t == "MTEXT" else e.dxf.text
            ins = e.dxf.insert
            if t == "TEXT" and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)):
                ins = e.dxf.get("align_point", ins) or ins     # 가운데 정렬 문자는 정렬점이 실제 위치
            texts.append({"text": content, "height": h, "layer": e.dxf.layer,
                          "style": e.dxf.get("style", "Standard"), "pos": (ins.x, ins.y),
                          "color": resolve_color(doc, e)})
        elif t == "CIRCLE":
            circles.append(((e.dxf.center.x, e.dxf.center.y), e.dxf.radius, resolve_color(doc, e)))

    scale = _median(obs["scale"]) or 1.0
    # 줄 간격
    spacings = []
    for groups in (h_lines, v_lines):
        for (side, sc), coords in groups.items():
            rows = _cluster_rows(coords, tol=0.5 * sc)
            for a, b in zip(rows, rows[1:]):
                gap = abs(b - a) / sc
                if 2.0 <= gap <= 30.0:
                    spacings.append(gap)
    learned: dict = {}
    if obs["scale"]:
        learned["scale"] = scale
    for key in ("dim.text_height", "dim.ext_offset", "dim.ext_extend", "dim.arrow_size", "dim.text_gap"):
        v = _median(obs[key])
        if v is not None:
            set_path(learned, key, round(float(v), 3))
    if obs["dim.decimals"]:
        set_path(learned, "dim.decimals", int(Counter(obs["dim.decimals"]).most_common(1)[0][0]))
    if arrows:
        set_path(learned, "dim.arrow", arrows.most_common(1)[0][0])
    if spacings:
        set_path(learned, "dim.row_spacing", round(_median(spacings), 2))
    if first_offsets:
        # 가장 가까운 줄들의 거리 (하위 사분위)
        fo = sorted(first_offsets)[: max(len(first_offsets) // 4, 1)]
        set_path(learned, "dim.first_offset", round(_median(fo), 2))

    if seps:
        set_path(learned, "dim.thousands_sep", seps.most_common(1)[0][0])
    # 철근 표기: 원 안 기호(①, 4-2, W1) + 규격 문자(H13/D13) → 원형 기호 라벨 방식·머리글자·색
    bar_txt = [tx for tx in texts if re.fullmatch(r"\s*([HD])\d{2}\s*(?:@\s*\d+)?\s*", tx["text"] or "")]
    bubbles = 0
    bubble_cols = Counter()
    for (cx, cy), r, col in circles:
        inside = [tx for tx in texts if tx.get("pos") and math.dist(tx["pos"], (cx, cy)) <= r * 1.05
                  and re.fullmatch(r"\s*[A-Z]?\d{0,2}[A-Z]?(?:-\d{1,2})?\s*", tx["text"] or "")
                  and (tx["text"] or "").strip()]
        if inside and r / scale <= 6:
            bubbles += 1
            if col is not None:
                bubble_cols[col] += 1
    if bubbles >= 2:
        set_path(learned, "rebar.label_style", "bubble")
        if bubble_cols:
            set_path(learned, "color.leader", bubble_cols.most_common(1)[0][0])
    if bar_txt:
        pre = Counter(re.match(r"\s*([HD])", tx["text"]).group(1) for tx in bar_txt)
        set_path(learned, "rebar.bar_prefix", pre.most_common(1)[0][0])
        bc = Counter(tx["color"] for tx in bar_txt if tx.get("color") is not None)
        if bc:
            set_path(learned, "color.bar_text", bc.most_common(1)[0][0])

    # 문자 높이 (출력 mm)
    paper_h = [round(tx["height"] / scale, 2) for tx in texts if tx["height"]]
    if paper_h:
        cnt = Counter(paper_h)
        set_path(learned, "text.note_height", cnt.most_common(1)[0][0])
        set_path(learned, "text.title_height", max(paper_h))
    # 글꼴
    style_names = Counter(tx["style"] for tx in texts)
    if style_names:
        sname = style_names.most_common(1)[0][0]
        if sname in doc.styles:
            font = doc.styles.get(sname).dxf.get("font", "")
            if font:
                set_path(learned, "text.font", font)

    # 레이어 매핑 — 엔티티 종류 다수결 + 키워드
    layer_map = {}
    used = {n for c in layer_use.values() for n in c}
    all_layers = [l.dxf.name for l in doc.layers]
    for logical, kws in LAYER_KEYWORDS.items():
        cands = [n for n in all_layers if n in used and any(k.upper() in n.upper() for k in kws)]
        exact = [n for n in cands if n.upper() == logical]
        if exact or cands:
            layer_map[logical] = (exact or cands)[0]
    # 키워드로 못 찾으면 엔티티 종류 다수결
    if "DIM" not in layer_map and layer_use["DIMENSION"]:
        layer_map["DIM"] = layer_use["DIMENSION"].most_common(1)[0][0]
    txt_layers = layer_use["TEXT"] + layer_use["MTEXT"]
    if "TEXT" not in layer_map and txt_layers:
        layer_map["TEXT"] = txt_layers.most_common(1)[0][0]
    # 구조물(외형선) 색 — 외곽 레이어 선의 실제 색 다수결
    out_layer = layer_map.get("OUTLINE", "OUTLINE")
    if out_layer in doc.layers:
        for e in msp.query(f'LWPOLYLINE LINE POLYLINE ARC[layer=="{out_layer}"]'):
            c = resolve_color(doc, e)
            if c is not None:
                colors["color.outline"][c] += 1
    for k, cnt in colors.items():
        set_path(learned, k, cnt.most_common(1)[0][0])
    # 철근 간격 치수 표기 — 치수 문자 우선, 없으면 일반 문자
    if not rebar_fmts:
        for tx in texts:
            fmt = rebar_dim_format_from_sample(tx["text"] or "")
            if fmt:
                rebar_fmts[fmt] += 1
    if rebar_fmts:
        set_path(learned, "rebar_dim.format", rebar_fmts.most_common(1)[0][0])
        set_path(learned, "rebar_dim.enabled", True)
    layer_map = {k: v for k, v in layer_map.items() if v != k}
    if layer_map:
        learned["layer_map"] = layer_map

    notes = [tx["text"] for tx in texts if re.match(r"^\s*(\d+[.)]|주\)|※|NOTE)", tx["text"] or "")]
    return {"source": str(path), "format": "dxf", "learned": learned, "notes": notes,
            "dim_values": dim_values, "n_dimensions": len(obs["scale"]), "n_texts": len(texts),
            "layers": all_layers}


# ======================================================================= PDF / 이미지
_DIM_NUM = re.compile(r"(?<![\d.])(\d{2,5})(?![\d.])")


def learn_pdf(path: str | Path) -> dict:
    import fitz

    doc = fitz.open(str(path))
    lines, n_vec = [], 0
    for page in doc:
        lines += [l for l in page.get_text("text").splitlines() if l.strip()]
        try:
            n_vec += len(page.get_drawings())
        except Exception:
            pass
    text = "\n".join(lines)
    learned: dict = {}
    m = re.search(r"(?:S\s*=\s*|축척\s*:?\s*)1\s*[:/]\s*(\d+)", text)
    if m:
        learned["scale"] = float(m.group(1))
    notes = [l for l in lines if re.match(r"^\s*(\d+[.)]|주\)|※|NOTE)", l)]
    dims = [float(x) for l in lines for x in _DIM_NUM.findall(l)]
    return {"source": str(path), "format": "pdf", "learned": learned, "notes": notes,
            "dim_values": dims, "text": text[:20000], "n_vectors": n_vec, "pages": len(doc)}


def ocr_available() -> bool:
    try:
        import shutil

        import pytesseract  # noqa: F401
        return shutil.which("tesseract") is not None
    except Exception:
        return False


def learn_image(path: str | Path) -> dict:
    from PIL import Image

    im = Image.open(str(path))
    out = {"source": str(path), "format": "image", "learned": {}, "notes": [], "dim_values": [],
           "size": im.size}
    if ocr_available():
        import pytesseract
        text = pytesseract.image_to_string(im, lang="kor+eng")
        lines = [l for l in text.splitlines() if l.strip()]
        out["text"] = text
        out["notes"] = [l for l in lines if re.match(r"^\s*(\d+[.)]|주\)|※|NOTE)", l)]
        out["dim_values"] = [float(x) for l in lines for x in _DIM_NUM.findall(l)]
        m = re.search(r"1\s*[:/]\s*(\d+)", text)
        if m:
            out["learned"]["scale"] = float(m.group(1))
    else:
        out["warning"] = "OCR 엔진(tesseract)이 없어 이미지 문자 인식을 건너뜀 — 이미지 비교(일치검사)는 가능"
    return out


def learn_file(path: str | Path) -> dict:
    ext = Path(path).suffix.lower()
    if ext == ".dxf":
        return learn_dxf(path)
    if ext == ".pdf":
        return learn_pdf(path)
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"):
        return learn_image(path)
    raise ValueError(f"지원하지 않는 형식: {ext}")


# ======================================================================= 통합
def _merge_learned(results: list[dict]) -> dict:
    """여러 샘플의 학습값을 규칙별 중앙값(수치) / 최빈값(문자)으로 통합."""
    from .standards import flatten

    acc: dict[str, list] = defaultdict(list)
    layer_maps: dict[str, Counter] = defaultdict(Counter)
    for r in results:
        lm = r["learned"].get("layer_map", {})
        for k, v in lm.items():
            layer_maps[k][v] += 1
        for k, v in flatten({k: v for k, v in r["learned"].items() if k != "layer_map"}).items():
            acc[k].append(v)
    merged: dict = {}
    for k, vals in acc.items():
        if all(isinstance(v, (int, float)) for v in vals):
            v = statistics.median(vals)
            v = int(v) if all(isinstance(x, int) for x in vals) else round(float(v), 3)
        else:
            v = Counter(vals).most_common(1)[0][0]
        set_path(merged, k, v)
    if layer_maps:
        merged["layer_map"] = {k: c.most_common(1)[0][0] for k, c in layer_maps.items()}
    return merged


def build_profile(files: list[str | Path], instructions_text: str = "",
                  base: Profile | None = None) -> tuple[Profile, dict]:
    results = [learn_file(f) for f in files]
    learned = _merge_learned(results) if results else {}
    # 도면 주기 문장도 지시사항으로 해석 (명시 지시사항이 우선)
    note_text = "\n".join(n for r in results for n in r.get("notes", []))
    from_notes = parse_instructions(note_text)
    explicit = parse_instructions(instructions_text)
    from .standards import deep_merge

    base = base or Profile()
    prof = Profile(
        learned=deep_merge(deep_merge(base.learned, learned), from_notes["rules"]),
        instructions=deep_merge(base.instructions, explicit["rules"]),
        meta={"sources": [r["source"] for r in results],
              "instructions_text": "\n".join(filter(None, [base.meta.get("instructions_text", ""), instructions_text])),
              "n_samples": len(results) + base.meta.get("n_samples", 0)},
    )
    report = {
        "samples": [{k: v for k, v in r.items() if k not in ("text", "dim_values")} |
                    {"n_dim_values": len(r.get("dim_values", []))} for r in results],
        "learned": learned,
        "notes_rules": from_notes,
        "instructions": explicit,
    }
    return prof, report
