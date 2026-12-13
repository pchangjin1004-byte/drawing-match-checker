"""구조계산 결과 + 작도 프로파일 → DXF 일반도 (기본 R2000=AC1015, CAD2002 호환, 1:1 mm).

치수 규칙은 프로파일(지시사항 > 학습 > 기본표준)의 dim.* 값을 DIMSCALE(=축척)과 함께 하나의
치수 스타일로 정의하고 모든 치수가 그 스타일을 쓴다.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from ..standards import Profile, bar_display, fmt_len, format_rebar_dim
from .layout import LabelLayout
from .rebar import END_COVER, bars_for, cfwall_counterfort, section_loops, section_outline

KIND_TITLE = {"lwall": "L형 옹벽 일반도", "uflume": "U형 수로 일반도", "pcbox": "PC 박스 일반도",
              "vwall": "직벽식 옹벽 일반도", "cpole": "전철주 기초 일반도", "walkway": "안전점검로 일반도",
              "platform": "승강장 기초 일반도", "cfwall": "2부벽식 옹벽 일반도"}


STANDARD_SCALES = [10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 150, 200]


def free_scale(width_mm: float, height_mm: float, box=(230.0, 170.0), step: int = 1,
               min_scale: float = 1.0) -> int:
    """임의 축척: 작도영역을 채우는 가장 큰 표시배율 (step 단위로 올림, 예 1:21.3 → 1:22).
    표준 축척으로 맞추면 단면이 많이 작아질 때(작은 단면) 쓴다."""
    import math
    fit = max(width_mm / box[0], height_mm / box[1], min_scale, 1.0)
    step = max(int(step or 1), 1)
    return int(math.ceil(fit / step - 1e-9) * step)


def pick_scale(width_mm: float, height_mm: float, box, free: bool = True, step: int = 1,
               min_scale: float = 1.0) -> int:
    """표준 축척이 단면을 8% 넘게 줄이면 임의 축척으로 확대."""
    std = auto_scale(width_mm, height_mm, box)
    while std < min_scale and std < STANDARD_SCALES[-1]:
        std = next(s for s in STANDARD_SCALES if s > std)
    if not free:
        return std
    fr = free_scale(width_mm, height_mm, box, step, min_scale)
    return fr if fr < std / 1.08 else std


def auto_scale(width_mm: float, height_mm: float, box=(230.0, 170.0)) -> int:
    """단면이 시트 작도영역(box, 출력 mm)에 들어가는 가장 큰 표시배율의 표준 축척."""
    for s in STANDARD_SCALES:
        if width_mm / s <= box[0] and height_mm / s <= box[1]:
            return s
    return STANDARD_SCALES[-1]


def _longest_run(pts: list[tuple[float, float]], tol: float = 0.15) -> list[tuple[float, float]]:
    """점 목록에서 같은 방향으로 이어지는 가장 긴 직선 구간 (폐합 둘레의 점은 변마다 끊긴다)."""
    import math

    if len(pts) < 3:
        return pts
    best, cur = [], [pts[0], pts[1]]
    for p in pts[2:]:
        a, b = cur[-2], cur[-1]
        d1 = math.atan2(b[1] - a[1], b[0] - a[0])
        d2 = math.atan2(p[1] - b[1], p[0] - b[0])
        if abs((d2 - d1 + math.pi) % (2 * math.pi) - math.pi) < tol:
            cur.append(p)
        else:
            best = max(best, cur, key=len)
            cur = [b, p]
    return max(best, cur, key=len)


def _face_toward(segs, pt, axis: str, sign: int) -> float | None:
    """pt에서 axis 방향으로 sign(+/-) 쪽 가장 가까운 콘크리트 면 좌표."""
    x0, y0 = pt
    best = None
    for (ax, ay), (bx, by) in segs:
        if axis == "x":
            if min(ay, by) - 1e-6 <= y0 <= max(ay, by) + 1e-6 and abs(by - ay) > 1e-9:
                v = ax + (y0 - ay) * (bx - ax) / (by - ay)
                ok = (v - x0) * sign > 1e-6
                if ok and (best is None or abs(v - x0) < abs(best - x0)):
                    best = v
        else:
            if min(ax, bx) - 1e-6 <= x0 <= max(ax, bx) + 1e-6 and abs(bx - ax) > 1e-9:
                v = ay + (x0 - ax) * (by - ay) / (bx - ax)
                ok = (v - y0) * sign > 1e-6
                if ok and (best is None or abs(v - y0) < abs(best - y0)):
                    best = v
    return best


def _nearest_face(segs, pt, axis: str) -> tuple[float, str]:
    """pt에서 axis 방향(x: 좌우, y: 상하)으로 가장 가까운 콘크리트 면 좌표와 방향."""
    x0, y0 = pt
    best = (float("inf"), x0, "left")
    for (ax, ay), (bx, by) in segs:
        if axis == "x":
            if min(ay, by) - 1e-6 <= y0 <= max(ay, by) + 1e-6 and abs(by - ay) > 1e-9:
                x = ax + (y0 - ay) * (bx - ax) / (by - ay)
                if abs(x - x0) < best[0]:
                    best = (abs(x - x0), x, "left" if x < x0 else "right")
        else:
            if min(ax, bx) - 1e-6 <= x0 <= max(ax, bx) + 1e-6 and abs(bx - ax) > 1e-9:
                y = ay + (x0 - ax) * (by - ay) / (bx - ax)
                if abs(y - y0) < best[0]:
                    best = (abs(y - y0), y, "below" if y < y0 else "above")
    return best[1], best[2]


class Drafter:
    def __init__(self, profile: Profile | None = None, scale: float | None = None):
        self.profile = profile or Profile()
        self.r = self.profile.rules
        self.scale = float(scale or self.r["scale"])
        # CAD2002 호환 AC1015(R2000)가 기본 — 프로파일 dxf_version 으로 바꿀 수 있다
        self.doc = ezdxf.new(self.r.get("dxf_version", "R2000"), setup=True)
        if self.doc.dxfversion < "AC1021":
            # R2000~R2004: 한글을 ANSI_949(cp949)로 저장 — 한글판 CAD2002에서 그대로 열림
            self.doc.header["$DWGCODEPAGE"] = "ANSI_949"
            self.doc.encoding = "cp949"
        self.doc.units = ezdxf.units.MM
        self.msp = self.doc.modelspace()
        self.doc.header["$DIMSCALE"] = self.scale
        self.doc.header["$LTSCALE"] = self.scale * 0.5
        self._setup_layers()
        self._setup_styles()
        # 방향별로 가장 바깥 치수선 위치 (철근 간격 치수를 그 바깥에 배치)
        self.extent: dict[str, float] = {}
        # 라벨 배치용 장애물: 치수 띠(선+문자), 치수보조선, 작도선, 철근
        self.dim_boxes: list = []
        self.ext_segs: list = []
        self.geom_segs: list = []
        self.bar_segs: list = []
        self.fy = 400.0
        self.row_shift: dict[str, int] = {}
        self._short_side: dict = {}             # 짧은 치수 문자가 바깥 높은 쪽을 차지한 위치 (줄별)
        self._row_spans: dict = {}              # 줄별 이미 그린 치수 구간   # 철근 간격 체인이 차지한 안쪽 줄 수 (쪽별)

    # ------------------------------------------------------------ setup
    def _setup_layers(self):
        lm = self.r.get("layer_map", {})
        for logical, a in self.r["layers"].items():
            name = lm.get(logical, logical)  # 학습/지시된 실제 레이어 이름으로 생성
            if name in self.doc.layers:
                continue
            attrs = {"color": a.get("color", 7), "lineweight": a.get("lineweight", 25)}
            col = self.r.get("color", {})
            if logical == "OUTLINE" and col.get("outline"):
                attrs["color"] = int(col["outline"])   # 구조물 색
            if logical == "DIM" and col.get("dim_line"):
                attrs["color"] = int(col["dim_line"])
            if logical == "LEADER" and col.get("leader"):
                attrs["color"] = int(col["leader"])
            if logical == "REBAR" and col.get("rebar"):
                attrs["color"] = int(col["rebar"])
            if a.get("linetype") and a["linetype"] in self.doc.linetypes:
                attrs["linetype"] = a["linetype"]
            self.doc.layers.add(name, **attrs)

    def L(self, logical: str) -> str:
        """논리 레이어 → 학습/지시된 실제 레이어 이름."""
        return self.r.get("layer_map", {}).get(logical, logical)

    def _setup_styles(self):
        t = self.r["text"]
        if t["style_name"] not in self.doc.styles:
            self.doc.styles.new(t["style_name"], dxfattribs={"font": t["font"], "width": t["width_factor"]})
        d = self.r["dim"]
        ds = self.doc.dimstyles.new(d["style_name"])
        ds.dxf.dimscale = self.scale
        ds.dxf.dimtxt = d["text_height"]
        ds.dxf.dimexo = d["ext_offset"]
        ds.dxf.dimexe = d["ext_extend"]
        ds.dxf.dimasz = d["arrow_size"]
        ds.dxf.dimgap = d["text_gap"]
        ds.dxf.dimdec = int(d["decimals"])
        ds.dxf.dimtad = 1
        ds.dxf.dimjust = 0
        ds.dxf.dimtih = 0
        ds.dxf.dimtoh = 0
        ds.dxf.dimtxsty = t["style_name"]
        col = self.r.get("color", {})
        ds.dxf.dimclrd = int(col.get("dim_line", 3))   # 치수선
        ds.dxf.dimclre = int(col.get("dim_ext", 3))    # 치수보조선
        ds.dxf.dimclrt = int(col.get("dim_text", 3))   # 치수 문자
        ds.dxf.dimlunit = 2
        ds.dxf.dimzin = 8
        arrow = d["arrow"].upper()
        ds.set_arrows(blk="" if arrow in ("CLOSED_FILLED", "ARROW") else arrow)
        self.dimstyle = d["style_name"]

    # ------------------------------------------------------------ helpers
    def paper(self, mm: float) -> float:
        return mm * self.scale

    def poly(self, pts, layer, closed=False):
        clean = [pts[0]] + [p for a, p in zip(pts, pts[1:]) if abs(a[0] - p[0]) > 1e-6 or abs(a[1] - p[1]) > 1e-6]
        if layer in ("OUTLINE", "HATCH", "REBAR", "CENTER"):
            ring = clean + ([clean[0]] if closed else [])
            tgt = self.bar_segs if layer == "REBAR" else self.geom_segs
            tgt += [(a[0], a[1], b[0], b[1]) for a, b in zip(ring, ring[1:])]
        return self.msp.add_lwpolyline(clean, close=closed, dxfattribs={"layer": self.L(layer)})

    def bar_text(self, bar: str) -> str:
        return bar_display(bar, self.r.get("rebar", {}).get("bar_prefix", "auto"), self.fy)

    def real_text(self, v: float) -> str:
        """실제 길이 치수 문자 (줄여 그린 부재용) — 천단위 구분 규칙 적용."""
        return fmt_len(v, self.r["dim"].get("thousands_sep", ""))

    def dim_text(self, v: float) -> str | None:
        """천단위 구분 치수 문자 (1,000 미만이거나 구분자 없음 → None: 측정값 그대로)."""
        sep = self.r["dim"].get("thousands_sep", "")
        return fmt_len(v, sep) if sep and abs(v) >= 1000 - 1e-6 else None

    def _dim(self, p1, p2, base, vertical, text=None):
        """치수 하나 (DM-STD) + 라벨 배치용 장애물 기록."""
        kw = {"text": text} if text else {}
        d = self.r["dim"]
        span = abs((p2[1] - p1[1]) if vertical else (p2[0] - p1[0]))
        label0 = text or f"{span:.0f}"
        tw0 = self.paper(len(label0) * d["text_height"] * 0.85)
        key = ("v" if vertical else "h", round(base, 3))
        lo, hi = sorted(((p1[1], p2[1]) if vertical else (p1[0], p2[0])))
        spans = self._row_spans.setdefault(key, [])
        if text and "=" in text and "@" in text and span < tw0 + self.paper(1.5):
            # 철근 체인 문자가 안 들어가면 사내 도면처럼 두 줄: 치수선 위 '2@250', 아래 '=535'
            a_, b_ = text.split("=", 1)
            text = f"{a_}\\X={b_}"
            kw["text"] = text
            tw0 = self.paper(max(len(a_), len(b_) + 1) * d["text_height"] * 0.85)
        low_taken = any(abs(h - lo) < 1e-6 or (l < lo < h) for l, h in spans) or self._short_side.get(key) == lo
        # 낮은 쪽 이웃이 있고 문자가 구간 안에 겨우 들어가면 가운데 그대로 (높은 쪽 이웃 문자와 겹침 방지)
        fits = low_taken and span >= tw0 + self.paper(0.3)
        raised = 0.0
        if span < tw0 + self.paper(1.5) and not fits:
            # 짧은 숫자: 보조선 바깥 중 이웃 치수가 없는 쪽으로 (체인은 낮은 쪽부터 그리므로 낮은 쪽이 차 있으면 높은 쪽)
            th = self.paper(d["text_height"] * 0.5 + d["text_gap"])
            if low_taken:
                # 낮은 쪽은 이웃 치수 — 높은 쪽 이웃 문자와도 겹치지 않게 구간 가운데에서 한 단 올려 쓴다
                c = (lo + hi) / 2
                raised = self.paper(d["text_height"] * 1.15)
                th += raised
            else:
                c = lo - tw0 * 0.6 - self.paper(0.5)
            kw["location"] = (base - th, c) if vertical else (c, base + th)
            kw["override"] = {"dimtmove": 2}
        spans.append((lo, hi))
        if vertical:
            dim = self.msp.add_linear_dim(base=(base, p1[1]), p1=p1, p2=p2, angle=90, dimstyle=self.dimstyle,
                                          dxfattribs={"layer": self.L("DIM")}, **kw)
        else:
            dim = self.msp.add_linear_dim(base=(p1[0], base), p1=p1, p2=p2, angle=0, dimstyle=self.dimstyle,
                                          dxfattribs={"layer": self.L("DIM")}, **kw)
        dim.render()
        d = self.r["dim"]
        th = self.paper(d["text_height"] + d["text_gap"] + 0.6)
        pad = self.paper(0.6)
        exe = self.paper(d["ext_extend"])
        label = text or f"{abs((p2[1] - p1[1]) if vertical else (p2[0] - p1[0])):.0f}"
        tw = self.paper(len(label) * d["text_height"] * 0.85)
        if vertical:
            a, b = sorted((p1[1], p2[1]))
            if b - a < tw + self.paper(2):           # 문자가 치수보조선 밖으로 나가는 짧은 치수
                a, b = a - tw, b + tw
            self.dim_boxes.append((base - th - raised, a, base + pad, b))
            for p in (p1, p2):
                self.ext_segs.append((p[0], p[1], base + (exe if base > p[0] else -exe), p[1]))
        else:
            a, b = sorted((p1[0], p2[0]))
            if b - a < tw + self.paper(2):
                a, b = a - tw, b + tw
            self.dim_boxes.append((a, base - pad, b, base + th + raised))
            for p in (p1, p2):
                self.ext_segs.append((p[0], p[1], p[0], base + (exe if base > p[1] else -exe)))
        return dim

    def text(self, s, pos, h_mm, layer="TEXT", align=TextEntityAlignment.BOTTOM_LEFT, rot=0.0):
        t = self.msp.add_text(s, height=self.paper(h_mm), rotation=rot,
                              dxfattribs={"layer": self.L(layer), "style": self.r["text"]["style_name"]})
        t.set_placement(pos, align=align)
        return t

    def hdim(self, x1, x2, y_ref, row, below=True, text=None, shift=True):
        d = self.r["dim"]
        if shift:
            row += self.row_shift.get("below" if below else "above", 0)
        off = self.paper(d["first_offset"] + row * d["row_spacing"])
        base_y = y_ref - off if below else y_ref + off
        self._dim((x1, y_ref), (x2, y_ref), base_y, False, text or self.dim_text(abs(x2 - x1)))
        self._track("below" if below else "above", base_y)

    def vdim(self, y1, y2, x_ref, row, left=True, text=None, shift=True):
        d = self.r["dim"]
        if shift:
            row += self.row_shift.get("left" if left else "right", 0)
        off = self.paper(d["first_offset"] + self.side_zone() + row * d["row_spacing"])
        base_x = x_ref - off if left else x_ref + off
        self._dim((x_ref, y1), (x_ref, y2), base_x, True, text or self.dim_text(abs(y2 - y1)))
        self._track("left" if left else "right", base_x)

    def right_of(self, x_default: float, ox: float) -> float:
        """라벨 x (단면 좌표): 기본 위치와 오른쪽 치수 줄 바깥 중 더 바깥."""
        r = self.extent.get("right")
        return x_default if r is None else max(x_default, r - ox + self.paper(10))

    def left_of(self, x_default: float, ox: float) -> float:
        l = self.extent.get("left")
        return x_default if l is None else min(x_default, l - ox - self.paper(26))

    def above(self, y_default: float, oy: float) -> float:
        a = self.extent.get("above")
        return y_default if a is None else max(y_default, a - oy + self.paper(8))

    def _track(self, side: str, coord: float):
        cur = self.extent.get(side)
        outer = min if side in ("below", "left") else max
        self.extent[side] = coord if cur is None else outer(cur, coord)

    # ------------------------------------------------------------ 철근 간격 치수
    def side_zone(self) -> float:
        """좌·우 치수의 라벨 자리 (출력 mm): 구조물과 치수선 사이에 기호 라벨이 들어간다."""
        return float(self.r["dim"].get("label_zone", 0) or 0)

    def rebar_dim_plan(self, bars, loops):
        """철근 간격 치수 계획 (단면 좌표). 배력철근 줄마다 가장 긴 직선 구간 → 놓을 쪽(side)·외곽 여부.
        같은 쪽에 같은 문자(앞·뒷면 같은 간격)가 반복되면 하나만 남긴다 (사내 도면: 쪽마다 철근 체인 한 줄)."""
        cfg = self.r.get("rebar_dim", {})
        if not cfg.get("enabled", True):
            return []
        segs = [(a, b) for lp in loops for a, b in zip(lp, lp[1:] + lp[:1])]
        xs = [p[0] for sg in segs for p in sg]
        ys = [p[1] for sg in segs for p in sg]
        bb = (min(xs), min(ys), max(xs), max(ys))
        d = self.r["dim"]
        sep = d.get("thousands_sep", "")
        tol = self.paper(d["first_offset"]) * 0.9
        plan, seen = [], set()
        for b in bars:
            if b["kind"] == "main" or len(b.get("dots", [])) < 3:
                continue
            run = _longest_run(list(b["dots"]))
            if len(run) < 3:
                continue
            (x1, y1), (x2, y2) = run[0], run[-1]
            vertical = abs(x2 - x1) < abs(y2 - y1)
            n = len(run) - 1
            length = abs(y2 - y1) if vertical else abs(x2 - x1)
            if abs(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 - n * b["spacing"]) < 1.0:
                length = n * b["spacing"]        # 경사면: 투영 길이 대신 면을 따른 길이(n×s)로 표기
            text = format_rebar_dim(cfg.get("format", "{n}@{s}={L}"), self.bar_text(b["bar"]), b["spacing"], n,
                                    length, b["mark"], sep)
            mid = ((x1 + x2) / 2, (y1 + y2) / 2)
            if vertical:
                face, side = _nearest_face(segs, mid, axis="x")
                edge = abs(face - (bb[0] if side == "left" else bb[2])) < tol
            else:
                face, side = _nearest_face(segs, mid, axis="y")
                edge = abs(face - (bb[1] if side == "below" else bb[3])) < tol
            if not edge:
                # 안쪽 면(뒷굽 위 벽체 배면 등)이면 반대쪽 외곽 면 바깥에 둔다 — 단면 안을 라벨 자리로 비운다
                opp = {"left": "right", "right": "left", "below": "above", "above": "below"}[side]
                of = _face_toward(segs, mid, "x" if vertical else "y", -1 if opp in ("left", "below") else 1)
                ob = {"left": bb[0], "right": bb[2], "below": bb[1], "above": bb[3]}[opp]
                if of is not None and abs(of - ob) < tol:
                    side, face, edge = opp, of, True
            key = (side, text) if edge else None
            if key and key in seen:
                continue                     # 같은 쪽 같은 간격 체인 중복 → 생략
            if key:
                seen.add(key)
            plan.append({"bar": b, "run": run, "vertical": vertical, "n": n, "length": length, "text": text,
                         "side": side, "face": face, "edge": edge})
        rows: dict = {}
        for e in plan:                       # 외곽 쪽마다 구조물에 가까운 줄부터 차례로
            if e["edge"]:
                e["row"] = rows.get(e["side"], 0)
                rows[e["side"]] = e["row"] + 1
        self._rebar_bb = bb
        return plan

    def reserve_rebar_rows(self, plan):
        """철근 간격 체인을 구조물 바로 바깥 줄에 두고, 형상 치수는 그 바깥 줄부터 (사내 도면 배치)."""
        for e in plan:
            if e["edge"]:
                self.row_shift[e["side"]] = max(self.row_shift.get(e["side"], 0), e["row"] + 1)

    def rebar_dims(self, bars, loops, ox=0.0, oy=0.0, plan=None):
        """계획대로 철근 간격 치수 체인 '면 | n@s=L | 면'을 그린다 (사진·사내 도면 예: 60 | 16@300=4.800 | 60)."""
        if plan is None:
            plan = self.rebar_dim_plan(bars, loops)
        if not plan:
            return []
        segs = [((a[0] + ox, a[1] + oy), (b[0] + ox, b[1] + oy))
                for lp in loops for a, b in zip(lp, lp[1:] + lp[:1])]
        b0 = self._rebar_bb
        bb = (b0[0] + ox, b0[1] + oy, b0[2] + ox, b0[3] + oy)
        d = self.r["dim"]
        out = []
        for e in plan:
            b, side = e["bar"], e["side"]
            (x1, y1), (x2, y2) = [(x + ox, y + oy) for x, y in (e["run"][0], e["run"][-1])]
            sgn = -1 if side in ("left", "below") else 1
            if e["edge"]:
                base = {"left": bb[0], "right": bb[2], "below": bb[1], "above": bb[3]}[side]
                zone = self.side_zone() if side in ("left", "right") else 0.0
                if e["row"] < self.row_shift.get(side, 0):     # 예약한 안쪽 줄
                    pos = base + sgn * self.paper(d["first_offset"] + zone + e["row"] * d["row_spacing"])
                elif side in self.extent:                         # 예약 안 했으면 기존 치수 바깥
                    pos = self.extent[side] + sgn * self.paper(d["row_spacing"])
                else:
                    pos = base + sgn * self.paper(d["first_offset"])
            else:
                pos = e["face"] + (ox if e["vertical"] else oy) + sgn * self.paper(d["first_offset"])
            text = e["text"]
            lim = 2 * b["spacing"] + 1      # 끝 치수는 피복·첫 간격 정도만 (멀리 떨어진 면은 생략)
            if e["vertical"]:
                p1, p2 = sorted([(x1, y1), (x2, y2)], key=lambda p: p[1])
                f1 = _face_toward(segs, p1, "y", -1)
                f2 = _face_toward(segs, p2, "y", 1)
                if f1 is not None and 1 < p1[1] - f1 <= lim:
                    self._dim((p1[0], f1), p1, pos, True, self.dim_text(p1[1] - f1))
                self._dim(p1, p2, pos, True, text)
                if f2 is not None and 1 < f2 - p2[1] <= lim:
                    self._dim(p2, (p2[0], f2), pos, True, self.dim_text(f2 - p2[1]))
            else:
                p1, p2 = sorted([(x1, y1), (x2, y2)], key=lambda p: p[0])
                f1 = _face_toward(segs, p1, "x", -1)
                f2 = _face_toward(segs, p2, "x", 1)
                if f1 is not None and 1 < p1[0] - f1 <= lim:
                    self._dim((f1, p1[1]), p1, pos, False, self.dim_text(p1[0] - f1))
                self._dim(p1, p2, pos, False, text)
                if f2 is not None and 1 < f2 - p2[0] <= lim:
                    self._dim(p2, (f2, p2[1]), pos, False, self.dim_text(f2 - p2[0]))
            if e["edge"]:
                self._track(side, pos)
            out.append({"mark": b["mark"], "text": text, "n": e["n"], "length": round(e["length"], 1),
                        "side": side})
        return out

    def hdims_chain(self, xs, y_ref, row, below=True):
        for a, b in zip(xs, xs[1:]):
            if b - a > 1e-6:
                self.hdim(a, b, y_ref, row, below)

    def vdims_chain(self, ys, x_ref, row, left=True):
        for a, b in zip(ys, ys[1:]):
            if b - a > 1e-6:
                self.vdim(a, b, x_ref, row, left)

    # ------------------------------------------------------------ 공통 요소
    def draw_bars(self, bars, ox=0.0, oy=0.0):
        rr = self.paper(self.r["rebar"]["dot_radius"])
        for b in bars:
            if b["kind"] == "main":
                self.poly([(x + ox, y + oy) for x, y in b["points"]], "REBAR")
            else:
                for x, y in b["dots"]:
                    self.bar_segs += [(x + ox - rr, y + oy, x + ox + rr, y + oy),
                                      (x + ox, y + oy - rr, x + ox, y + oy + rr)]
                    self.msp.add_circle((x + ox, y + oy), rr, dxfattribs={"layer": self.L("REBAR")})
                    hatch = self.msp.add_hatch(color=int(self.r.get("color", {}).get("rebar", 1)),
                                               dxfattribs={"layer": self.L("REBAR")})
                    hatch.paths.add_edge_path().add_arc((x + ox, y + oy), rr, 0, 360)

    def bar_label(self, b, anchor, target, ox=0.0, oy=0.0):
        """인출선 + '기호 직경@간격' 라벨."""
        ax, ay = anchor[0] + ox, anchor[1] + oy
        tx, ty = target[0] + ox, target[1] + oy
        self.msp.add_line((ax, ay), (tx, ty), dxfattribs={"layer": self.L("TEXT")})
        label = f"{b['mark']} {b['bar']}@{b['spacing']:.0f}"
        self.msp.add_line((tx, ty), (tx + self.paper(22), ty), dxfattribs={"layer": self.L("TEXT")})
        self.text(label, (tx + self.paper(0.5), ty + self.paper(0.6)), self.r["text"]["note_height"])

    # ------------------------------------------------------------ 원형 기호 라벨 (사진 예: ④-② + H13)
    def bubble_text(self, b):
        """선반 위 문자: 규격(H13). 간격이 다른 치수에 없으면(길이방향 줄 생략 시 주철근) H13@250."""
        t = self.bar_text(b["bar"])
        if b["kind"] == "main" and not getattr(self, "strip_drawn", False):
            t += f"@{b['spacing']:.0f}"
        return t

    def _bubble_geom(self, b):
        """기호 라벨 치수 (출력 mm → 모형): 원 반지름, 규격 문자 폭, 선반 길이, 상자 위/아래 높이."""
        rc = self.r.get("rebar", {})
        nh = self.r["text"]["note_height"]
        r = self.paper(rc.get("bubble_radius") or nh * 1.3)
        tw = self.paper(len(self.bubble_text(b)) * nh * 0.8)
        shelf = max(self.paper(rc.get("shelf_length", 0) or 0), tw + 2 * r + self.paper(3))
        if rc.get("bubble_shelf", "under") == "under":
            return r, tw, shelf, self.paper(0.6), 2 * r + self.paper(0.4)
        return r, tw, shelf, r + self.paper(0.4), max(r, self.paper(nh + 1.2)) + self.paper(0.4)

    def bubble(self, b, anchor, attach, d, fan=()):
        """사내 도면 방식: 지시선(철근→선반 끝, 끝에 45° 사선) + 선반 + 선반 위 규격(H13) + 선반 끝 원 안 기호.
        원은 선반 위에 얹히거나(under) 선반이 중심을 지난다(center)."""
        rc = self.r.get("rebar", {})
        col = self.r.get("color", {})
        nh = self.r["text"]["note_height"]
        r, tw, shelf, _, _ = self._bubble_geom(b)
        txt = self.bubble_text(b)
        ax, ay = attach
        lay = {"layer": self.L("LEADER")}
        ts = self.paper(rc.get("tick_size", 1.8)) / 2 / 1.4142
        for p in (anchor, *fan):
            self.msp.add_line(p, (ax, ay), dxfattribs=lay)
            if rc.get("leader_end", "tick") == "tick":     # 철근 위치에 45° 사선 틱
                self.msp.add_line((p[0] - ts, p[1] - ts), (p[0] + ts, p[1] + ts), dxfattribs=lay)
        under = rc.get("bubble_shelf", "under") == "under"
        ex = ax + d * shelf
        cx = ex - d * (r + self.paper(1.0))
        cy = ay + r if under else ay
        bub = dict(lay)
        if col.get("bubble") and int(col["bubble"]) != int(col.get("leader", col["bubble"])):
            bub["color"] = int(col["bubble"])
        self.msp.add_line((ax, ay), (ex, ay), dxfattribs=bub)
        self.msp.add_circle((cx, cy), r, dxfattribs=bub)
        mh = min(nh, 1.7 * (r / self.scale) / (0.75 * max(len(b["mark"]), 2)))   # 원 안에 들어가는 높이
        t = self.text(b["mark"], (cx, cy), mh, "TEXT", TextEntityAlignment.MIDDLE_CENTER)
        t.dxf.color = int(col.get("mark_text", col.get("dim_text", 7)))
        tx_c = (ax + (cx - d * r)) / 2
        bt = self.text(txt, (tx_c, ay + self.paper(1.2)), nh, "TEXT", TextEntityAlignment.BOTTOM_CENTER)
        bt.dxf.color = int(col.get("bar_text", 2))
        return shelf

    def label_size(self, b):
        r, tw, shelf, hb, ha = self._bubble_geom(b)
        return shelf + self.paper(0.5), hb, ha

    def section_bbox(self):
        xs = [v for s in self.geom_segs + self.bar_segs for v in (s[0], s[2])]
        ys = [v for s in self.geom_segs + self.bar_segs for v in (s[1], s[3])]
        return min(xs), min(ys), max(xs), max(ys)

    def label_bars(self, bars, loops, ox, oy, area):
        """모든 철근에 원형 기호 라벨. 지시선이 치수선·치수 문자·다른 라벨과 겹치지 않는 위치를 고른다."""
        rcfg = self.r.get("rebar", {})
        targets = [b for b in bars if b.get("label", True)]
        if rcfg.get("label_style", "bubble") != "bubble":
            bx0, _, bx1, by1 = self.section_bbox()
            lab_x = self.right_of(bx1 + self.paper(25), 0)
            for k, b in enumerate(targets):
                self.bar_label(b, self._anchors(b, ox, oy)[0], (lab_x, by1 - self.paper(12) * (k + 1)))
            return []
        lay = LabelLayout(area)
        lay.dim_boxes = list(self.dim_boxes)
        lay.ext_segs = list(self.ext_segs)
        lay.outline_segs = list(self.geom_segs)
        lay.bar_segs = list(self.bar_segs)
        lay.solid = [([(x + ox, y + oy) for x, y in lp], hole) for lp, hole in loops]
        x0, y0, x1, y1 = self.section_bbox()
        ext = self.extent
        region = (min(x0, ext.get("left", x0)) - self.paper(50), min(y0, ext.get("below", y0)) - self.paper(30),
                  max(x1, ext.get("right", x1)) + self.paper(80), max(y1, ext.get("above", y1)) + self.paper(35))
        step = self.paper(2.5)
        placed = []
        # 큰 철근(주철근)부터, 같은 종류는 위→아래 순
        targets.sort(key=lambda b: (b["kind"] != "main", -max(p[1] for p in (b["points"] or b["dots"]))))
        for b in targets:
            anchors = self._anchors(b, ox, oy)
            size = self.label_size(b)
            lay.horizontal = bool(rcfg.get("leader_horizontal", True))
            res = lay.best(anchors, size, region, step, self.paper(4), self.paper(10)) if rcfg.get(
                "leader_avoid", True) else None
            if res is not None and res[-1] >= 1000:   # 겹침이 남으면 더 넓은 영역·긴 지시선으로 다시
                wide = (region[0] - self.paper(40), region[1] - self.paper(40),
                        region[2] + self.paper(40), region[3] + self.paper(30))
                res2 = lay.best(anchors, size, wide, step, self.paper(4), self.paper(10), max_len=self.paper(140))
                if res2 is not None and res2[-1] < res[-1]:
                    res = res2
            if res is None:     # 자리가 없으면 오른쪽 치수 바깥 열
                anc = anchors[len(anchors) // 2]
                attach = (self.right_of(x1 + self.paper(25), 0), anc[1] + self.paper(8))
                d = 1
            else:
                anc, attach, d, _, cost = res
            fan = lay.clean_fan(attach, self._fan(b, anc, ox, oy))
            self.bubble(b, anc, attach, d, fan)
            w, hb, ha = self.label_size(b)
            bx0 = attach[0] if d > 0 else attach[0] - w
            box = (bx0, attach[1] - hb, bx0 + w, attach[1] + ha)
            lay.commit(box, [(p[0], p[1], attach[0], attach[1]) for p in (anc, *fan)])
            placed.append({"mark": b["mark"], "text": self.bubble_text(b), "anchor": anc, "attach": attach,
                           "cost": None if res is None else round(cost, 1)})
        self.label_layout = lay
        # 검증용: 지시선이 치수 띠(치수선+문자)를 지나는 횟수 (0이어야 함)
        import numpy as np
        from .layout import box_edges, seg_cross
        segs = np.asarray(lay.leader_segs, float).reshape(-1, 4)
        edges = np.asarray([e for bx in self.dim_boxes for e in box_edges(bx)], float).reshape(-1, 4)
        self.leader_dim_crossings = int(seg_cross(segs[:, :2], segs[:, 2:], edges).any(1).sum()) if len(segs) else 0
        return placed

    def _anchors(self, b, ox, oy, k_max=18):
        import math
        if b["kind"] == "main":
            pts = [(x + ox, y + oy) for x, y in b["points"]]
            segs = [(p, q) for p, q in zip(pts, pts[1:]) if math.dist(p, q) > self.paper(4)]
            out = [(p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f) for p, q in segs
                   for f in (0.2, 0.35, 0.5, 0.65, 0.8)]
        else:   # 배력철근: 모든 점이 후보 (가장자리 줄에만 묶이지 않게), 양 끝 모서리 점은 제외
            run = [(x + ox, y + oy) for x, y in b["dots"]]
            out = run[1:-1] or run
            k_max = 24
        if len(out) > k_max:
            out = [out[round(i * (len(out) - 1) / (k_max - 1))] for i in range(k_max)]
        return out

    def _fan(self, b, anc, ox, oy):
        """배력철근은 인접 점 2개에도 지시선을 뻗어 같은 철근 줄임을 보인다."""
        if b["kind"] == "main":
            return ()
        import math
        pts = [(x + ox, y + oy) for x, y in b["dots"]]
        near = sorted((p for p in pts if 1e-6 < math.dist(p, anc) <= b["spacing"] * 1.6),
                      key=lambda p: math.dist(p, anc))
        return tuple(near[:2])

    # ------------------------------------------------------------ 길이방향 주철근 간격 (단면 아래 치수 줄)
    def length_strip(self, bars, length, x0, y_top, max_w):
        """PC 길이 L에 대해 주철근 그룹마다 '끝 | n@s=L | 끝' 치수 줄 + 전체 길이 줄."""
        if not self.r.get("rebar", {}).get("length_dims", True) or length > max_w:
            return None
        groups: dict = {}
        for b in bars:
            if b["kind"] != "main" or b.get("count", 0) < 2 or b.get("strip") is False:
                continue
            groups.setdefault((b["spacing"], b["count"], self.bar_text(b["bar"])), []).append(b["mark"])
        if not groups:
            return None
        d = self.r["dim"]
        sep = d.get("thousands_sep", "")
        fmt = self.r.get("rebar_dim", {}).get("format", "{n}@{s}={L}")
        nh = self.r["text"]["note_height"]
        y_line = y_top
        self.text(f"길이방향 주철근 배치 (L={fmt_len(length, sep)})", (x0, y_line + self.paper(2.5)), nh)
        self.msp.add_line((x0, y_line), (x0 + length, y_line), dxfattribs={"layer": self.L("OUTLINE")})
        for x in (x0, x0 + length):
            self.msp.add_line((x, y_line - self.paper(1.5)), (x, y_line + self.paper(1.5)),
                              dxfattribs={"layer": self.L("OUTLINE")})
        rows = []
        for row, ((s, n, bt), marks) in enumerate(sorted(groups.items(), key=lambda kv: -kv[0][0])):
            span = (n - 1) * s
            e = (length - span) / 2
            xs = [x0, x0 + e, x0 + e + span, x0 + length]
            for x in xs[1:3]:
                self.msp.add_line((x, y_line - self.paper(1.2)), (x, y_line + self.paper(1.2)),
                                  dxfattribs={"layer": self.L("REBAR")})
            text = format_rebar_dim(fmt, bt, s, n - 1, span, "/".join(marks), sep)
            self.hdim(xs[0], xs[1], y_line, row, True, shift=False)
            self.hdim(xs[1], xs[2], y_line, row, True, text=text, shift=False)
            self.hdim(xs[2], xs[3], y_line, row, True, shift=False)
            base = y_line - self.paper(d["first_offset"] + row * d["row_spacing"])
            lt = self.text(f"({'·'.join(marks)} {bt})", (x0 + length + self.paper(12), base + self.paper(0.5)), nh)
            lt.dxf.color = int(self.r.get("color", {}).get("leader", 1))
            rows.append({"marks": marks, "text": text, "edge": round(e, 1)})
        self.hdim(x0, x0 + length, y_line, len(groups), True, shift=False)
        return rows

    def schedule_table(self, bars, x0, y0):
        """철근상세표 — 내역서와 같은 데이터."""
        h = self.r["text"]["note_height"]
        cols = [("기호", 12), ("규격", 12), ("길이(mm)", 20), ("수량", 12), ("총길이(m)", 20),
                ("단위중량", 18), ("중량(kg)", 20)]
        rh = self.paper(6)
        widths = [self.paper(w) for _, w in cols]
        total_w = sum(widths)
        rows = [[c for c, _ in cols]]
        for b in bars:
            rows.append([b["mark"], self.bar_text(b["bar"]), f"{b['length']:.0f}", f"{b['count']}", f"{b['total_m']:.2f}",
                         f"{b['unit_kg']:.3f}", f"{b['total_kg']:.2f}"])
        total = sum(b["total_kg"] for b in bars)
        rows.append(["합계", "", "", "", "", "", f"{total:.2f}"])
        self.text("철근상세표 (PC 1개당)", (x0, y0 + self.paper(2)), self.r["text"]["label_height"])
        for i in range(len(rows) + 1):
            y = y0 - i * rh
            self.msp.add_line((x0, y), (x0 + total_w, y), dxfattribs={"layer": self.L("TABLE")})
        x = x0
        for w in widths + [0]:
            self.msp.add_line((x, y0), (x, y0 - len(rows) * rh), dxfattribs={"layer": self.L("TABLE")})
            x += w
        for i, row in enumerate(rows):
            x = x0
            for w, val in zip(widths, row):
                self.text(val, (x + w / 2, y0 - i * rh - rh / 2), h, "TABLE", TextEntityAlignment.MIDDLE_CENTER)
                x += w
        return total_w, len(rows) * rh

    def notes(self, lines, x0, y0):
        h = self.r["text"]["note_height"]
        self.text("주 기", (x0, y0), self.r["text"]["label_height"])
        for i, line in enumerate(lines, start=1):
            self.text(line, (x0, y0 - self.paper(h * 1.8 * i)), h)

    def sheet(self, title, project):
        sh = self.r["sheet"]
        W, Hh, m = self.paper(sh["width"]), self.paper(sh["height"]), self.paper(sh["margin"])
        self.poly([(0, 0), (W, 0), (W, Hh), (0, Hh)], "BORDER", closed=True)
        self.poly([(m, m), (W - m, m), (W - m, Hh - m), (m, Hh - m)], "BORDER", closed=True)
        # 표제란
        tw, th = self.paper(130), self.paper(36)
        x0, y0 = W - m - tw, m
        self.poly([(x0, y0), (x0 + tw, y0), (x0 + tw, y0 + th), (x0, y0 + th)], "BORDER", closed=True)
        for k in (1, 2, 3):
            yy = y0 + th * k / 4
            self.msp.add_line((x0, yy), (x0 + tw, yy), dxfattribs={"layer": self.L("BORDER")})
        self.msp.add_line((x0 + self.paper(30), y0), (x0 + self.paper(30), y0 + th), dxfattribs={"layer": self.L("BORDER")})
        h = self.r["text"]["note_height"]
        fields = [("공 사 명", project), ("도 면 명", title), ("축    척", f"1:{self.scale:.0f}"),
                  ("작 성 일", dt.date.today().isoformat())]
        for i, (k, v) in enumerate(fields):
            yy = y0 + th - th * (i + 0.5) / 4
            self.text(k, (x0 + self.paper(15), yy), h, "TEXT", TextEntityAlignment.MIDDLE_CENTER)
            self.text(v, (x0 + self.paper(33), yy), h, "TEXT", TextEntityAlignment.MIDDLE_LEFT)
        return W, Hh, m

    def save(self, path):
        path = Path(path)
        self.doc.saveas(path)
        self.dxf_check = verify_dxf(path)
        return path


def verify_dxf(path) -> dict:
    """저장한 DXF를 다시 읽어 버전·감사(audit) 오류를 확인한다. 실제 CAD 열기 확인은 별도로 필요."""
    try:
        doc = ezdxf.readfile(path)
        aud = doc.audit()
        return {"ok": not aud.has_errors, "version": doc.dxfversion, "codepage": doc.header.get("$DWGCODEPAGE"),
                "errors": len(aud.errors),
                "fixes": len(aud.fixes), "entities": len(doc.modelspace())}
    except Exception as e:      # noqa: BLE001 — 읽기 실패 자체를 결과로 남긴다
        return {"ok": False, "version": None, "errors": 1, "fixes": 0, "entities": 0, "error": str(e)}


# ---------------------------------------------------------------- 형식별 작도
def _place(dr: Drafter, w: float, h: float):
    """시트 왼쪽 위 영역에 단면 배치 원점."""
    sh = dr.r["sheet"]
    m = dr.paper(sh["margin"])
    return (m + dr.paper(_top_band(dr) + 5 + dr.side_zone()),
            dr.paper(sh["height"]) - m - dr.paper(_top_band(dr)) - h)


def _top_band(dr: Drafter) -> float:
    """단면 위쪽 여백 (출력 mm): 치수 2줄 + 제목."""
    d = dr.r["dim"]
    return d["first_offset"] + d["row_spacing"] + dr.r["text"]["title_height"] + 12


def draw_lwall(result: dict, dr: Drafter):
    g = result["geometry"]
    H, B, D, toe, t1, t2 = g["H"], g["B"], g["D"], g["toe"], g["t_top"], g["t_bot"]
    xb = toe + t2
    ox, oy = _place(dr, B, H)
    P = lambda x, y: (x + ox, y + oy)
    dr.poly([P(x, y) for x, y in section_outline(g)], "OUTLINE", closed=True)
    # 배면 지반선
    import math
    tb = math.tan(math.radians(g.get("beta", 0)))
    gl_end = B + dr.paper(15)
    dr.poly([P(xb, H), P(gl_end, H + (gl_end - xb) * tb)], "HATCH")
    # 기초 하부 지반선
    dr.poly([P(-dr.paper(8), 0), P(gl_end, 0)], "HATCH")
    # 벽체 중심선
    dr.msp.add_line(P(xb - t2 / 2, -dr.paper(5)), P(xb - t2 / 2, H + dr.paper(5)),
                    dxfattribs={"layer": dr.L("CENTER")})
    bars = bars_for(result)
    dr.draw_bars(bars, ox, oy)
    # 치수 — 하단: 앞굽/벽체/뒷굽 → 전체
    for a, b in zip([0, toe, xb], [toe, xb, B]):
        if b - a > 1e-6:
            dr.hdim(a + ox, b + ox, oy, 0, below=True)
    dr.hdim(ox, B + ox, oy, 1, below=True)
    # 상단: 벽체 상단 두께
    dr.hdim(xb - t1 + ox, xb + ox, H + oy, 0, below=False)
    # 좌측: 저판두께 / 벽체높이 → 전체높이
    dr.vdim(oy, D + oy, ox, 0, left=True)
    dr.vdim(D + oy, H + oy, ox, 0, left=True)
    dr.vdim(oy, H + oy, ox, 1, left=True)
    return bars, (ox, oy)


def draw_uflume(result: dict, dr: Drafter):
    g = result["geometry"]
    W, Hw, tw, tb, B, H = g["W_in"], g["Hw"], g["tw"], g["tb"], g["B"], g["H"]
    ox, oy = _place(dr, B, H)
    P = lambda x, y: (x + ox, y + oy)
    dr.poly([P(x, y) for x, y in section_outline(g)], "OUTLINE", closed=True)
    dr.poly([P(-dr.paper(10), 0), P(B + dr.paper(10), 0)], "HATCH")
    dr.msp.add_line(P(B / 2, -dr.paper(5)), P(B / 2, H + dr.paper(5)), dxfattribs={"layer": dr.L("CENTER")})
    bars = bars_for(result)
    dr.draw_bars(bars, ox, oy)
    for a, b in zip([0, tw, B - tw], [tw, B - tw, B]):
        dr.hdim(a + ox, b + ox, oy, 0, below=True)
    dr.hdim(ox, B + ox, oy, 1, below=True)
    dr.vdim(oy, tb + oy, ox, 0, left=True)
    dr.vdim(tb + oy, H + oy, ox, 0, left=True)
    dr.vdim(oy, H + oy, ox, 1, left=True)
    return bars, (ox, oy)


def vwall_embed_shown(g: dict) -> float:
    """직벽식 옹벽 H-PILE 근입부 표시 길이: 벽판 근입 + 여유, 노출 높이의 절반 이상."""
    return min(g["De"], max(g["panel_embed"] + 600.0, g["H"] * 0.5))


def pile_shown(h: dict, sec_h: float) -> float:
    """도면에 그릴 파일 길이: 긴 파일은 중간을 끊어(파단선) 단면 크기에 맞춘다. 치수 문자는 실제 길이."""
    return min(h["length"], max(sec_h * 0.6, 900.0))


def _helical_lines(h: dict, xs: list[float], y_top: float, shown: float | None = None) -> list:
    """헬리컬파일 축(2선) + 헬릭스 판 작도선. shown < 길이이면 중간 파단선으로 줄여 그린다."""
    out = []
    r = h["shaft_d"] / 2
    Ls = shown or h["length"]
    cut = Ls < h["length"] - 1e-6
    gm, gap = y_top - Ls * 0.62, 120.0
    for x in xs:
        for sx in (x - r, x + r):
            if cut:
                out.append(([(sx, y_top), (sx, gm + gap / 2)], "REBAR", False))
                out.append(([(sx, gm - gap / 2), (sx, y_top - Ls)], "REBAR", False))
            else:
                out.append(([(sx, y_top), (sx, y_top - Ls)], "REBAR", False))
        if cut:   # 파단선 (물결 대신 꺾은선)
            for yb in (gm + gap / 2, gm - gap / 2):
                out.append(([(x - r - 40, yb - 15), (x - r / 2, yb + 15), (x + r / 2, yb - 15), (x + r + 40, yb + 15)],
                            "HATCH", False))
        out.append(([(x - r, y_top - Ls), (x, y_top - Ls - 60), (x + r, y_top - Ls)], "REBAR", False))
        for i, dh in enumerate(h["helix"]):
            y = y_top - Ls + i * h["helix_spacing"] + 100
            if cut and y > gm - gap:      # 끊긴 구간 위로 올라가는 헬릭스는 생략 (실제는 선단부)
                continue
            out.append(([(x - dh / 2, y - 15), (x + dh / 2, y + 15)], "OUTLINE", False))
    return out


def drawing_spec(result: dict) -> dict:
    """형식별 작도 사양: 부가선, 치수 체인. (외곽·철근은 rebar.py 공용 데이터)"""
    g = result["geometry"]
    t = g["type"]
    lines, dims = [], []
    if t == "pcbox":
        B, H, tw, tb, tt, Hi = g["B"], g["H"], g["tw"], g["tb"], g["tt"], g["Hi"]
        hc = g.get("Hc", 0)
        if hc > 0:
            lines.append(([(-300, H + hc), (B + 300, H + hc)], "HATCH", False))
        lines.append(([(-300, 0), (B + 300, 0)], "HATCH", False))
        dims += [("h", [0, tw, B - tw, B], 0, 0, True), ("h", [0, B], 0, 1, True),
                 ("v", [0, tb, tb + Hi, H], 0, 0, True), ("v", [0, H], 0, 1, True)]
    elif t == "vwall":
        tp, De, H, pd = g["tp"], g["De"], g["H"], g["pile_d"]
        yc = De - vwall_embed_shown(g)        # 근입부는 파단선으로 줄여 그림 (치수 문자는 실제 길이)
        cut = yc > 1e-6
        if cut:
            lines.append(([(tp, yc), (tp, De + H), (tp + pd, De + H), (tp + pd, yc)], "OUTLINE", False))
            lines.append(([(tp - 60, yc - 20), (tp + pd / 3, yc + 25), (tp + 2 * pd / 3, yc - 25), (tp + pd + 60, yc + 20)],
                          "HATCH", False))
        else:
            lines.append(([(tp, 0), (tp + pd, 0), (tp + pd, De + H), (tp, De + H)], "OUTLINE", True))
        lines.append(([(-600, De), (0, De)], "HATCH", False))
        lines.append(([(tp + pd, De + H), (tp + pd + 600, De + H)], "HATCH", False))
        dims += [("v", [yc, De, De + H], 0, 0, True, {0: De} if cut else {}),
                 ("v", [yc, De + H], 0, 1, True, {0: De + H} if cut else {}),
                 ("h", [0, tp, tp + pd], De + H, 0, False)]
    elif t == "cpole":
        B, D, Ht, pb = g["B"], g["D"], g["H"], g["pole_b"]
        lines.append(([(-400, D), (B + 400, D)], "HATCH", False))
        lines.append(([(B / 2 - pb / 2, Ht), (B / 2 - pb / 2, Ht + 800)], "CENTER", False))
        lines.append(([(B / 2 + pb / 2, Ht), (B / 2 + pb / 2, Ht + 800)], "CENTER", False))
        for x in (B / 2 - pb / 2 - 60, B / 2 + pb / 2 + 60):
            lines.append(([(x, Ht + 80), (x, Ht - 700)], "REBAR", False))
        ys = [0, D, Ht]
        h = g.get("helical")
        texts = {}
        if h:
            xs = [h["edge"], B - h["edge"]]
            Ls = pile_shown(h, Ht)
            lines += _helical_lines(h, xs, 0, Ls)
            ys = [-Ls] + ys
            texts = {0: h["length"]}    # 줄여 그린 파일 — 치수 문자는 실제 길이
            dims.append(("h", [0, h["edge"], B - h["edge"], B], Ht, 0, False))
        dims += [("h", [0, B], Ht, 1, False), ("v", ys, 0, 0, True, texts), ("v", [0, Ht], 0, 1, True)]
    elif t == "cfwall":
        H, B, D, tw = g["H"], g["B"], g["D"], g["t"]
        kx, kt, kh = g["key_x"], g["key_t"], g["key_h"]
        cf_top, cf_end = cfwall_counterfort(g)
        lines.append(([cf_top, cf_end], "OUTLINE", False))          # 부벽 (단면 너머로 보이는 선)
        x0 = tw + g["cap_w"]
        n, hs = g["slope_n"], g["slope_h"]
        gl = [(tw, H), (x0, H)]
        x_end = B + 300
        if n > 0:
            xs = min(x0 + hs * n, x_end)
            gl.append((xs, H + (xs - x0) / n))
            if xs < x_end:
                gl.append((x_end, H + hs))
        else:
            gl.append((x_end, H))
        lines.append((gl, "HATCH", False))
        lines.append(([(-300, 0), (0, 0)], "HATCH", False))
        y_low = -kh if kh > 0 else 0
        xs = {0.0, tw, cf_end[0], B} | ({kx, kx + kt} if kh > 0 else set())
        bottom = sorted(x for x in xs if 0 <= x <= B)
        dims += [("h", bottom, y_low, 0, True), ("h", [0, B], y_low, 1, True),
                 ("h", [0, tw, x0], H, 0, False),
                 ("v", [y_low, 0, D, H] if kh > 0 else [0, D, H], 0, 0, True), ("v", [0, H], 0, 1, True),
                 ("v", [D, cf_top[1]], B, 0, False)]
    elif t == "walkway":
        bt, bh, Lc, tr, tt, z = g["back_t"], g["back_h"], g["Lc"], g["t_root"], g["t_tip"], g["anchor_z"]
        lines.append(([(0, -300), (-350, -300), (-350, bh + 300), (0, bh + 300)], "HATCH", False))
        y_top = bh - 80
        for y in (y_top, y_top - z):
            lines.append(([(-260, y), (bt - 20, y)], "REBAR", False))
        xr = bt + Lc - 60
        lines.append(([(xr, bh), (xr, bh + g["rail_height"]), (xr - 400, bh + g["rail_height"])], "OUTLINE", False))
        dims += [("h", [0, bt, bt + Lc], bh, 0, False), ("v", [bh - tt, bh], bt + Lc, 0, False),
                 ("v", [bh - tr, bh], bt + Lc, 1, False), ("v", [0, bh], 0, 0, True),
                 ("v", [y_top - z, y_top], 0, 1, True)]
    return {"lines": lines, "dims": dims}


def draw_generic(result: dict, dr: Drafter):
    g = result["geometry"]
    loops = section_loops(g)
    spec = drawing_spec(result)
    bars = bars_for(result)
    pts = [p for lp, _ in loops for p in lp] + [p for ln, _, _ in spec["lines"] for p in ln]
    xmin, xmax = min(p[0] for p in pts), max(p[0] for p in pts)
    ymax = max(p[1] for p in pts)
    sh = dr.r["sheet"]
    m = dr.paper(sh["margin"])
    ox = m + dr.paper(_top_band(dr) + 5 + dr.side_zone()) - xmin
    oy = dr.paper(sh["height"]) - m - dr.paper(_top_band(dr)) - ymax
    P = lambda x, y: (x + ox, y + oy)
    for lp, _ in loops:
        dr.poly([P(*p) for p in lp], "OUTLINE", closed=True)
    for ln, layer, closed in spec["lines"]:
        dr.poly([P(*p) for p in ln], layer, closed=closed)
    dr.draw_bars(bars, ox, oy)
    for kind, coords, ref, row, side, *rest in spec["dims"]:
        texts = rest[0] if rest else {}
        for i, (a, b) in enumerate(zip(coords, coords[1:])):
            if b - a > 1e-6:
                t = dr.real_text(texts[i]) if i in texts else None
                if kind == "h":
                    dr.hdim(a + ox, b + ox, ref + oy, row, below=side, text=t)
                else:
                    dr.vdim(a + oy, b + oy, ref + ox, row, left=side, text=t)
    return bars, (ox, oy)


def draw_platform(result: dict, dr: Drafter):
    bars, (ox, oy) = draw_lwall(result, dr)
    g = result["geometry"]
    h = g.get("helical")
    if h:
        Ls = pile_shown(h, g["H"])
        for ln, layer, closed in _helical_lines(h, [h["edge"], g["B"] - h["edge"]], 0, Ls):
            dr.poly([(x + ox, y + oy) for x, y in ln], layer, closed=closed)
        # 파일 길이 (단면 아래쪽이라 겹치지 않음) — 줄여 그려도 문자는 실제 길이
        dr.vdim(oy - Ls, oy, ox + g["B"], 0, left=False, text=dr.real_text(h["length"]))
    return bars, (ox, oy)


def _extent(g: dict) -> tuple[float, float]:
    w, h = g["B"], g.get("Htot", g["H"])
    hel = g.get("helical")
    if hel:
        h += pile_shown(hel, g["H"])
    if g["type"] == "pcbox":
        h += g.get("Hc", 0)
    if g["type"] == "vwall":
        h = g["H"] + vwall_embed_shown(g)
    if g["type"] == "walkway":
        w += 400
        h += g["rail_height"] + 600
    return w, h


DRAWERS = {"lwall": draw_lwall, "uflume": draw_uflume, "platform": draw_platform}


def generate_drawing(result: dict, path: str | Path, profile: Profile | None = None) -> dict:
    profile = profile or Profile()
    g = result["geometry"]
    kind = g["type"]
    # 축척: 지시사항으로 지정되면 고정 (단, 지시사항이 '도면 크기에 맞게 자동'이면 자동),
    # 아니면 단면 크기로 자동 선정 (치수/라벨 여유 포함) — 문자·치수 크기는 DIMSCALE로 같이 바뀐다
    if "scale" in profile.instructions and profile.instructions.get("scale_mode") != "auto":
        scale = None
    else:
        # 작도 영역에서 치수 줄 폭(첫 치수선 + 2줄)을 양쪽에서 뺀 크기 안에 단면이 들어가게
        dr0 = profile.rules["dim"]
        band = dr0["first_offset"] + 2 * dr0["row_spacing"]
        # 길이방향 철근 간격 줄(단면 아래)이 시트 폭(165mm)에 들어가는 최소 축척
        min_s = g["length"] / 165 if profile.rules.get("rebar", {}).get("length_dims", True) else 1.0
        zone = float(dr0.get("label_zone", 0) or 0)
        # 길이방향 철근 줄이 2줄을 넘으면 그만큼 단면 높이 여유를 줄인다 (아래쪽 제목과 겹침 방지)
        n_strip = len({(b["spacing"], b["count"], b["bar"]) for b in bars_for(result)
                       if b["kind"] == "main" and b.get("count", 0) >= 2 and b.get("strip") is not False})
        extra = max(n_strip - 2, 0) * dr0["row_spacing"]
        scale = pick_scale(*_extent(g), box=(max(80.0, 225.0 - 2 * (band + zone)),
                                             max(80.0, 195.0 - 2 * band - extra)),
                           free=bool(profile.rules.get("scale_free", True)),
                           step=int(profile.rules.get("scale_step", 1) or 1), min_scale=min_s)
    dr = Drafter(profile, scale)
    title = KIND_TITLE[kind]
    project = result["inputs"].get("project", "")
    dr.sheet(title, project)
    dr.fy = float(result["inputs"].get("fy", 400))
    loops = section_loops(g)
    # 철근 간격 체인을 구조물 바로 바깥 줄에 예약 → 형상 치수는 그 바깥 (사내 도면 배치)
    rplan = dr.rebar_dim_plan(bars_for(result), [lp for lp, _ in loops])
    dr.reserve_rebar_rows(rplan)
    bars, (ox, oy) = DRAWERS.get(kind, draw_generic)(result, dr)
    inp = result["inputs"]
    rb = result["rebar"]
    sh = dr.r["sheet"]
    m = dr.paper(sh["margin"])
    W = dr.paper(sh["width"])
    tx = W - m - dr.paper(150)
    # 철근 간격 치수(단면) → 길이방향 간격 줄 → 제목 → 원형 기호 라벨 (치수를 장애물로 보고 배치)
    rdims = dr.rebar_dims(bars, [lp for lp, _ in loops], ox, oy, plan=rplan)
    bx0, by0, bx1, by1 = dr.section_bbox()
    y_strip = min(by0, dr.extent.get("below", by0)) - dr.paper(dr.r["dim"]["row_spacing"] * 1.6)
    strip = dr.length_strip(bars, g["length"], bx0, y_strip, tx - dr.paper(30) - bx0)
    dr.strip_drawn = bool(strip)
    cx = (bx0 + bx1) / 2
    ty = dr.above(by1 - oy + dr.paper(14), oy) + oy
    th = dr.paper(dr.r["text"]["title_height"])
    dr.text("단 면 도", (cx, ty), dr.r["text"]["title_height"], align=TextEntityAlignment.BOTTOM_CENTER)
    dr.dim_boxes.append((cx - th * 3, ty - dr.paper(1), cx + th * 3, ty + th * 1.2))
    if strip:
        dr.dim_boxes.append((bx0, dr.extent["below"] - dr.paper(2), tx, y_strip + dr.paper(6)))
    area = (m + dr.paper(2), m + dr.paper(16), tx - dr.paper(4), dr.paper(sh["height"]) - m - dr.paper(2))
    labels = dr.label_bars(bars, loops, ox, oy, area)
    note_lines = [
        f"1. 콘크리트 설계기준강도 fck = {inp['fck']:.0f} MPa, 철근 항복강도 fy = {inp['fy']:.0f} MPa (SD{inp['fy']:.0f})",
        f"2. 피복두께: 흙에 접하는 면 {rb['cover_soil']:.0f} mm, 노출면 {rb['cover_exposed']:.0f} mm",
        f"3. 하중 타입: {'철도' if inp.get('load_type') == 'rail' else '도로'}"
        + (f", 상재하중 q = {inp['q']} kN/m²" if "q" in inp else ""),
        (f"4. 기초 선로방향 길이 L = {result['geometry']['length']:.0f} mm (1개소)"
         if result["geometry"].get("unit_mode") == "point"
         else f"4. PC 1개 길이 L = {result['geometry']['length']:.0f} mm"),
        "5. 치수 단위: mm",
        f"6. 구조계산 판정: {'O.K' if result['summary']['ok'] else 'N.G 항목 있음 — 계산서 확인'}",
        "7. HOLD — 예비 도면, 시공 사용 금지 (기술자 검토 전, 계산서 HOLD 시트 참조)",
    ]
    dr.notes(note_lines, tx, dr.paper(sh["height"]) - m - dr.paper(15))
    dr.schedule_table(bars, tx, dr.paper(sh["height"]) - m - dr.paper(75))
    dr.text(f"{title}  S=1:{dr.scale:.0f}", (m + dr.paper(10), m + dr.paper(8)),
            dr.r["text"]["title_height"])
    out = dr.save(path)
    return {"path": str(out), "bars": bars, "scale": dr.scale, "origin": (ox, oy),
            "dimstyle": dr.dimstyle, "rebar_dims": rdims, "length_strip": strip, "labels": labels,
            "leader_dim_crossings": getattr(dr, "leader_dim_crossings", 0),
            "dxf_check": getattr(dr, "dxf_check", None)}
