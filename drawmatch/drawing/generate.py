"""구조계산 결과 + 작도 프로파일 → DXF 일반도 (R2010, 1:1 mm).

치수 규칙은 프로파일(지시사항 > 학습 > 기본표준)의 dim.* 값을 DIMSCALE(=축척)과 함께 하나의
치수 스타일로 정의하고 모든 치수가 그 스타일을 쓴다.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from ..standards import Profile
from .rebar import bars_for, section_outline

KIND_TITLE = {"lwall": "L형 옹벽 일반도", "uflume": "U형 수로 일반도"}


STANDARD_SCALES = [10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 150, 200]


def auto_scale(width_mm: float, height_mm: float, box=(230.0, 170.0)) -> int:
    """단면이 시트 작도영역(box, 출력 mm)에 들어가는 가장 큰 표시배율의 표준 축척."""
    for s in STANDARD_SCALES:
        if width_mm / s <= box[0] and height_mm / s <= box[1]:
            return s
    return STANDARD_SCALES[-1]


class Drafter:
    def __init__(self, profile: Profile | None = None, scale: float | None = None):
        self.profile = profile or Profile()
        self.r = self.profile.rules
        self.scale = float(scale or self.r["scale"])
        self.doc = ezdxf.new("R2010", setup=True)
        self.doc.units = ezdxf.units.MM
        self.msp = self.doc.modelspace()
        self.doc.header["$DIMSCALE"] = self.scale
        self.doc.header["$LTSCALE"] = self.scale * 0.5
        self._setup_layers()
        self._setup_styles()

    # ------------------------------------------------------------ setup
    def _setup_layers(self):
        for name, a in self.r["layers"].items():
            if name in self.doc.layers:
                continue
            attrs = {"color": a.get("color", 7), "lineweight": a.get("lineweight", 25)}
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
        ds.dxf.dimclrd = 3
        ds.dxf.dimclre = 3
        ds.dxf.dimclrt = 3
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
        return self.msp.add_lwpolyline(clean, close=closed, dxfattribs={"layer": self.L(layer)})

    def text(self, s, pos, h_mm, layer="TEXT", align=TextEntityAlignment.BOTTOM_LEFT, rot=0.0):
        t = self.msp.add_text(s, height=self.paper(h_mm), rotation=rot,
                              dxfattribs={"layer": self.L(layer), "style": self.r["text"]["style_name"]})
        t.set_placement(pos, align=align)
        return t

    def hdim(self, x1, x2, y_ref, row, below=True):
        d = self.r["dim"]
        off = self.paper(d["first_offset"] + row * d["row_spacing"])
        base_y = y_ref - off if below else y_ref + off
        dim = self.msp.add_linear_dim(base=(x1, base_y), p1=(x1, y_ref), p2=(x2, y_ref), angle=0,
                                      dimstyle=self.dimstyle, dxfattribs={"layer": self.L("DIM")})
        dim.render()

    def vdim(self, y1, y2, x_ref, row, left=True):
        d = self.r["dim"]
        off = self.paper(d["first_offset"] + row * d["row_spacing"])
        base_x = x_ref - off if left else x_ref + off
        dim = self.msp.add_linear_dim(base=(base_x, y1), p1=(x_ref, y1), p2=(x_ref, y2), angle=90,
                                      dimstyle=self.dimstyle, dxfattribs={"layer": self.L("DIM")})
        dim.render()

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
                    self.msp.add_circle((x + ox, y + oy), rr, dxfattribs={"layer": self.L("REBAR")})
                    hatch = self.msp.add_hatch(color=1, dxfattribs={"layer": self.L("REBAR")})
                    hatch.paths.add_edge_path().add_arc((x + ox, y + oy), rr, 0, 360)

    def bar_label(self, b, anchor, target, ox=0.0, oy=0.0):
        """인출선 + '기호 직경@간격' 라벨."""
        ax, ay = anchor[0] + ox, anchor[1] + oy
        tx, ty = target[0] + ox, target[1] + oy
        self.msp.add_line((ax, ay), (tx, ty), dxfattribs={"layer": self.L("TEXT")})
        label = f"{b['mark']} {b['bar']}@{b['spacing']:.0f}"
        self.msp.add_line((tx, ty), (tx + self.paper(22), ty), dxfattribs={"layer": self.L("TEXT")})
        self.text(label, (tx + self.paper(0.5), ty + self.paper(0.6)), self.r["text"]["note_height"])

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
            rows.append([b["mark"], b["bar"], f"{b['length']:.0f}", f"{b['count']}", f"{b['total_m']:.2f}",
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
        return path


# ---------------------------------------------------------------- 형식별 작도
def _place(dr: Drafter, w: float, h: float):
    """시트 왼쪽 위 영역에 단면 배치 원점."""
    sh = dr.r["sheet"]
    m = dr.paper(sh["margin"])
    return m + dr.paper(45), dr.paper(sh["height"]) - m - dr.paper(30) - h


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
    # 철근 라벨
    main = {b["mark"]: b for b in bars if b["kind"] == "main"}
    lab_x = B + dr.paper(25)
    w1 = main["W1"]
    dr.bar_label(w1, (w1["points"][0][0], H * 0.7), (lab_x, H * 0.85), ox, oy)
    f1 = main["F1"]
    dr.bar_label(f1, (B * 0.8, f1["points"][1][1]), (lab_x, D + dr.paper(18)), ox, oy)
    f2 = main["F2"]
    dr.bar_label(f2, (B * 0.6, f2["points"][1][1]), (lab_x, -dr.paper(12)), ox, oy)
    w2 = main["W2"]
    dr.bar_label(w2, (w2["points"][0][0] - (t2 - t1) * 0.4, H * 0.6), (-dr.paper(40), H * 0.75), ox, oy)
    dr.text("단 면 도", P(B / 2, H + dr.paper(18)), dr.r["text"]["title_height"],
            align=TextEntityAlignment.BOTTOM_CENTER)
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
    main = {b["mark"]: b for b in bars if b["kind"] == "main"}
    lab_x = B + dr.paper(25)
    u1, u2 = main["U1"], main["U2"]
    dr.bar_label(u1, (u1["points"][-1][0], H * 0.6), (lab_x, H * 0.8), ox, oy)
    dr.bar_label(u2, (B / 2, u2["points"][1][1]), (lab_x, H * 0.35), ox, oy)
    dr.text("단 면 도", P(B / 2, H + dr.paper(18)), dr.r["text"]["title_height"],
            align=TextEntityAlignment.BOTTOM_CENTER)
    return bars, (ox, oy)


def generate_drawing(result: dict, path: str | Path, profile: Profile | None = None) -> dict:
    profile = profile or Profile()
    g = result["geometry"]
    kind = g["type"]
    # 축척: 지시사항으로 지정되면 고정, 아니면 단면 크기로 자동 선정 (치수/라벨 여유 포함)
    if "scale" in profile.instructions:
        scale = None
    else:
        scale = auto_scale(g["B"] + 0.0, g["H"] + 0.0, box=(150.0, 150.0))
    dr = Drafter(profile, scale)
    title = KIND_TITLE[kind]
    project = result["inputs"].get("project", "")
    dr.sheet(title, project)
    bars, (ox, oy) = (draw_lwall if kind == "lwall" else draw_uflume)(result, dr)
    inp = result["inputs"]
    rb = result["rebar"]
    sh = dr.r["sheet"]
    m = dr.paper(sh["margin"])
    note_lines = [
        f"1. 콘크리트 설계기준강도 fck = {inp['fck']:.0f} MPa, 철근 항복강도 fy = {inp['fy']:.0f} MPa (SD{inp['fy']:.0f})",
        f"2. 피복두께: 흙에 접하는 면 {rb['cover_soil']:.0f} mm, 노출면 {rb['cover_exposed']:.0f} mm",
        f"3. 하중 타입: {'철도' if inp.get('load_type') == 'rail' else '도로'}, 상재하중 q = {inp.get('q', 0)} kN/m²",
        f"4. PC 1개 길이 L = {result['geometry']['length']:.0f} mm",
        "5. 치수 단위: mm",
        f"6. 구조계산 판정: {'O.K' if result['summary']['ok'] else 'N.G 항목 있음 — 계산서 확인'}",
    ]
    W = dr.paper(sh["width"])
    tx = W - m - dr.paper(150)
    dr.notes(note_lines, tx, dr.paper(sh["height"]) - m - dr.paper(15))
    dr.schedule_table(bars, tx, dr.paper(sh["height"]) - m - dr.paper(75))
    dr.text(f"{title}  S=1:{dr.scale:.0f}", (m + dr.paper(10), m + dr.paper(8)),
            dr.r["text"]["title_height"])
    out = dr.save(path)
    return {"path": str(out), "bars": bars, "scale": dr.scale, "origin": (ox, oy),
            "dimstyle": dr.dimstyle}
