"""기존 구조계산서·내역서 불러오기.

엑셀(xlsx)·PDF·Word(docx)·텍스트·이미지(OCR) 또는 붙여넣은 글(엑셀 셀 복사 포함)에서
  1) 형식(L형 옹벽 등)과 하중 타입(도로/철도)을 추정하고
  2) 입력값(치수·재료·토질정수·하중)을 찾아 형식별 입력 키로 바꾸고 (단위 환산 포함)
  3) 기존 결과값(전도·활동 안전율, 지반반력, 콘크리트·철근·거푸집 수량, 합계)을 뽑아
     프로그램 계산 결과와 비교할 수 있게 한다.

찾은 값마다 근거가 된 원문 줄을 같이 돌려준다. 인식 결과는 참고용 — 적용 전에 사용자가 확인한다.
"""
from __future__ import annotations

import math
import re
import zipfile
from pathlib import Path

from .calc import CALCULATORS

# ---------------------------------------------------------------- 숫자·단위
_NUM = r"(?<![A-Za-z가-힣_\d.α-ωΑ-Ωϕ])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NUM_RE = re.compile(_NUM)
_UNIT_RE = re.compile(
    r"^\s*(kgf\s*/\s*cm\s*[2²]|kgf/㎠|tf\s*/\s*m\s*[3³]|tf\s*/\s*m\s*[2²]|kN\s*/\s*m\s*[3³]|kN\s*/\s*m\s*[2²]|"
    r"kN/㎥|kN/㎡|t/㎡|t/㎥|MPa|N/mm[2²]|kPa|mm|cm|m(?![\w/²³])|°|도(?![가-힣])|kN·?m|kN)", re.I)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _unit_after(text: str, pos: int) -> str:
    m = _UNIT_RE.match(text[pos:pos + 16].replace("|", " "))
    return re.sub(r"\s", "", m.group(1)).lower() if m else ""


# ---------------------------------------------------------------- 입력값 패턴
# (키 후보들, 라벨 정규식, 단위 종류) — 위에서부터 먼저 맞는 패턴이 그 줄을 가져간다(구체적인 것을 위에)
# 키 후보가 여러 개면 형식에 있는 첫 키를 쓴다 (예: 저판 두께 → L형은 D, U형은 tb)
INPUT_PATTERNS: list[tuple[tuple[str, ...], str, str]] = [
    (("cover_soil",), r"피복[^|\d]{0,12}(흙|토|지중|매립)|(흙|토)\s*(에\s*)?접[^|\d]{0,6}피복", "mm"),
    (("cover_exposed",), r"피복[^|\d]{0,12}(노출|외기|대기)|노출[^|\d]{0,6}피복", "mm"),
    (("t_top",), r"\bt\s*1\s*[=:]", "m"),
    (("t_bot",), r"\bt\s*2\s*[=:]", "m"),
    (("t_top",), r"벽체?\s*상단\s*두께|상단\s*(벽체?\s*)?두께|벽체?\s*두께\s*\(?\s*상단", "m"),
    (("t_bot",), r"벽체?\s*하단\s*두께|하단\s*(벽체?\s*)?두께|벽체?\s*두께\s*\(?\s*하단", "m"),
    (("t_root",), r"고정단\s*두께|캔틸레버\s*(고정단|근원부?)\s*두께", "m"),
    (("t_tip",), r"(끝단|자유단|선단)\s*두께", "m"),
    (("tt",), r"상부\s*슬래브\s*두께|상판\s*두께|정판\s*두께|상부\s*슬래브\s*t", "m"),
    (("tb",), r"하부\s*슬래브\s*두께|하판\s*두께|저판\s*슬래브\s*두께", "m"),
    (("D", "tb"), r"저판\s*두께|기초\s*판?\s*두께", "m"),
    (("tw",), r"측벽\s*두께", "m"),
    (("tp", "t_top"), r"(PC\s*)?벽판\s*두께|패널\s*두께", "m"),
    (("toe",), r"앞굽\s*(길이|폭)?|\btoe\b", "m"),
    (("__heel",), r"뒷굽\s*(길이|폭)?|\bheel\b", "m"),
    (("__B_out", "B"), r"(전체|외측|외부|외곽)\s*폭|외\s*폭|총\s*폭", "m"),
    (("__H_out", "H"), r"(전체|외측|외부|외곽)\s*높이|외\s*높이", "m"),
    (("B",), r"저판\s*(폭|너비|길이)|기초\s*(폭|너비)|\bB\s*[=:]", "m"),
    (("L",), r"기초\s*길이|선로\s*방향\s*길이", "m"),
    (("W_in", "Wi"), r"내\s*폭|내공\s*폭|순\s*폭|통수\s*폭", "m"),
    (("Hw", "Hi"), r"내측\s*높이|내공\s*높이|수로\s*(내측\s*)?높이|순\s*높이", "m"),
    (("H",), r"(옹벽|벽체|전체|구조물)\s*(의\s*)?높이|높이\s*\(?\s*H\b|\bH\s*[=:]", "m"),
    (("haunch",), r"헌치", "m"),
    (("D", "tb"), r"(?<![A-Za-z])D\s*[=:]", "m"),
    (("length",), r"옹벽\s*연장\s*\(\s*L\s*\)", "m"),
    (("length",), r"(PC|제품|블록|부재)\s*(1\s*개\s*)?(길이|연장)|1\s*개\s*(당\s*)?길이|단위\s*(제품\s*)?길이|제작\s*길이", "m"),
    (("Lc",), r"캔틸레버\s*길이|점검로\s*폭|돌출\s*길이", "m"),
    (("Hc",), r"토피|복토\s*(고|두께|높이)", "m"),
    (("De",), r"근입\s*(깊이|장)|근입\s*길이", "m"),
    (("spacing",), r"(H\s*-?\s*PILE|파일|말뚝|엄지\s*말뚝)\s*(설치\s*)?간격", "m"),
    (("fck",), r"\bf\s*ck\b|콘크리트\s*(의\s*)?(설계\s*기준\s*)?(압축\s*)?강도|설계\s*기준\s*(압축\s*)?강도", "MPa"),
    (("fy",), r"\bf\s*y\b|철근\s*(의\s*)?(설계\s*)?(기준\s*)?(항복\s*)?강도|항복\s*강도", "MPa"),
    (("gamma_c",), r"(철근\s*)?콘크리트\s*(의\s*)?단위\s*(체적\s*)?중량|γ\s*c\b", "kN/m3"),
    (("gamma_sat",), r"포화\s*단위\s*(체적\s*)?중량|γ\s*sat", "kN/m3"),
    (("gamma",), r"(흙|토사|뒷채움|배면토|성토|흙의)\s*(의\s*)?단위\s*(체적\s*)?중량|습윤\s*단위\s*(체적\s*)?중량|γ\s*t\b|단위\s*중량\s*γ", "kN/m3"),
    (("phi",), r"내부\s*마찰각|전단\s*저항각|[φΦϕ]\s*[=:]", "deg"),
    (("cb",), r"부착력", "kPa"),
    (("c",), r"점착력|\bc\s*[=:]", "kPa"),
    (("beta",), r"배면\s*(경사|경사각)|성토\s*경사|지표\s*경사|β\s*[=:]", "deg"),
    (("qa",), r"허용\s*지지력|허용\s*지내력|\bq\s*a\s*[=:]|[≤<]\s*=?\s*q\s*a\b", "kPa"),
    (("mu",), r"마찰\s*계수|μ\s*[=:]|tan\s*δ", "ratio"),
    (("q_crowd",), r"군집\s*하중", "kPa"),
    (("__qd",), r"과재\s*사\s*하중|상재\s*사\s*하중", "kPa"),
    (("__ql",), r"과재\s*활\s*하중|상재\s*활\s*하중", "kPa"),
    (("q",), r"상재\s*하중", "kPa"),
    (("__cf_t",), r"부벽\s*두께", "m"),
    (("__cf_s",), r"부벽\s*간격", "m"),
    (("__Df",), r"전면\s*토피고?|근입\s*깊이\s*\(\s*Df", "m"),
    (("hw",), r"지하\s*수위", "m"),
    (("kh",), r"수평\s*지진\s*계수|\bk\s*h\s*[=:]", "ratio"),
    (("impact",), r"충격\s*계수", "ratio"),
    (("N",), r"\bN\s*값|\bN\s*치|표준\s*관입", "count"),
    (("M0",), r"\bM\s*0\b|전주\s*(반력\s*)?모멘트|기초\s*작용\s*모멘트", "kNm"),
    (("H0",), r"\bH\s*0\b|전주\s*(반력\s*)?수평력", "kN"),
    (("V0",), r"\bV\s*0\b|전주\s*(반력\s*)?연직력", "kN"),
    (("__total_length",), r"(총|시공|설치|계획)\s*연장|연장\s*\(?\s*L?\s*\)?\s*[=:]", "m"),
]
_INPUT_RES = [(keys, re.compile(rx, re.I), kind) for keys, rx, kind in INPUT_PATTERNS]

