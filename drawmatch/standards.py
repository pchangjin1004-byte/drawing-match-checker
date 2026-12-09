"""도면 표준(작도 규칙)과 프로파일 병합.

우선순위: 프로젝트 지시사항 > 학습된 도면 규칙 > 기본 표준.
모든 치수 관련 값은 '출력(종이) 기준 mm' 이며, 모형공간 값은 축척(DIMSCALE)을 곱해 쓴다.
"""
from __future__ import annotations

import copy
import re
import json
from pathlib import Path
from typing import Any

# 기본 표준 — 사내 공통 치수 규칙
DEFAULT_STANDARD: dict[str, Any] = {
    "scale": 40,                 # 1:40 -> DIMSCALE 40
    "dim": {
        "style_name": "DM-STD",
        "arrow": "DOT",          # 치수선 끝 표시: 점
        "arrow_size": 1.0,       # mm
        # 아래 값은 사내 도면(직벽식 옹벽 REV5, 2부벽식 PC 옹벽 REV4 — 일반도면_0030/0040 스타일)에서 학습한 출력 mm
        "text_height": 3.0,      # 치수 문자 높이 mm
        "ext_offset": 10.0,      # 치수보조선 띄움 (외형선에서) mm — 첫 치수선 20mm 중 앞 10mm는 비움
        "ext_extend": 1.0,       # 치수보조선 연장 (치수선 밖) mm
        "row_spacing": 10.0,     # 치수선 여러 줄 간격 mm
        "first_offset": 20.0,    # 외형선(구조물) ~ 첫 치수선 거리 mm
        "label_zone": 16.0,      # 좌·우 치수는 철근 라벨 자리만큼 더 띄움 mm (사내 도면 REV4·REV5 중앙값)
        "text_gap": 1.25,        # 치수선~문자 간격 mm
        "decimals": 0,
        "thousands_sep": ".",    # 1,000 이상 치수 문자 천단위 구분 ("." → 2.000, "," → 2,000, "" → 2000)
    },
    "text": {
        "font": "NanumGothic.ttf",
        "style_name": "DM-TEXT",
        "title_height": 7.0,
        "note_height": 3.0,
        "label_height": 3.0,
        "width_factor": 0.9,
    },
    "layers": {
        "OUTLINE": {"color": 7, "lineweight": 50},
        "REBAR": {"color": 6, "lineweight": 35},
        "DIM": {"color": 3, "lineweight": 18},
        "TEXT": {"color": 2, "lineweight": 18},
        "CENTER": {"color": 3, "lineweight": 13, "linetype": "CENTER"},
        "HATCH": {"color": 8, "lineweight": 13},
        "TABLE": {"color": 7, "lineweight": 18},
        "BORDER": {"color": 7, "lineweight": 50},
        "LEADER": {"color": 1, "lineweight": 18},
    },
    "rebar": {
        "cover_soil": 80.0,      # 흙에 접하는 면 피복 mm
        "cover_exposed": 50.0,   # 노출면 피복 mm
        "dot_radius": 0.6,       # 배력철근 점 반지름 (출력 mm)
        "bar_prefix": "auto",    # 규격 표기 머리글자: auto(fy≥400 → H, 그 외 D) / H / D
        "label_style": "bubble", # bubble: 원 안 기호 + 규격(H13) / leader: '기호 규격@간격' 한 줄
        "leader_avoid": True,    # 지시선이 치수선·치수 문자와 겹치지 않게 라벨 위치 자동 선택
        "length_dims": True,     # 단면 아래 길이방향 주철근 간격 치수 줄 (60|190|10@150=1.500|...)
        "bubble_radius": 4.0,    # 기호 원 반지름 (출력 mm)
        "bubble_shelf": "under", # under: 원이 선반 위에 얹힘(선반=원 아래 접선) / center: 선반이 원 중심을 지남
        "shelf_length": 18.8,    # 선반 길이 (원 포함, 출력 mm) — 규격 문자가 길면 늘어남
        "leader_horizontal": True,  # 지시선은 수평(선반 연장)을 우선
        "leader_end": "tick",    # 지시선 끝 표시: tick(45° 사선) / none
        "tick_size": 2.6,        # 사선 틱 길이 (출력 mm)
    },
    "sheet": {"size": "A3", "width": 420.0, "height": 297.0, "margin": 10.0},
    # 색 (ACI 번호: 1 빨강, 2 노랑, 3 초록, 4 하늘, 5 파랑, 6 자홍, 7 흰/검정, 8 회색)
    "color": {
        "outline": 4,            # 구조물(외형선) 하늘색
        "dim_line": 1,           # 치수선 빨강
        "dim_ext": 1,            # 치수보조선 빨강
        "dim_text": 7,           # 치수 문자
        "leader": 1,             # 철근 지시선·원 빨강
        "bar_text": 2,           # 철근 규격 문자(H13) 노랑
        "bubble": 1,             # 기호 원·선반 빨강
        "mark_text": 2,          # 원 안 기호 문자 노랑
        "rebar": 6,              # 철근 자홍
    },
    # 철근 간격 치수 — 배력철근 줄을 치수선으로 표기 ({bar} 규격, {s} 간격, {n} 간격 수, {L} 길이, {mark} 기호)
    "rebar_dim": {"enabled": True, "format": "{n}@{s}={L}"},
    "scale_mode": "auto",        # auto: 단면 크기에 맞춰 축척 자동 / fixed: 지시사항 축척 고정
    "scale_free": True,          # 단면이 작으면 표준 축척(1:20·1:25·1:30…) 대신 임의 축척(1:17, 1:22)으로 확대
    "scale_step": 1,             # 임의 축척 단위 (1 → 1:22, 5 → 1:25·1:35)
}

