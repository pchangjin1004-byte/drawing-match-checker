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
    "LEADER": ["LEAL", "LEADER", "LEAD", "지시"],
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
        # 임의 축척: "작은 단면은 임의 축척으로 확대", "표준 축척만 사용"
        if re.search(r"임의\s*(?:축척|스케일)|(?:축척|스케일).{0,10}임의", line):
            set_path(rules, "scale_free", True)
            set_path(rules, "scale_mode", "auto")
            hit += [("scale_free", True), ("scale_mode", "auto")]
        elif re.search(r"표준\s*(?:축척|스케일)\s*만", line):
            set_path(rules, "scale_free", False)
            hit.append(("scale_free", False))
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


STD_SCALES = [10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 150, 200, 250, 300, 500]


def dim_scale(style: str, dimscale: float, dimtxt: float | None) -> float:
    """치수 하나의 도면 축척. DIMSCALE>1이면 그 값, 아니면 스타일 이름 끝 숫자(일반도면_0030 → 30),
    그것도 없으면 문자 높이가 2.5~3.5mm가 되는 표준 축척 (모형 크기로 만든 스타일)."""
    if dimscale and dimscale > 1.0001:
        return float(dimscale)
    m = re.search(r"(?<!\d)(\d{2,4})\s*$", style or "")
    if m and 5 <= int(m.group(1)) <= 1000:
        return float(int(m.group(1)))
    if dimtxt and dimtxt > 10:
        return float(min(STD_SCALES, key=lambda s: abs(dimtxt / s - 3.0)))
    return 1.0


def clean_dim_text(t: str, measured: float | None = None) -> str:
    """치수 문자 서식 코드 제거: '\\A1;8@150=1.200' → '8@150=1.200', '3@150\\X=<>' → '3@150=<>'.
    measured를 주면 '<>'를 측정값으로 바꾼다 (표기 형식 학습용)."""
    t = re.sub(r"\\[AaCcHhQqTtWwFf][^;]*;", "", t or "")
    t = t.replace("\\X", "").replace("\\P", " ").replace("{", "").replace("}", "").strip()
    if measured is not None:
        t = t.replace("<>", f"{measured:.0f}")
    return t