# 값의 상식 범위 (벗어나면 '확인 필요'로 표시하고 기본 선택 해제)
RANGES = {
    "H": (0.3, 30), "B": (0.3, 30), "t_top": (0.05, 3), "t_bot": (0.05, 3), "D": (0.05, 3), "toe": (0, 10),
    "W_in": (0.1, 20), "Wi": (0.3, 20), "Hw": (0.1, 20), "Hi": (0.3, 20), "tw": (0.05, 3), "tb": (0.05, 3),
    "tt": (0.05, 3), "tp": (0.05, 1), "haunch": (0, 1), "length": (0.3, 20), "Lc": (0.2, 5), "L": (0.3, 20),
    "t_root": (0.05, 1), "t_tip": (0.05, 1), "Hc": (0, 30), "De": (0.5, 40), "spacing": (0.3, 5),
    "fck": (15, 100), "fy": (200, 700), "gamma_c": (20, 27), "gamma": (12, 23), "gamma_sat": (14, 24),
    "phi": (0, 50), "c": (0, 300), "cb": (0, 300), "beta": (0, 45), "qa": (20, 5000), "mu": (0.1, 1.2),
    "q": (0, 200), "q_crowd": (0, 20), "hw": (0, 30), "kh": (0, 0.5), "impact": (0, 1), "N": (0, 100),
    "cover_soil": (20, 150), "cover_exposed": (20, 150), "__total_length": (0.5, 100000),
    "M0": (0, 10000), "H0": (0, 2000), "V0": (0, 5000),
    "__heel": (0, 10), "__B_out": (0.3, 40), "__H_out": (0.3, 40), "__qd": (0, 200), "__ql": (0, 200),
    "__cf_t": (0.1, 2), "__cf_s": (0.5, 10), "__Df": (0, 10),
}
# 형식별 내부 키(유도용): 뒷굽 → 저판 폭, 외폭·외고 → 내폭·내고
_WALL_REF = {"__heel", "__qd", "__ql", "__cf_t", "__cf_s", "__Df"}
DERIVE_KEYS = {"lwall": _WALL_REF, "platform": _WALL_REF, "cfwall": _WALL_REF, "uflume": {"__B_out", "__H_out", "__qd", "__ql"},
               "pcbox": {"__B_out", "__H_out"}, "vwall": {"__qd", "__ql"}}
REF_LABELS = {"__cf_t": ("부벽 두께", "m"), "__cf_s": ("부벽 간격", "m"), "__Df": ("전면 토피고 Df", "m"),
              "__key_t": ("활동방지벽 두께", "m"), "__key_h": ("활동방지벽 높이", "m"),
              "__cf_len": ("부벽 하단 길이", "m"), "__pc_len": ("PC 구간 길이", "m"),
              "__cip_len": ("현타 구간 길이", "m"), "__qd": ("과재 사하중", "kN/m²"), "__ql": ("과재 활하중", "kN/m²")}

# ---------------------------------------------------------------- 철근 (D19@200, H19-200, D19 CTC 200)
BAR_RE = re.compile(r"(?<![A-Za-z])([DH])\s*(10|13|16|19|22|25|29|32)\s*"
                    r"(?:(?:@|-|×)\s*(?:C\.?\s*T\.?\s*C\.?)?|C\.?\s*T\.?\s*C\.?)\s*(\d{2,3})(?![\d.])(?!\s*EA)")
BAR_GROUP_WORDS = {
    "lwall": [("dist", r"배력|분배|수평\s*철근|온도"), ("toe", r"앞굽"), ("heel", r"뒷굽|저판|기초"),
              ("stem", r"벽체|스템|수직|주철근")],
    "uflume": [("dist", r"배력|분배|온도"), ("slab_top", r"저판\s*\(?\s*(중앙|상면)|상면"),
               ("slab", r"저판|하면"), ("wall", r"측벽|벽체")],
    "pcbox": [("dist", r"배력|분배|온도"), ("out", r"외측|우각"), ("in", r"내측|중앙")],
    "vwall": [("dist", r"배력|분배|온도"), ("panel", r"벽판|패널|주철근")],
    "cpole": [("dist", r"배력|분배|온도"), ("main", r"주철근|주근|블록|측면")],
    "walkway": [("dist", r"배력|분배|온도"), ("main", r"주철근|주근|고정단|상면")],
}
BAR_GROUP_WORDS["platform"] = BAR_GROUP_WORDS["lwall"]
BAR_GROUP_WORDS["cfwall"] = BAR_GROUP_WORDS["lwall"]


# ---------------------------------------------------------------- 학습한 라벨 (사용자가 지정한 '라벨 → 입력 키')
def aliases_path() -> Path:
    import os
    return Path(os.environ.get("DRAWMATCH_WORKSPACE", "workspace")) / "import_aliases.json"


def norm_label(t: str) -> str:
    """라벨 비교용 정규화: 공백·숫자·단위·기호 제거."""
    t = re.sub(r"\(.*?\)|\[.*?\]", "", t or "")
    t = re.sub(r"(mm|cm|kN|MPa|kPa|m2|m3|㎡|㎥|tf|kgf)", "", t, flags=re.I)
    return re.sub(r"[\s\d.,:=|/·\-_~°%]+", "", t).lower()


def load_aliases() -> dict:
    import json
    try:
        return json.loads(aliases_path().read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def learn_alias(label: str, key: str, kind: str | None = None) -> dict:
    """라벨을 입력 키로 학습해 저장 (다음 불러오기부터 자동 인식). key가 빈 문자열이면 학습 삭제."""
    import json
    al = load_aliases()
    n = norm_label(label)
    if not n:
        raise ValueError("라벨이 비어 있습니다")
    if key:
        al[n] = {"key": key, "kind": kind or "", "label": label.strip()}
    else:
        al.pop(n, None)
    path = aliases_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(al, ensure_ascii=False, indent=1), "utf-8")
    if key:
        from .lessons import record
        record(case=f"불러오기 라벨 '{label.strip()}' 인식 못 함", cause="입력 패턴·학습 라벨에 없는 표기",
               rule=f"'{label.strip()}' → {key}" + (f" ({kind})" if kind else ""),
               question=f"계산서의 '{label.strip()}'는 어느 입력 키인가?", answer=key,
               category="불러오기", source="learn_alias")
    return al