# 각 키의 의미(대시보드/적용률 리포트 표시용)
RULE_LABELS = {
    "scale": "도면 축척",
    "dim.arrow": "치수선 끝 표시",
    "dim.arrow_size": "끝 표시 크기",
    "dim.text_height": "치수 문자 높이",
    "dim.ext_offset": "치수보조선 띄움",
    "dim.ext_extend": "치수보조선 연장",
    "dim.row_spacing": "치수선 줄 간격",
    "dim.first_offset": "첫 치수선 거리",
    "dim.decimals": "치수 소수자리",
    "dim.text_gap": "치수선-문자 간격",
    "dim.style_name": "치수 스타일 이름",
    "text.font": "글꼴",
    "text.label_height": "라벨 문자 높이",
    "text.width_factor": "문자 폭 비율",
    "rebar.dot_radius": "배력철근 점 반지름",
    "text.note_height": "주기 문자 높이",
    "text.title_height": "제목 문자 높이",
    "rebar.cover_soil": "피복(흙 접함)",
    "rebar.cover_exposed": "피복(노출)",
    "color.outline": "구조물(외형선) 색",
    "color.dim_line": "치수선 색",
    "color.dim_ext": "치수보조선 색",
    "color.dim_text": "치수 문자 색",
    "rebar_dim.enabled": "철근 간격 치수 사용",
    "dim.thousands_sep": "치수 천단위 구분",
    "dim.label_zone": "좌·우 치수 라벨 자리",
    "rebar.bar_prefix": "철근 규격 머리글자",
    "rebar.label_style": "철근 표기 방식",
    "rebar.leader_avoid": "지시선 치수선 회피",
    "rebar.length_dims": "길이방향 철근 간격 치수",
    "color.leader": "지시선 색",
    "color.bar_text": "철근 규격 문자 색",
    "color.bubble": "기호 원·선반 색",
    "color.mark_text": "기호 문자 색",
    "color.rebar": "철근 색",
    "rebar.bubble_radius": "기호 원 반지름",
    "rebar.bubble_shelf": "기호 원 위치",
    "rebar.shelf_length": "선반 길이",
    "rebar.leader_horizontal": "수평 지시선 우선",
    "rebar.leader_end": "지시선 끝 표시",
    "rebar.tick_size": "사선 틱 길이",
    "rebar_dim.format": "철근 간격 치수 표기",
    "scale_mode": "축척 결정 방식",
    "scale_free": "임의 축척 허용 (작은 단면 확대)",
    "scale_step": "임의 축척 단위",
}