def learn_bubbles(msp, doc, texts, circles, scale) -> dict:
    """원형 기호 라벨 학습: 원(반지름) 안 기호 문자, 선반 위치(원 아래 접선/원 중심), 지시선 각도·끝 표시(사선 틱)."""
    out: dict = {}
    lines = [((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y), e) for e in msp.query("LINE")]
    found = []
    for (cx, cy), r, col in circles:
        if not (1.5 <= r / scale <= 8):
            continue
        inside = [tx for tx in texts if tx.get("pos") and math.dist(tx["pos"], (cx, cy)) <= r * 1.05
                  and re.fullmatch(r"\s*[A-Z]{0,2}\d{0,2}[A-Z]?(?:-\d{1,2})?\s*", tx["text"] or "")
                  and (tx["text"] or "").strip()]
        if not inside:
            continue
        rec = {"r": r / scale, "col": col, "mark_col": inside[0].get("color"), "mark_h": inside[0]["height"] / scale}
        # 선반: 원과 x가 겹치는 수평선 — 원 아래 접선(under) 또는 중심 통과(center)
        for a, b, e in lines:
            if abs(a[1] - b[1]) > r * 0.05 or max(a[0], b[0]) < cx - r or min(a[0], b[0]) > cx + r:
                continue
            dy = a[1] - cy
            if abs(dy + r) <= r * 0.25:
                rec["shelf"] = "under"
            elif abs(dy) <= r * 0.25:
                rec["shelf"] = "center"
            else:
                continue
            rec["shelf_col"] = resolve_color(doc, e)
            far = a if abs(a[0] - cx) > abs(b[0] - cx) else b
            rec["shelf_len"] = abs(a[0] - b[0]) / scale
            # 지시선: 선반 끝에서 출발하는 선
            for c, d, e2 in lines:
                if e2 is e:
                    continue
                if math.dist(c, far) < r * 0.1 or math.dist(d, far) < r * 0.1:
                    end = d if math.dist(c, far) < r * 0.1 else c
                    ang = math.degrees(math.atan2(abs(end[1] - far[1]), abs(end[0] - far[0]) + 1e-9))
                    rec.setdefault("angles", []).append(ang)
                    rec["leader_col"] = resolve_color(doc, e2)
                    # 끝 표시: 지시선 끝에서 짧은 45° 선 (사선 틱)
                    for f, g, e3 in lines:
                        L = math.dist(f, g) / scale
                        mid = ((f[0] + g[0]) / 2, (f[1] + g[1]) / 2)
                        # 지시선 위(끝 쪽 절반)에 놓인 짧은 45° 선 — 철근을 가리키는 틱
                        t = ((mid[0] - far[0]) * (end[0] - far[0]) + (mid[1] - far[1]) * (end[1] - far[1])) / max(
                            math.dist(far, end) ** 2, 1e-9)
                        px, py = far[0] + (end[0] - far[0]) * t, far[1] + (end[1] - far[1]) * t
                        if 0.8 <= L <= 4 and 0.5 <= t <= 1.05 and math.dist(mid, (px, py)) < r * 0.2:
                            a3 = math.degrees(math.atan2(abs(g[1] - f[1]), abs(g[0] - f[0]) + 1e-9))
                            if 30 <= a3 <= 60:
                                rec["tick"] = L
            break
        found.append(rec)
    if len(found) < 2:
        return out
    med = lambda v: round(statistics.median(v), 2)
    out["rebar.label_style"] = "bubble"
    out["rebar.bubble_radius"] = med([f["r"] for f in found])
    shelves = Counter(f.get("shelf") for f in found if f.get("shelf"))
    if shelves:
        out["rebar.bubble_shelf"] = shelves.most_common(1)[0][0]
    angs = [a for f in found for a in f.get("angles", [])]
    if angs:   # 지시선 대부분이 수평이면 수평 지시선을 선호
        out["rebar.leader_horizontal"] = sum(a <= 10 for a in angs) / len(angs) >= 0.3
    ticks = [f["tick"] for f in found if f.get("tick")]
    with_leader = sum(1 for f in found if f.get("angles"))
    if len(ticks) >= max(2, with_leader // 5):
        out["rebar.leader_end"] = "tick"
        out["rebar.tick_size"] = med(ticks)
    lens = [f["shelf_len"] for f in found if f.get("shelf_len")]
    if lens:
        out["rebar.shelf_length"] = med(lens)
    for key, field in (("color.leader", "leader_col"), ("color.bubble", "col"), ("color.mark_text", "mark_col")):
        c = Counter(f.get(field) for f in found if f.get(field) is not None)
        if key == "color.bubble" and not c:
            c = Counter(f.get("shelf_col") for f in found if f.get("shelf_col") is not None)
        if c:
            out[key] = c.most_common(1)[0][0]
    return out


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
    vchains = []              # 연직 철근 간격 체인 (치수선 x, 중간 y, 축척)
    seps = Counter()          # 천단위 구분 ('.', ',', '' = 구분 없음)
    circles = []              # 원형 기호 라벨 후보 (중심, 반지름, 색)

    for e in msp:
        t = e.dxftype()
        layer_use[t][e.dxf.layer] += 1
        if isinstance(e, Dimension):
            ov = e.override()
            dsc = ov.get("dimscale", 1.0) or 1.0
            # 치수 스타일을 모형 크기로 만든 도면(DIMSCALE=1, '일반도면_0030' 문자 90)은 축척을 스타일에서 읽는다
            scale = dim_scale(e.dxf.get("dimstyle", ""), dsc, ov.get("dimtxt"))
            k = dsc / scale     # 스타일 값 → 출력 mm
            obs["scale"].append(scale)
            for key, var in (("dim.text_height", "dimtxt"), ("dim.ext_offset", "dimexo"),
                             ("dim.ext_extend", "dimexe"), ("dim.arrow_size", "dimasz"), ("dim.text_gap", "dimgap")):
                v = ov.get(var, None)
                obs[key].append(None if v is None else v * k)
            obs["dim.decimals"].append(ov.get("dimdec", None))
            blk = (ov.get("dimblk", "") or ov.get("dimblk1", "") or "").upper().lstrip("_")
            arrows[ARROW_ALIASES.get(blk, blk or "CLOSED_FILLED")] += 1
            for k, v in dim_colors(doc, e).items():
                if v is not None:
                    colors[k][v] += 1
            fmt = rebar_dim_format_from_sample(clean_dim_text(e.dxf.get("text", "") or "", 1000))
            if "@" in (e.dxf.get("text", "") or "") and round(e.dxf.get("angle", 0.0)) % 180 == 90:
                p1, p2 = e.dxf.get("defpoint2"), e.dxf.get("defpoint3")
                if p1 is not None and p2 is not None:   # 연직 철근 체인 — 구조물까지 거리는 뒤에서 계산
                    vchains.append((e.dxf.defpoint.x, (p1.y + p2.y) / 2, scale))
            if fmt:
                rebar_fmts[fmt] += 1
            try:
                mv = e.get_measurement()
                dim_values.append(round(mv, 3))
            except Exception:
                mv = None
            dtxt = clean_dim_text(e.dxf.get("text", "") or "")
            if dtxt and "<>" not in dtxt:     # 직접 쓴 문자만 근거로 (CAD 측정값에는 천단위 기능이 없음)
                sp = thousands_sep_from_sample(dtxt)
                if sp:
                    seps[sp] += 1
            dimtype = e.dimtype & 7
            if dimtype in (0, 1) and not e.dxf.get("dimstyle", "").startswith("_"):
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
    # 문자·기호 크기는 가장 많이 쓴 축척으로 환산 (뷰마다 축척이 다르면 다수결)
    if obs["scale"]:
        scale = Counter(obs["scale"]).most_common(1)[0][0]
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
    # 철근 표기: 원 안 기호(①, 4-2, W1) + 규격 문자(H13/D13) → 원형 기호 라벨 방식·크기·색·지시선 모양
    bar_txt = [tx for tx in texts if re.fullmatch(r"\s*([HD])\d{2}\s*(?:@\s*\d+)?\s*", tx["text"] or "")]
    bub = learn_bubbles(msp, doc, texts, circles, scale)
    for k, v in bub.items():
        set_path(learned, k, v)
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
        # 제목: 주기보다 1.5배 이상 큰 문자 중 가장 많이 쓴 높이 (도곽 표제 같은 최대 문자는 제외)
        note = cnt.most_common(1)[0][0]
        big = Counter(h for h in paper_h if h >= note * 1.5)
        set_path(learned, "text.title_height", big.most_common(1)[0][0] if big else max(paper_h))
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
        if cands:   # 키워드가 맞는 레이어 중 실제로 가장 많이 쓴 것 (TEXT 23개 < CS-TEXT 238개)
            cnt = lambda n: sum(c[n] for c in layer_use.values())
            exact = [n for n in cands if n.upper() == logical]
            best = max(cands, key=cnt)
            layer_map[logical] = exact[0] if exact and cnt(exact[0]) >= cnt(best) * 0.5 else best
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
    # 좌·우 라벨 자리: 연직 철근 체인 ~ 가장 가까운 콘크리트 연직선 거리 − 첫 치수선 거리
    if vchains and out_layer in doc.layers:
        vsegs = []
        for e in msp.query(f'LINE LWPOLYLINE[layer=="{out_layer}"]'):
            pts = ([(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)] if e.dxftype() == "LINE"
                   else [(p[0], p[1]) for p in e.get_points()] + ([] if not e.closed else [tuple(e.get_points()[0][:2])]))
            vsegs += [(a, b) for a, b in zip(pts, pts[1:]) if abs(a[0] - b[0]) < 1e-3 and abs(a[1] - b[1]) > 1]
        dists = []
        for x, y, sc in vchains:
            c = [abs(a[0] - x) / sc for a, b in vsegs if min(a[1], b[1]) <= y <= max(a[1], b[1])]
            if c and min(c) < 80:
                dists.append(min(c))
        fo = (learned.get("dim") or {}).get("first_offset")
        if dists and fo:
            z = round(statistics.median(dists) - fo, 1)
            set_path(learned, "dim.label_zone", max(z, 0.0) if z >= 3 else 0.0)
    # 철근 색 — 철근 레이어 선·블록(점) 실제 색 다수결
    bar_layer = layer_map.get("REBAR", "REBAR")
    if bar_layer in doc.layers:
        for e in msp.query(f'LWPOLYLINE LINE POLYLINE ARC INSERT CIRCLE[layer=="{bar_layer}"]'):
            c = resolve_color(doc, e)
            if c is not None:
                colors["color.rebar"][c] += 1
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
