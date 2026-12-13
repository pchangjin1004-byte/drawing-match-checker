"""수량 산출 · 내역서 자동화.

수량은 도면과 같은 단면/철근 데이터(drawing.rebar)에서 계산하므로 도면-내역 불일치가 생기지 않는다.
단가는 예시값이며 반드시 현장 단가(물가정보/표준품셈)로 교체해야 한다.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from .drawing.rebar import bars_for, section_area, section_loops

# 예시 단가 (원) — 사용자 입력으로 덮어쓴다
DEFAULT_PRICES = {
    "concrete": {"name": "레미콘(PC 제작)", "unit": "m³", "price": 95000},
    "rebar": {"name": "철근 가공·조립", "unit": "ton", "price": 1150000},
    "form": {"name": "거푸집(PC 몰드 전용)", "unit": "m²", "price": 18000},
    "lean": {"name": "버림콘크리트 (t=100)", "unit": "m³", "price": 110000},
    "transport": {"name": "PC 운반", "unit": "개", "price": 85000},
    "install": {"name": "PC 설치 (크레인)", "unit": "개", "price": 120000},
    "hpile": {"name": "H-PILE 자재·항타", "unit": "ton", "price": 1450000},
    "helical": {"name": "헬리컬파일 자재·시공", "unit": "본", "price": 280000},
    "anchor": {"name": "앵커볼트 천공·설치", "unit": "본", "price": 25000},
    "railing": {"name": "난간 (제작·설치)", "unit": "m", "price": 95000},
}
REBAR_LOSS = 0.03  # 철근 할증 3%


def compute_quantities(result: dict, total_length_m: float, prices: dict | None = None,
                       rebar_loss: float = REBAR_LOSS) -> dict:
    prices = {k: dict(v) for k, v in DEFAULT_PRICES.items()} | {
        k: dict(DEFAULT_PRICES.get(k, {}), **v) for k, v in (prices or {}).items()}
    g = result["geometry"]
    seg_L = g["length"] / 1000
    point = g.get("unit_mode") == "point"
    if point:  # 전철주 기초 등 개소 단위: total_length_m 을 개소 수로 해석
        n_pc = max(int(round(total_length_m)), 1)
    else:
        n_pc = max(math.ceil(total_length_m / seg_L - 1e-9), 1)
    loops = section_loops(g)
    area = section_area(g) / 1e6  # m²
    perim = 0.0
    for lp, hole in loops:
        ring = lp + lp[:1]
        perim += sum(math.dist(a, b) for a, b in zip(ring, ring[1:])) / 1000
    bottom = g["B"] / 1000 if g["type"] not in ("vwall", "walkway") else 0.0
    conc_pc = area * seg_L + g.get("extra_concrete_m3", 0.0)     # 단면에 없는 부재 (부벽 등)
    form_pc = (perim - bottom) * seg_L + 2 * area + g.get("extra_form_m2", 0.0)
    bars = bars_for(result)
    rebar_pc = sum(b["total_kg"] for b in bars)
    by_dia = defaultdict(float)
    for b in bars:
        by_dia[b["bar"]] += b["total_kg"]
    lean_w = {"vwall": 0.0, "walkway": 0.0}.get(g["type"], bottom + 0.2)
    lean = lean_w * 0.1 * n_pc * seg_L
    unit = "개소" if point else "개"
    basis = [
        ("단면적", f"{area:.4f} m²", "단면 외곽 좌표 면적 (도면과 동일 데이터)"),
        ("PC 1개 길이", f"{seg_L:.3f} m", ""),
        ("시공 연장" if not point else "시공 개소", f"{total_length_m:.2f} m" if not point else f"{n_pc} 개소", ""),
        ("PC 개수", f"{n_pc} {unit}", "개소 수" if point else f"올림(연장/1개 길이) = ceil({total_length_m}/{seg_L})"),
        ("콘크리트 (1개)", f"{conc_pc:.4f} m³", "단면적 × 길이" + (
            f" + 부벽 {g['extra_concrete_m3']:.4f} m³" if g.get("extra_concrete_m3") else "")),
        ("거푸집 (1개)", f"{form_pc:.4f} m²", "(둘레-저면) × 길이 + 양 단면"),
        ("철근 (1개)", f"{rebar_pc:.2f} kg", "철근상세표 합계 (도면 표와 동일)"),
        ("철근 할증", f"{rebar_loss*100:.1f} %", ""),
        ("버림콘크리트", f"{lean:.4f} m³", "(B+0.2) × 0.1 × 연장"),
    ] + [(f"{e['name']}", f"{e['per_unit']:.3f} {e['unit']}", e.get("note", "")) for e in result.get("extras", [])]
    rows = [
        ("concrete", conc_pc * n_pc),
        ("rebar", rebar_pc * n_pc * (1 + rebar_loss) / 1000),
        ("form", form_pc * n_pc),
        ("lean", lean),
        ("transport", n_pc),
        ("install", n_pc),
    ]
    if lean <= 0:
        rows = [r for r in rows if r[0] != "lean"]
    for e in result.get("extras", []):
        rows.append((e["key"], e["per_unit"] * n_pc, e["name"]))
    items = []
    for key, qty, *label in rows:
        p = prices[key]
        name = label[0] if label else p["name"]
        items.append({"key": key, "name": name, "unit": p["unit"], "qty": round(qty, 3),
                      "price": p["price"], "amount": round(qty, 3) * p["price"]})
    return {
        "n_pc": n_pc, "unit": unit, "segment_length_m": seg_L, "total_length_m": total_length_m,
        "area_m2": area, "per_pc": {"concrete_m3": conc_pc, "form_m2": form_pc, "rebar_kg": rebar_pc},
        "rebar_by_dia_kg_per_pc": dict(by_dia), "bars": [
            {k: v for k, v in b.items() if k not in ("points", "dots")} for b in bars],
        "items": items, "total": sum(i["amount"] for i in items), "basis": basis,
        "price_note": "단가는 예시값입니다. 현장 단가로 교체하세요.",
    }


THIN = Side(style="thin", color="999999")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="1F3A5F")
INPUT = PatternFill("solid", fgColor="FFF2CC")


def write_boq_xlsx(q: dict, path: str | Path, title: str = "") -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "내역서"
    ws["A1"] = title or "공사 내역서"
    ws["A1"].font = Font(size=16, bold=True)
    ws["A2"] = q["price_note"]
    ws["A2"].font = Font(italic=True, color="C00000")
    heads = ["No", "공종", "단위", "수량", "단가(원)", "금액(원)"]
    widths = [6, 30, 8, 14, 16, 18]
    for i, (h, w) in enumerate(zip(heads, widths), 1):
        c = ws.cell(row=4, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD
        c.border = BOX
        c.alignment = Alignment(horizontal="center")
        ws.column_dimensions[c.column_letter].width = w
    r = 4
    for n, it in enumerate(q["items"], 1):
        r += 1
        ws.cell(row=r, column=1, value=n)
        ws.cell(row=r, column=2, value=it["name"])
        ws.cell(row=r, column=3, value=it["unit"])
        ws.cell(row=r, column=4, value=it["qty"]).number_format = "#,##0.000"
        pc = ws.cell(row=r, column=5, value=it["price"])
        pc.fill = INPUT
        pc.number_format = "#,##0"
        ws.cell(row=r, column=6, value=f"=ROUND(D{r}*E{r},0)").number_format = "#,##0"
        for ci in range(1, 7):
            ws.cell(row=r, column=ci).border = BOX
    r += 1
    ws.cell(row=r, column=2, value="합 계").font = Font(bold=True)
    tot = ws.cell(row=r, column=6, value=f"=SUM(F5:F{r-1})")
    tot.number_format = "#,##0"
    tot.font = Font(bold=True)
    for ci in range(1, 7):
        ws.cell(row=r, column=ci).border = BOX

    wb2 = wb.create_sheet("수량산출근거")
    for i, (h, w) in enumerate(zip(["항목", "값", "산식/근거"], [20, 18, 50]), 1):
        c = wb2.cell(row=1, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD
        wb2.column_dimensions[c.column_letter].width = w
    for i, row in enumerate(q["basis"], 2):
        for j, v in enumerate(row, 1):
            wb2.cell(row=i, column=j, value=v).border = BOX

    ws3 = wb.create_sheet("철근상세표")
    hs = ["기호", "설명", "규격", "길이(mm)", "수량(본)", "총길이(m)", "단위중량(kg/m)", "중량(kg)"]
    for i, h in enumerate(hs, 1):
        c = ws3.cell(row=1, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD
        ws3.column_dimensions[c.column_letter].width = 14
    for i, b in enumerate(q["bars"], 2):
        vals = [b["mark"], b["desc"], b["bar"], round(b["length"]), b["count"], None, b["unit_kg"], None]
        for j, v in enumerate(vals, 1):
            ws3.cell(row=i, column=j, value=v).border = BOX
        ws3.cell(row=i, column=6, value=f"=D{i}*E{i}/1000").border = BOX
        ws3.cell(row=i, column=8, value=f"=ROUND(F{i}*G{i},2)").border = BOX
    last = len(q["bars"]) + 1
    ws3.cell(row=last + 1, column=1, value="합계 (PC 1개)").font = Font(bold=True)
    ws3.cell(row=last + 1, column=8, value=f"=SUM(H2:H{last})").font = Font(bold=True)
    path = Path(path)
    wb.save(path)
    return path