COLOR_NAMES = {1: "빨강", 2: "노랑", 3: "초록", 4: "하늘", 5: "파랑", 6: "자홍", 7: "흰/검정", 8: "회색", 9: "연회색"}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def flatten(d: dict, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and k != "layers":
            out.update(flatten(v, key + "."))
        else:
            out[key] = v
    return out


def set_path(d: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    cur = d
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value


class Profile:
    """학습/지시사항이 반영된 작도 프로파일."""

    def __init__(self, learned: dict | None = None, instructions: dict | None = None,
                 meta: dict | None = None):
        self.learned = learned or {}
        self.instructions = instructions or {}
        self.meta = meta or {}

    @property
    def rules(self) -> dict:
        return deep_merge(deep_merge(DEFAULT_STANDARD, self.learned), self.instructions)

    def source_of(self, path: str) -> str:
        if path in flatten(self.instructions):
            return "지시사항"
        if path in flatten(self.learned):
            return "학습"
        return "기본표준"

    def to_dict(self) -> dict:
        return {"learned": self.learned, "instructions": self.instructions, "meta": self.meta}

    @classmethod
    def from_dict(cls, d: dict) -> "Profile":
        return cls(d.get("learned"), d.get("instructions"), d.get("meta"))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), "utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Profile":
        p = Path(path)
        if not p.exists():
            return cls()
        return cls.from_dict(json.loads(p.read_text("utf-8")))


# ---------------------------------------------------------------- 철근 간격 치수 표기
# 샘플 표기 → 서식. 위에서부터 먼저 맞는 것 (구체적인 것을 위에)
REBAR_DIM_SAMPLES = [
    (r"^[DH]\d+\s*@\s*\d+\s*\(\s*\d+\s*@\s*\d+\s*=\s*[\d,.]+\s*\)$", "{bar}@{s} ({n}@{s}={L})"),
    (r"^\d+\s*@\s*\d+\s*=\s*[\d,.]+\s*\(\s*[DH]\d+\s*\)$", "{n}@{s}={L} ({bar})"),
    (r"^[DH]\d+\s*-\s*\d+\s*@\s*\d+$", "{bar}-{n}@{s}"),
    (r"^[DH]\d+\s*@\s*\d+$", "{bar}@{s}"),
    (r"^\d+\s*@\s*\d+\s*=\s*[\d,.]+$", "{n}@{s}={L}"),
    (r"^\d+\s*@\s*\d+$", "{n}@{s}"),
    (r"^(?:CTC|C\.T\.C)\s*\d+$", "CTC {s}"),
]


def thousands_sep_from_sample(text: str) -> str | None:
    """'1.500' → '.', '1,500' → ',' (천단위 구분이 보이는 표기에서만)."""
    m = re.search(r"(?<![\d.,])\d{1,3}([.,])\d{3}(?![\d.,])", text or "")
    return m.group(1) if m else None


def rebar_dim_format_from_sample(text: str) -> str | None:
    """도면/지시사항의 표기 예('D19@200', '10@200=2000' 등) → 서식 문자열."""
    t = re.sub(r"\s+", " ", (text or "").strip()).upper().replace("Ｄ", "D")
    for rx, fmt in REBAR_DIM_SAMPLES:
        if re.match(rx, t, re.I):
            return fmt
    return None


def fmt_len(v: float, sep: str = "") -> str:
    """치수 문자: 1,000 이상은 천단위 구분 (sep='.' → 2.000)."""
    t = f"{v:.0f}"
    if sep and abs(v) >= 1000:
        t = f"{v:,.0f}".replace(",", sep)
    return t


def bar_display(bar: str, prefix: str = "auto", fy: float = 400) -> str:
    """D13 → H13 (고강도 SD400 이상) 등 도면 표기 규격."""
    if prefix == "auto":
        prefix = "H" if fy >= 400 else "D"
    return re.sub(r"^[A-Z]+", prefix, bar) if prefix else bar


def format_rebar_dim(fmt: str, bar: str, s: float, n: int, L: float, mark: str = "", sep: str = "") -> str:
    vals = {"bar": bar, "s": f"{s:.0f}", "n": str(n), "L": fmt_len(L, sep), "mark": mark}
    return re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1), m.group(0)), fmt)


def rebar_dim_regex(fmt: str) -> re.Pattern:
    """서식 → 도면 문자 검사용 정규식."""
    parts = {"bar": r"[DH]\d+", "s": r"\d+", "n": r"\d+", "L": r"[\d,.]+", "mark": r"\w+"}
    rx = re.escape(fmt)
    for k, v in parts.items():
        rx = rx.replace(re.escape("{" + k + "}"), v)
    return re.compile("^" + rx.replace(r"\ ", r"\s*") + "$", re.I)