def _convert(key: str, v: float, unit: str, kind: str) -> tuple[float, str]:
    """(환산값, 메모). 단위가 없으면 값 크기로 단위를 추정하고 메모를 남긴다."""
    u = unit.replace("²", "2").replace("³", "3").replace("㎡", "m2").replace("㎥", "m3").replace("㎠", "cm2")
    if kind == "m":
        if u == "mm" or (not u and v >= 30 and key != "__total_length"):
            return v / 1000, "mm → m" + ("" if u else " (단위 추정)")
        if u == "cm":
            return v / 100, "cm → m"
    elif kind == "mm":
        if u == "m" or (not u and v < 1):
            return v * 1000, "m → mm" + ("" if u else " (단위 추정)")
        if u == "cm":
            return v * 10, "cm → mm"
    elif kind == "MPa":
        if "kgf" in u or (not u and ((key == "fck" and v > 100) or (key == "fy" and v > 1000))):
            return v * 0.0980665, "kgf/cm² → MPa" + ("" if u else " (단위 추정)")
    elif kind == "kN/m3":
        if u.startswith("tf") or u.startswith("t/") or (not u and v < 3):
            return v * 9.80665, "tf/m³ → kN/m³" + ("" if u else " (단위 추정)")
    elif kind == "kPa":
        if u.startswith("tf") or u.startswith("t/"):
            return v * 9.80665, "tf/m² → kN/m²"
    return v, ""


# ---------------------------------------------------------------- 결과값 패턴
# (키, 라벨, 단위 정규식 또는 None, 이름) — 단위 정규식이 있으면 단위 뒤(없으면 앞)의 숫자를 쓴다
RESULT_PATTERNS = [
    ("fs_ot", r"전도\s*(에\s*대한\s*)?(안전\s*율|안전\s*률|안전\s*계수|S\.?\s*F|F\.?\s*S|[A-Za-z]{1,3}(?=\s*\d))", None, "전도 안전율"),
    ("fs_sl", r"활동\s*(에\s*대한\s*)?(안전\s*율|안전\s*률|안전\s*계수|S\.?\s*F|F\.?\s*S|[A-Za-z]{1,3}(?=\s*\d))", None, "활동 안전율"),
    ("qmax", r"최대\s*지반\s*반력|지반\s*반력\s*(최대|qmax)|q\s*max|최대\s*지반\s*응력", None, "최대 지반반력 (kN/m²)"),
    ("concrete", r"(?<!버림)(?<!기초)(레미콘|콘크리트\s*(타설|제작)?)", r"(?<![\w/])(m\s*3|㎥|m³|M3)(?![\w/])", "콘크리트 수량 (m³)"),
    ("rebar", r"(?:^|\|)\s*(?:\d+\s*\|\s*)?(?:이형\s*)?철근\s*(가공|조립|가공\s*조립|가공·조립|수량|중량)?",
     r"(?<![\w/])(ton|톤|kg)(?![\w/])|(?:^|\|)\s*t\s*(?=\||$)", "철근 수량 (ton)"),
    ("form", r"거푸집", r"(?<![\w/])(m\s*2|㎡|m²|M2)(?![\w/])", "거푸집 수량 (m²)"),
    ("total", r"총\s*공사비|합\s*계|총\s*계", None, "공사비 합계 (원)"),
]
_RESULT_RES = [(k, re.compile(rx, re.I), re.compile(ur, re.I) if ur else None, name)
               for k, rx, ur, name in RESULT_PATTERNS]
RESULT_RANGES = {"fs_ot": (0.3, 100), "fs_sl": (0.3, 100), "qmax": (1, 5000), "concrete": (0.01, 1e7),
                 "rebar": (0.001, 1e6), "form": (0.01, 1e7), "total": (1000, 1e13)}

# ---------------------------------------------------------------- 형식·하중 추정
KIND_KEYWORDS = {
    "platform": [r"승강장", r"저상\s*홈", r"고상\s*홈", r"저·고상"],
    "cpole": [r"전철주", r"전주\s*기초", r"전차선\s*주"],
    "walkway": [r"점검로", r"점검\s*통로", r"캔틸레버\s*브래킷"],
    "vwall": [r"직벽", r"H\s*-?\s*PILE", r"엄지\s*말뚝"],
    "pcbox": [r"박스", r"\bBOX\b", r"암거", r"라멘"],
    "uflume": [r"U\s*형", r"수로", r"측구", r"플륨", r"flume"],
    "cfwall": [r"부벽식", r"\d\s*부벽", r"시행\s*(쐐|쇄|쐬)기"],
    "lwall": [r"L\s*형", r"역\s*T\s*형", r"캔틸레버식\s*옹벽"],
}


def guess_kind(text: str) -> tuple[str, dict]:
    score = {k: sum(len(re.findall(p, text, re.I)) for p in pats) for k, pats in KIND_KEYWORDS.items()}
    best = max(score, key=score.get)
    return (best if score[best] > 0 else "lwall"), score


def guess_load_type(text: str) -> str | None:
    rail = len(re.findall(r"철도|열차|KR\s*CODE|KRL|궤도|도상|전차선", text, re.I))
    road = len(re.findall(r"도로교|도로\s*하중|DB\s*-?\s*24|KL\s*-?\s*510|차량\s*하중|하중\s*타입\s*\|?\s*도로", text, re.I))
    if rail == road == 0:
        return None
    return "rail" if rail > road else "road"


# ---------------------------------------------------------------- 파일 → 행(row) 목록
def _rows_xlsx(path: Path) -> list[str]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    rows = []
    for ws in wb.worksheets:
        rows.append(f"## 시트: {ws.title}")
        for r in ws.iter_rows(values_only=True):
            cells = [str(round(v, 6)) if isinstance(v, float) else str(v) for v in r if v not in (None, "")]
            if cells:
                rows.append(" | ".join(cells))
    return rows


def _rows_docx(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    rows = []
    for block in re.findall(r"<w:tr[ >].*?</w:tr>|<w:p[ >].*?</w:p>", xml, re.S):
        if block.startswith("<w:tr"):
            cells = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", c)) for c in re.findall(r"<w:tc[ >].*?</w:tc>", block, re.S)]
            line = " | ".join(c for c in cells if c.strip())
        else:
            line = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", block))
        if line.strip():
            rows.append(line)
    return rows


def pdf_lines(page) -> list[str]:
    """PDF 한 쪽의 글자 조각을 줄로 묶는다. 값과 라벨의 글자 높이가 조금 달라도 같은 줄로 보도록
    중심 높이 차이가 글자 높이의 45% 이내면 한 줄로 묶고, 간격이 벌어진 곳은 '|'로 칸을 나눈다."""
    words = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines: list[list] = []
    for x0, y0, x1, y1, w, *_ in words:
        yc, h = (y0 + y1) / 2, max(y1 - y0, 1.0)
        if lines and abs(yc - lines[-1][0]) <= 0.45 * h:
            ln = lines[-1]
            ln[2].append((x0, x1, w))
            ln[0] = (ln[0] * ln[1] + yc) / (ln[1] + 1)
            ln[1] += 1
        else:
            lines.append([yc, 1, [(x0, x1, w)]])
    rows = []
    for _, _, ws in lines:
        parts, last = [], None
        for x0, x1, w in sorted(ws):
            if last is not None and x0 - last > 12:
                parts.append("|")
            parts.append(w)
            last = x1
        rows.append(" ".join(parts))
    return rows


def _rows_pdf(path: Path) -> list[str]:
    import fitz

    rows = []
    with fitz.open(str(path)) as doc:
        for page in doc:
            rows += pdf_lines(page)
    return rows


def _rows_image(path: Path) -> tuple[list[str], str | None]:
    from .learn import ocr_available

    if not ocr_available():
        return [], ("이미지 글자 인식(OCR) 엔진이 없어 값을 읽지 못했습니다. 엑셀 셀을 복사해 붙여넣거나 "
                    "xlsx·PDF 파일을 올려주세요. (OCR: tesseract + 한국어 데이터 설치 후 사용 가능)")
    import pytesseract
    from PIL import Image

    text = pytesseract.image_to_string(Image.open(path).convert("L"), lang="kor+eng", config="--psm 6")
    return [l for l in text.splitlines() if l.strip()], None


def rows_from_text(text: str) -> list[str]:
    """붙여넣은 글. 엑셀 셀 복사는 탭으로 구분되어 오므로 ' | '로 바꾼다."""
    out = []
    for line in text.replace("\r", "").split("\n"):
        line = re.sub(r"\t+", " | ", line.strip())
        if line:
            out.append(line)
    return out


def rows_from_file(path: str | Path) -> tuple[list[str], str | None]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return _rows_xlsx(p), None
    if ext == ".xls":
        return [], f"{p.name}: 예전 엑셀 형식(.xls)은 읽지 못합니다. 엑셀에서 '다른 이름으로 저장 → xlsx' 후 올려주세요."
    if ext == ".docx":
        return _rows_docx(p), None
    if ext == ".pdf":
        rows = _rows_pdf(p)
        return rows, (None if rows else f"{p.name}: PDF에 글자가 없습니다(스캔본). 이미지로 저장해 OCR을 쓰거나 원본 파일을 올려주세요.")
    if ext in (".txt", ".csv"):
        raw = p.read_bytes()
        for enc in ("utf-8-sig", "cp949"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("utf-8", "ignore")
        if ext == ".csv":
            text = text.replace(",", "\t")
        return rows_from_text(text), None
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
        return _rows_image(p)
    if ext == ".hwp":
        return [], f"{p.name}: 한글(hwp) 파일은 읽지 못합니다. PDF로 저장하거나 표를 복사해 붙여넣어 주세요."
    return [], f"{p.name}: 지원하지 않는 형식({ext})입니다."


# ---------------------------------------------------------------- 인식
def _first_number_after(text: str, pos: int):
    return _NUM_RE.search(text, pos)


REBAR_AREA = {"D10": 71.33, "D13": 126.7, "D16": 198.6, "D19": 286.5, "D22": 387.1, "D25": 506.7,
              "D29": 642.4, "D32": 794.2}


def collapse_spaced(t: str) -> str:
    """'기 초 폭(B)', '단 면 가 정'처럼 글자 사이를 띄운 한글을 붙인다 (라벨 비교용)."""
    prev = None
    while prev != t:
        prev = t
        t = re.sub(r"(?<![가-힣])([가-힣]) (?=[가-힣](?![가-힣]))", r"\1", t)
        t = re.sub(r"(?<![가-힣])([가-힣]) ([가-힣]) (?=[가-힣](?![가-힣]))", r"\1\2", t)
    return t


def _value_after(text: str, pos: int, end: int):
    """pos~end 사이 첫 '값' 숫자. 목록 번호 '7)'·괄호 안 번호 '(1)'·비율 '1 :'의 1은 건너뛴다."""
    for m in _NUM_RE.finditer(text, pos, end):
        before, after = text[:m.start()].rstrip(), text[m.end():].lstrip()
        if after.startswith(")") and (before.endswith("(") or not re.search(r"\(", before[-6:])):
            if before.endswith("(") or "." not in m.group(0):
                continue
        return m
    return None


def _label_matches(row: str) -> list[tuple[int, int, tuple, str]]:
    """한 줄에서 겹치지 않는 라벨 위치들 (앞쪽 패턴 우선)."""
    hits = []
    for pi, (keys, rx, ukind) in enumerate(_INPUT_RES):
        for m in rx.finditer(row):
            if m.end() > m.start():
                hits.append((m.start(), m.end(), pi, keys, ukind))
    hits.sort(key=lambda h: (h[2], h[0]))
    chosen: list = []
    for h in hits:
        if all(h[1] <= c[0] or h[0] >= c[1] for c in chosen):
            chosen.append(h)
    chosen.sort()
    return [(st, en, keys, uk) for st, en, _, keys, uk in chosen]


def _apply_sections(kind: str, params: dict, tables: list, chains: list, defaults: dict) -> None:
    """단면 제원표·치수 체인에서 부재 두께, 피복, 앞굽·뒷굽, 참고 치수(부벽·활동방지벽)를 채운다."""
    def setp(key, v, src, note, conf="label"):
        if key not in params:
            params[key] = {"value": round(v, 6), "source": src, "confidence": conf, "note": note}

    for ctx, vals, src in tables:
        if "H" not in vals:
            continue
        t = vals["H"] / 1000
        cover = vals.get("피복")
        if "Bw" in vals or "부벽" in ctx:          # T형 단면 = 부벽
            continue
        if "활동방지" in ctx:
            setp("__key_t", t, src, "활동방지벽 단면 두께 (참고)")
        elif re.search(r"벽체|벽판|측벽|스템", ctx):
            if kind in ("lwall", "platform"):
                setp("t_top", t, src, f"단면 제원표 〔{ctx}〕 벽체 두께")
            elif kind == "uflume":
                setp("tw", t, src, f"단면 제원표 〔{ctx}〕")
            elif kind == "vwall":
                setp("tp", t, src, f"단면 제원표 〔{ctx}〕")
            if cover and "cover_exposed" in defaults:
                setp("cover_exposed", cover, src, f"단면 제원표 〔{ctx}〕 벽체 피복")
        elif re.search(r"기초|저판|뒷굽", ctx):
            for k in ("D", "tb"):
                if k in defaults:
                    setp(k, t, src, f"단면 제원표 〔{ctx}〕 기초 두께")
                    break
            if cover and "cover_soil" in defaults:
                setp("cover_soil", cover, src, f"단면 제원표 〔{ctx}〕 기초 피복")
    if kind in ("lwall", "platform") and "B" in params:
        B = params["B"]["value"]
        for nums, src in chains:
            if abs(sum(nums) - B) > 0.002 or len(nums) != 3 or nums[0] >= B / 2:
                continue
            tt = params.get("t_top", {}).get("value")
            a, b, c = nums
            if tt and abs(a - tt) < 1e-3:
                # 부벽식: 벽체 | 부벽 하단 길이 | 나머지 → 앞굽 0, 뒷굽 = B - 벽체
                setp("toe", 0.0, src, "치수 체인 첫 칸 = 벽체 두께 → 앞굽 없음")
                setp("t_bot", tt, src, "벽체 두께 일정 (단면 제원표)")
                params.setdefault("__cf_len", {"value": b, "source": src, "confidence": "label",
                                               "note": "부벽 하단 길이 (참고)"})
            elif tt and abs(b - tt) < 1e-3:
                setp("toe", a, src, "치수 체인 (앞굽 | 벽체 | 뒷굽)")
                setp("t_bot", tt, src, "벽체 두께 일정 (단면 제원표)")
            else:
                setp("toe", a, src, "치수 체인 (앞굽 | 벽체 구간 | 뒷굽)")
                setp("t_bot", b, src, "치수 체인 벽체 구간 — 헌치 포함일 수 있음, 확인", "check")
            break


def _is_unit(t: str) -> bool:
    m = _UNIT_RE.match(t)
    return bool(m) and not t[m.end():].strip()


def _label_key(cell: str, allowed: set, aliases: dict, kind: str):
    """표 머리글 칸 하나 → 입력 키 (학습 라벨 → 입력 패턴 순)."""
    par = re.findall(r"[\(\[]\s*([^\)\]]*)[\)\]]", cell)
    if any(p.strip() and not _is_unit(p) for p in par):
        return None, None                     # 'D(고정하중)'처럼 괄호가 단위가 아니면 치수 머리글이 아님
    cell = re.sub(r"[\(\[].*?[\)\]]", "", cell).strip()
    if not cell or len(cell) > 30:
        return None, None
    al = aliases.get(norm_label(cell))
    if al and al["key"] in allowed and al.get("kind") in ("", kind):
        return al["key"], "m" if al["key"] in RANGES and RANGES[al["key"]][1] <= 40 else ""
    for keys, rx, ukind in _INPUT_RES:
        if rx.search(cell) or rx.search(cell + " ="):
            key = next((k for k in keys if k in allowed), None)
            return (key, ukind) if key else (None, None)
    return None, None


def _header_unit(cell: str) -> str:
    m = re.search(r"[\(\[]\s*([^\)\]]+)[\)\]]", cell)
    return _unit_after(m.group(1), 0) if m else ""


def extract(rows: list[str], kind: str | None = None, fallback: str = "lwall") -> dict:
    """행 목록에서 형식·하중·입력값·결과값을 찾는다. kind=None 또는 'auto'면 형식을 추정하고,
    형식 단서가 없으면 fallback(지금 화면의 형식)을 쓴다.
    인식 순서: 입력 시트 키 → 철근 표기(D19@200) → 표 머리글+값 줄 → 학습한 라벨 → 라벨 패턴 → 결과값."""
    text = "\n".join(rows)
    guessed, score = guess_kind(text)
    if not any(score.values()):
        guessed = fallback if fallback in CALCULATORS else "lwall"
    kind = guessed if kind in (None, "", "auto") else kind
    if kind not in CALCULATORS:
        raise ValueError(f"알 수 없는 구조물 형식: {kind}")
    real_kind = kind
    if kind == "cfwall":     # 부벽식 옹벽 계산서는 L형과 같은 양식(벽체·저판)으로 읽고 끝에 부벽식 입력으로 바꾼다
        kind = "lwall"
    Inp, _ = CALCULATORS[kind]
    from dataclasses import asdict
    defaults = asdict(Inp())
    allowed = set(defaults) | {"__total_length"} | DERIVE_KEYS.get(kind, set())
    key_defaults = dict(defaults)            # 입력 시트 '키 | 값' 행에 쓰는 키
    if real_kind != kind:
        key_defaults |= asdict(CALCULATORS[real_kind][0]())
        allowed |= set(key_defaults)
    aliases = load_aliases()

    params: dict[str, dict] = {}
    results: dict[str, dict] = {}
    unmatched: list[dict] = []
    ng_rows: list[str] = []
    skip: set[int] = set()

    def put(store, key, rec):
        if key in store:
            if rec["value"] != store[key]["value"]:
                store[key].setdefault("others", []).append(rec["value"])
            return
        store[key] = rec

    def put_value(key, v, unit, ukind, raw, src, how="label"):
        v2, note = _convert(key, v, unit, ukind)
        lo, hi = RANGES.get(key, (-1e18, 1e18))
        conf = how if lo <= v2 <= hi and "추정" not in note else "check"
        if not lo <= v2 <= hi:
            note = (note + "; " if note else "") + f"상식 범위({lo}~{hi}) 밖"
        put(params, key, {"value": round(v2, 6), "raw": raw + (unit and " " + unit),
                          "source": src, "confidence": conf, "note": note})

    def put_bar(g, bar, sp, raw, src, note):
        """같은 부위 철근이 여러 번 나오면 철근량(As/간격)이 큰 쪽(지배 단면)을 쓴다."""
        kb, ks = f"{g}_bar", f"{g}_spacing"
        rec = lambda v: {"value": v, "raw": raw, "source": src, "confidence": "label", "note": note}
        if kb in params and params[kb]["confidence"] == "label":
            old = REBAR_AREA.get(params[kb]["value"], 0) / max(params[ks]["value"], 1)
            if REBAR_AREA.get(bar, 0) / sp <= old + 1e-9:
                if (params[kb]["value"], params[ks]["value"]) != (bar, sp):
                    params[kb].setdefault("others", []).append(f"{bar}@{sp:.0f}")
                return
            prev = f"{params[kb]['value']}@{params[ks]['value']:.0f}"
            params[kb], params[ks] = rec(bar), rec(sp)
            params[kb]["others"] = [prev]
            return
        if kb not in params:
            params[kb], params[ks] = rec(bar), rec(sp)

    groups = BAR_GROUP_WORDS.get(kind, [])
    heading = sub = item = ""
    sect_tables: list[tuple[str, dict, str]] = []
    chains: list[tuple[list[float], str]] = []
    for i, row0 in enumerate(rows):
        if row0.startswith("## 시트:") or i in skip:
            continue
        row = collapse_spaced(row0)
        if re.search(r"(?<![A-Za-z])N\.\s*G(?![A-Za-z])|(?<![A-Za-z])NG(?![A-Za-z])", row) and len(ng_rows) < 40:
            ng_rows.append(row0)
        cells = [c.strip() for c in row.split("|")]
        # 단원 제목(5.1 벽체 / 5.6 배력철근)과 소제목(ⅰ.벽체) — 철근·단면표의 부위를 정하는 데 쓴다
        mh = re.match(r"^\s*\d\.\d{1,2}\s*\|?\s*([가-힣][가-힣\s]*)", row)
        if mh and not re.match(r"^\s*\d\.\d{1,2}\.\d", row):
            heading, sub = mh.group(1).strip(), ""
        ms = re.match(r"^\s*[ⅰⅱⅲⅳⅴ]\s*\.\s*([가-힣]+)", row)
        if ms:
            sub = ms.group(1)
        ctx_sec = f"{heading} {sub}".strip()
        mi = re.match(r"^\s*\d\)\s*([가-힣]{2,4})\s*$", row)
        if mi:
            item = mi.group(1)
        # 안정검토 소제목(1) 활동 / 2) 전도) 아래 '안전율 (F.S) = … = 1.388 < 1.5'
        if item in ("활동", "전도") and re.search(r"안전\s*율|S\.\s*F|F\.\s*S", row):
            mf = re.search(r"=\s*\|?\s*(\d+\.\d+)\s*\|?\s*[<>≥≤]", row)
            if mf:
                key = "fs_sl" if item == "활동" else "fs_ot"
                put(results, key, {"name": "활동 안전율" if key == "fs_sl" else "전도 안전율",
                                   "value": float(mf.group(1)), "source": row0})
                continue
        # 1) 이 프로그램 계산서의 '입력' 시트처럼 키가 그대로 적힌 행 (가장 확실) — '키 | 값' 두 칸
        if len(cells) == 2 and cells[0] in key_defaults and cells[0] not in ("project", "confirmed"):
            key, raw = cells[0], cells[1]
            d = key_defaults[key]
            try:
                val = (raw.lower() == "true") if isinstance(d, bool) else float(raw) if isinstance(d, (int, float)) else raw
            except ValueError:
                val = None
            if val is not None:
                params[key] = {"value": val, "source": row0, "confidence": "key", "note": "입력 시트 키"}
                continue
        if len(cells) >= 2 and cells[0] == "load_type" and cells[1] in ("road", "rail"):
            params["load_type"] = {"value": cells[1], "source": row0, "confidence": "key", "note": ""}
            continue

        # 2) 철근 표기 — 표기 앞쪽 글자, 없으면 단원 제목으로 부위(벽체·기초·배력 …)를 정한다
        flat = row.replace("|", " ")
        bars = list(BAR_RE.finditer(flat))
        if bars and groups:
            prev = 0
            for m in bars:
                ctx = flat[prev:m.start()]
                prev = m.end()
                g = next((g for g, rx in groups if re.search(rx, ctx)), None)
                if g is None and len(bars) == 1:
                    g = next((g for g, rx in groups if re.search(rx, flat)), None)
                if g is None and ctx_sec:
                    g = next((g for g, rx in groups if re.search(rx, ctx_sec)), None)
                if g is None or f"{g}_bar" not in defaults:
                    continue
                bar, sp = "D" + m.group(2), float(m.group(3))
                put_bar(g, bar, sp, m.group(0), row0 + (f"  〔{ctx_sec}〕" if ctx_sec else ""),
                        "철근 표기" + (" (H→D 규격)" if m.group(1) == "H" else ""))
            continue

        # 3-a) 단면 제원표 (B(mm) | H(mm) | d(mm) | 피복(mm) …) — 단원 제목으로 부재 두께·피복을 읽는다
        if i + 1 < len(rows) and re.search(r"(^|\|)\s*d\s*\(mm\)", row) and re.search(r"(^|\|)\s*H\s*\(mm\)", row):
            nxt = [c.strip() for c in rows[i + 1].split("|")]
            heads = [re.sub(r"\(.*?\)", "", c).strip() for c in cells]
            vals = {h: _num(v) for h, v in zip(heads, nxt) if _NUM_RE.fullmatch(v.replace(" ", ""))}
            sect_tables.append((ctx_sec, vals, row0 + " ⏎ " + rows[i + 1]))
            skip.add(i + 1)
            continue

        # 3-c) PC·현타 구간 길이 (참고): '0.850 (PC 구간) | 1.550 | (현타 구간)'
        mpc = re.search(r"(\d+\.\d+)\s*\(\s*PC\s*구간\s*\)", row)
        if mpc:
            params.setdefault("__pc_len", {"value": float(mpc.group(1)), "source": row0, "confidence": "label",
                                           "note": "PC 구간 길이 (참고)"})
            mcs = re.search(r"(\d+\.\d+)\s*\|?\s*\(\s*현타\s*구간\s*\)", row)
            if mcs:
                params.setdefault("__cip_len", {"value": float(mcs.group(1)), "source": row0, "confidence": "label",
                                                "note": "현타 구간 길이 (참고)"})
            continue

        # 3-b) 치수 체인 (숫자만 3개 이상인 줄, 합이 기초 폭이면 앞굽 | 벽체 구간 | 뒷굽)
        if len(cells) >= 3 and all(re.fullmatch(r"\d+\.\d+", c) for c in cells):
            chains.append(([float(c) for c in cells], row0))
            continue

        # 3) 표 머리글 + 다음 줄 값 (예: H(mm) | B(mm) | t1 | t2 / 3000 | 2200 | 250 | 350)
        if len(cells) >= 2 and i + 1 < len(rows):
            heads = [(_label_key(c, allowed, aliases, kind), c) for c in cells]
            mapped = [(j, k, uk, c) for j, ((k, uk), c) in enumerate(heads) if k]
            nxt = [c.strip() for c in rows[i + 1].split("|")]
            row_lab_ok = bool(nxt) and (_NUM_RE.fullmatch(nxt[0].replace(" ", "")) is not None
                                        or re.search(r"치수|제원|규격|값|크기|형상", nxt[0]) is not None)
            if len(mapped) >= 2 and row_lab_ok and not any(_NUM_RE.fullmatch(c.replace(" ", "")) for c in cells):
                vals = [(j, k, uk, c, nxt[j]) for j, k, uk, c in mapped
                        if j < len(nxt) and _NUM_RE.fullmatch(nxt[j].replace(" ", ""))]
                if len(vals) >= 2:
                    for j, k, uk, c, raw in vals:
                        put_value(k, _num(raw), _header_unit(c), uk, raw, row0 + " ⏎ " + rows[i + 1], "table")
                    skip.add(i + 1)
                    continue

        # 4) 학습한 라벨 (사용자가 지정한 라벨 → 키)
        n0 = _value_after(row, 0, len(row))
        if n0 and aliases:
            lab = norm_label(row[:n0.start()])
            al = aliases.get(lab)
            if al and al["key"] in allowed and al.get("kind") in ("", kind):
                key = al["key"]
                ukind = next((uk for keys, _, uk in INPUT_PATTERNS if key in keys), "")
                put_value(key, _num(n0.group(0)), _unit_after(row, n0.end()), ukind, n0.group(0), row0, "learned")
                params[key]["note"] = ("학습한 라벨; " + params[key]["note"]).rstrip("; ")
                continue

        # 5) 입력값 라벨 — 한 줄에 라벨이 여러 개면(옹벽높이(H)= 3.0 m, 기초폭(B)= 2.4 m …) 각각 읽는다
        found = _label_matches(row)
        if found:
            for idx, (st, en, keys, ukind) in enumerate(found):
                key = next((k for k in keys if k in allowed), None)
                if key is None or row[:st].rstrip().endswith("("):   # '( 앞굽 )' 같은 설명 괄호는 라벨 아님
                    continue
                stop = found[idx + 1][0] if idx + 1 < len(found) else len(row)
                src, row_for_unit = row0, row
                if key == "beta":
                    mr = re.match(r"[^\d]{0,12}?1\s*:\s*\|?\s*(\d+(?:\.\d+)?)", row[en:stop])
                    if mr:
                        deg = math.degrees(math.atan(1 / float(mr.group(1))))
                        put(params, "beta", {"value": round(deg, 3), "raw": f"1:{mr.group(1)}", "source": src,
                                             "confidence": "label", "note": f"경사 1:{mr.group(1)} → {deg:.2f}°"})
                        continue
                n = _value_after(row, en, stop)
                if n is None and len(found) == 1 and not _NUM_RE.search(row):   # 값이 다음 줄에 있는 표
                    for j in range(i + 1, min(i + 3, len(rows))):
                        n2 = _value_after(rows[j], 0, len(rows[j]))
                        if n2:
                            src, n, row_for_unit = row0 + " ⏎ " + rows[j], n2, rows[j]
                            break
                if n is None:
                    continue
                if row_for_unit is row:
                    # "B 6 = 3.2"처럼 기호를 숫자로 잘못 읽은 경우(OCR) — 등호 뒤 값을 쓴다
                    eq = re.match(r"\s*[=:]\s*(" + _NUM + ")", row[n.end():stop])
                    if eq:
                        n = _NUM_RE.search(row, n.end() + eq.start(1))
                put_value(key, _num(n.group(0)), _unit_after(row_for_unit, n.end()), ukind, n.group(0), src)
        # 6) 결과값 (입력 라벨이 있던 줄도 검사: 'qmax = 299.6 ≤ qa = 600')
        hit = bool(found)
        for key, rx, urx, name in _RESULT_RES:
            m = rx.search(row)
            if not m:
                continue
            hit = True
            rest = row[m.end():]
            if found:
                rest = rest[:max(found[0][0] - m.end(), 0)] if found[0][0] > m.end() else rest
            if urx:
                um = urx.search(rest)
                if not um:
                    continue
                n = _NUM_RE.search(rest, um.end()) or None
                if n is None:
                    before = list(_NUM_RE.finditer(rest[:um.start()]))
                    n = before[-1] if before else None
                if n is None:
                    continue
                v = _num(n.group(0))
                if key == "rebar" and "kg" in um.group(0).lower():
                    v /= 1000
            else:
                n = _NUM_RE.search(rest)
                if n is None:
                    continue
                v = _num(n.group(0))
            lo, hi = RESULT_RANGES[key]
            if key == "total" and v < 100000 and not re.search(r"원|금액|공사비", row):
                break                      # 계산서의 '합계'(중량·체적)는 공사비가 아님
            if lo <= v <= hi:
                put(results, key, {"name": name, "value": v, "source": row0})
            break
        # 7) 인식 못 한 '라벨 + 숫자' 줄 (학습 후보)
        if not hit and n0 and len(unmatched) < 80:
            lab = row[:n0.start()].strip(" |:=\t")
            if re.search(r"[가-힣A-Za-z]{2,}", lab) and len(lab) <= 40:
                unmatched.append({"label": lab, "value": _num(n0.group(0)),
                                  "unit": _unit_after(row, n0.end()), "source": row0})

    _apply_sections(kind, params, sect_tables, chains, defaults)
    if real_kind == "cfwall":
        params = to_cfwall(params)
        cfwall_form_dims(rows, params)
        kind, defaults = real_kind, asdict(CALCULATORS[real_kind][0]())
    load = params.pop("load_type", {}).get("value") or guess_load_type(text)
    total_len = params.pop("__total_length", None)
    dims = check_dimensions(kind, params, defaults)
    for k in list(params):
        if k.startswith("__"):
            params.pop(k)
    return {"kind": kind, "kind_guess": guessed, "kind_score": score, "load_type": load,
            "params": params, "total_length": total_len, "results": results, "dims": dims,
            "unmatched": unmatched, "ng_rows": ng_rows,
            "n_rows": len(rows), "preview": rows[:400]}


# ---------------------------------------------------------------- 부벽식 옹벽 키 변환
CFWALL_MAP = {"stem_bar": "wall_bar", "stem_spacing": "wall_spacing", "heel_bar": "base_bar",
              "heel_spacing": "base_spacing", "__cf_t": "cf_t", "__cf_s": "cf_s", "__cf_len": "cf_len",
              "__key_t": "key_t", "__key_h": "key_h", "__pc_len": "pc_len"}


def to_cfwall(params: dict) -> dict:
    """L형 양식으로 읽은 값을 2부벽식 옹벽 입력 키로 바꾼다 (벽체 두께, 부벽 치수, 배면 경사 1:n 등)."""
    from dataclasses import asdict
    keys = set(asdict(CALCULATORS["cfwall"][0]()))
    out: dict = {}
    for k, v in params.items():
        k2 = CFWALL_MAP.get(k, k)
        if k2 in keys or k2.startswith("__") or k2 == "load_type":
            out.setdefault(k2, v)
    tw = params.get("t_bot") or params.get("t_top")
    if tw and "t_wall" not in out:
        out["t_wall"] = dict(tw, note=(tw.get("note") or "벽체 두께"))
    b = params.get("beta", {}).get("value")
    if b and "slope_n" not in out:
        out["slope_n"] = {"value": round(1 / math.tan(math.radians(b)), 3), "source": params["beta"]["source"],
                          "confidence": params["beta"].get("confidence", "label"), "note": f"배면 경사 β={b:g}° → 1:n"}
    return out


_N = r"(\d+\.\d+)"
CFWALL_FORM = [   # 자중 표 행: (정규식, [(그룹, 키, 설명)])
    (rf"^②\s*{_N}\s*\|\s*×\s*{_N}\s*\|\s*×\s*1/2", [(1, "cf_h", "부벽 높이"), (2, "cf_len", "부벽 하단 길이")]),
    (rf"^④\s*{_N}\s*\|\s*×\s*{_N}\s*\|\s*×\s*1/2", [(1, "haunch", "헌치")]),
    (rf"^⑤\s*\(\s*{_N}\s*\|\s*\+\s*\|\s*{_N}\s*\)\s*×\s*1/2\s*[x×]?\s*\|\s*{_N}",
     [(1, "cap_h2", "상단보 높이(배면 쪽)"), (2, "cap_h1", "상단보 높이(벽체 쪽)"), (3, "cap_w", "상단보 폭")]),
    (rf"^⑥\s*{_N}\s*\|\s*×\s*{_N}\s*\|\s*=", [(1, "key_t", "활동방지벽 두께"), (2, "key_h", "활동방지벽 높이")]),
]


def cfwall_form_dims(rows: list[str], params: dict) -> None:
    """2부벽식 옹벽 계산서 자중 표(② 부벽, ④ 헌치, ⑤ 상단보, ⑥ 활동방지벽)와 단면가정 치수 체인에서 치수를 찾는다."""
    for row in rows:
        r0 = row.strip()
        for rx, keys in CFWALL_FORM:
            m = re.search(rx, r0)
            if m:
                for g, k, name in keys:
                    params.setdefault(k, {"value": float(m.group(g)), "source": r0, "confidence": "label",
                                          "note": f"자중 표 — {name}"})
    best = None                                  # 부벽 주철근 '1 단 : H 25 - 3 EA' (개수 표기는 부벽뿐) — 철근량 큰 것
    for row in rows:
        m = re.search(r"1\s*단\s*\|?\s*:\s*\|?\s*[HD]\s*\|?\s*(10|13|16|19|22|25|29|32)\s*\|?\s*-\s*\|?\s*(\d+)\s*EA", row)
        if m:
            bar, n = f"D{m.group(1)}", int(m.group(2))
            if best is None or REBAR_AREA[bar] * n > REBAR_AREA[best[0]] * best[1]:
                best = (bar, n, row.strip())
    if best and "cf_bar" not in params:
        params["cf_bar"] = {"value": best[0], "source": best[2], "confidence": "label", "note": "부벽 주철근"}
        params["cf_n"] = {"value": best[1], "source": best[2], "confidence": "label", "note": "부벽 주철근 개수"}
    B = params.get("B", {}).get("value")
    kt = params.get("key_t", {}).get("value")
    if B and kt and "key_x" not in params:      # 활동방지벽 위치: '앞 | 두께 | 뒤' 합 = B 인 체인
        for row in rows:
            nums = [float(x) for x in re.findall(r"\d+\.\d+", row)]
            if len(nums) == 3 and abs(sum(nums) - B) < 0.005 and abs(nums[1] - kt) < 1e-6 \
                    and re.fullmatch(r"[\d.\s|]+", row.strip()):
                params["key_x"] = {"value": nums[0], "source": row.strip(), "confidence": "label",
                                   "note": "치수 체인 — 활동방지벽 앞 길이"}
                break


# ---------------------------------------------------------------- 전체 치수 확인
def check_dimensions(kind: str, params: dict, defaults: dict) -> dict:
    """찾은 치수로 빠진 치수를 유도하고(뒷굽→저판 폭, 외폭→내폭 …) 서로 맞는지 확인한다.
    반환: rows(형상·철근 항목별 찾음/유도/못 찾음), checks(정합성), derived(유도한 키)."""
    from .calc.calc_meta import field_meta
    FIELD_META = field_meta(kind)
    val = lambda k: params[k]["value"] if k in params else defaults.get(k)
    found = lambda k: k in params
    checks, derived = [], []

    def derive(key, v, how, used):
        dflt = [u for u in used if not found(u)]
        note = how + (f" (기본값 {', '.join(dflt)} 사용 — 확인)" if dflt else "")
        params[key] = {"value": round(v, 6), "source": how, "confidence": "check" if dflt else "derived",
                       "note": note}
        derived.append(key)

    def same(name, a, b, tol=0.005):
        ok = abs(a - b) <= tol
        checks.append({"name": name, "ok": ok, "detail": f"{a:g} {'=' if ok else '≠'} {b:g}"})

    def cond(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    if ("__qd" in params or "__ql" in params) and not found("q") and "q" in defaults:
        qd = params.get("__qd", {}).get("value", 0.0)
        ql = params.get("__ql", {}).get("value", 0.0)
        params["q"] = {"value": round(qd + ql, 6), "source": "과재 사하중 + 활하중", "confidence": "derived",
                       "note": f"사하중 {qd:g} + 활하중 {ql:g}"}
        derived.append("q")
    if kind in ("lwall", "platform"):
        if found("__heel"):
            hb = val("toe") + val("t_bot") + params["__heel"]["value"]
            if not found("B"):
                derive("B", hb, "저판 폭 B = 앞굽 + 벽체 하단 두께 + 뒷굽", ["toe", "t_bot"])
            else:
                same("저판 폭 B = 앞굽 + 벽체 하단 + 뒷굽", val("B"), hb)
        heel = val("B") - val("toe") - val("t_bot")
        cond("뒷굽 길이 > 0 (B - 앞굽 - 벽체 하단)", heel > 0, f"뒷굽 = {heel:g} m")
        cond("벽체 상단 두께 ≤ 하단 두께", val("t_top") <= val("t_bot"), f"{val('t_top'):g} ≤ {val('t_bot'):g}")
        cond("저판 두께 D < 전체 높이 H", val("D") < val("H"), f"{val('D'):g} < {val('H'):g}")
    elif kind == "cfwall":
        if found("__heel"):
            hb = val("t_wall") + params["__heel"]["value"]
            if not found("B"):
                derive("B", hb, "저판 폭 B = 벽체 두께 + 뒷굽", ["t_wall"])
            else:
                same("저판 폭 B = 벽체 두께 + 뒷굽", val("B"), hb)
        cond("벽체 두께 + 부벽 하단 길이 ≤ 저판 폭 B", val("t_wall") + val("cf_len") <= val("B") + 1e-9,
             f"{val('t_wall'):g} + {val('cf_len'):g} ≤ {val('B'):g}")
        cond("부벽 높이 ≤ 벽체 높이 (H-D)", val("cf_h") <= val("H") - val("D") + 1e-9,
             f"{val('cf_h'):g} ≤ {val('H') - val('D'):g}")
        cond("활동방지벽이 저판 안", val("key_h") <= 0 or val("key_x") + val("key_t") <= val("B") + 1e-9,
             f"{val('key_x'):g} + {val('key_t'):g} ≤ {val('B'):g}")
        cond("저판 두께 D < 전체 높이 H", val("D") < val("H"), f"{val('D'):g} < {val('H'):g}")
    elif kind == "uflume":
        if found("__B_out"):
            w = params["__B_out"]["value"] - 2 * val("tw")
            if not found("W_in"):
                derive("W_in", w, "내폭 = 외폭 - 2×측벽 두께", ["tw"])
            else:
                same("외폭 = 내폭 + 2×측벽 두께", params["__B_out"]["value"], val("W_in") + 2 * val("tw"))
        if found("__H_out"):
            h = params["__H_out"]["value"] - val("tb")
            if not found("Hw"):
                derive("Hw", h, "내측 높이 = 전체 높이 - 저판 두께", ["tb"])
            else:
                same("전체 높이 = 내측 높이 + 저판 두께", params["__H_out"]["value"], val("Hw") + val("tb"))
    elif kind == "pcbox":
        if found("__B_out"):
            w = params["__B_out"]["value"] - 2 * val("tw")
            if not found("Wi"):
                derive("Wi", w, "내폭 = 외폭 - 2×측벽 두께", ["tw"])
            else:
                same("외폭 = 내폭 + 2×측벽 두께", params["__B_out"]["value"], val("Wi") + 2 * val("tw"))
        if found("__H_out"):
            h = params["__H_out"]["value"] - val("tt") - val("tb")
            if not found("Hi"):
                derive("Hi", h, "내공 높이 = 외고 - 상·하부 슬래브 두께", ["tt", "tb"])
            else:
                same("외고 = 내공 높이 + 상·하부 슬래브", params["__H_out"]["value"], val("Hi") + val("tt") + val("tb"))
        cond("헌치 < 내폭/2", val("haunch") < val("Wi") / 2, f"{val('haunch'):g} < {val('Wi') / 2:g}")
    elif kind == "walkway":
        cond("끝단 두께 ≤ 고정단 두께", val("t_tip") <= val("t_root"), f"{val('t_tip'):g} ≤ {val('t_root'):g}")

    rows = []
    for k in defaults:
        meta = FIELD_META.get(k)
        if not meta or meta[2] not in ("형상", "철근"):
            continue
        st = "유도" if k in derived else "찾음" if found(k) else "못 찾음"
        rows.append({"key": k, "label": meta[0], "unit": meta[1], "group": meta[2], "status": st,
                     "value": val(k), "source": params[k]["source"] if found(k) else "기본값 유지"})
    refs = [{"key": k, "label": REF_LABELS[k][0], "unit": REF_LABELS[k][1], "value": params[k]["value"],
             "source": params[k]["source"]} for k in REF_LABELS if k in params]
    n_geo = [r for r in rows if r["group"] == "형상"]
    return {"rows": rows, "checks": checks, "derived": derived, "reference": refs,
            "found": sum(r["status"] != "못 찾음" for r in n_geo), "total": len(n_geo),
            "ok": all(c["ok"] for c in checks)}


def import_sources(paths: list[str | Path] = (), text: str = "", kind: str | None = None,
                   fallback: str = "lwall") -> dict:
    rows, warnings, sources = [], [], []
    for p in paths:
        r, w = rows_from_file(p)
        if w:
            warnings.append(w)
        if r:
            rows += r
            sources.append(Path(p).name)
    if text.strip():
        rows += rows_from_text(text)
        sources.append("붙여넣기")
    out = extract(rows, kind, fallback)
    out["warnings"] = warnings
    out["sources"] = sources
    if not out["params"] and not out["results"] and not warnings:
        out["warnings"].append("알아볼 수 있는 입력값·결과값을 찾지 못했습니다. 항목 이름과 값이 같은 줄에 있는지 확인하세요.")
    return out


# ---------------------------------------------------------------- 기존 결과와 비교
def _our_results(summary: dict) -> dict:
    """프로그램 결과에서 비교 항목을 뽑는다 (검토 항목 먼저, 없으면 참고 항목)."""
    out = {}

    def take(name, value):
        if "지진" in name:
            return
        if isinstance(value, str):
            m = _NUM_RE.search(value)
            if not m:
                return
            value = _num(m.group(0))
        if not isinstance(value, (int, float)) or value >= 99999:
            return
        if "전도 안전율" in name:
            out.setdefault("fs_ot", value)
        elif "활동 안전율" in name:
            out.setdefault("fs_sl", value)
        elif "qmax" in name or name.startswith("지반반력"):
            out.setdefault("qmax", value)

    secs = summary["calc"]["sections"]
    for sec in secs:
        for c in sec["checks"]:
            take(c["name"], c["value"])
    for sec in secs:
        for it in sec["items"]:
            take(it["name"], it["value"])
    for it in summary["quantities"]["items"]:
        if it["key"] in ("concrete", "rebar", "form"):
            out[it["key"]] = it["qty"]
    out["total"] = summary["quantities"]["total"]
    return out


def compare_reference(summary: dict, reference: dict, tol_pct: float = 5.0) -> dict:
    """기존 계산서·내역서 결과(reference: import 결과의 results)와 프로그램 결과 비교."""
    ours = _our_results(summary)
    rows = []
    for key, ref in reference.items():
        rv = ref["value"] if isinstance(ref, dict) else ref
        name = ref.get("name", key) if isinstance(ref, dict) else key
        ov = ours.get(key)
        if ov is None or rv in (None, 0):
            rows.append({"key": key, "name": name, "reference": rv, "ours": ov, "diff_pct": None, "ok": None})
            continue
        d = (ov - rv) / abs(rv) * 100
        rows.append({"key": key, "name": name, "reference": rv, "ours": round(ov, 4), "diff_pct": round(d, 2),
                     "ok": abs(d) <= tol_pct})
    done = [r for r in rows if r["ok"] is not None]
    return {"rows": rows, "tol_pct": tol_pct, "n": len(done), "n_ok": sum(r["ok"] for r in done),
            "note": "차이는 기준·가정(하중조합, 토압 이론, 수량 산출 범위) 차이일 수 있습니다. 판정은 설계자가 확인하세요."}
