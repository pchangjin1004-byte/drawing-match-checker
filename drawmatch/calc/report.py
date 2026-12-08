"""구조계산서 엑셀 출력 (표지 / 1~4항 / 요약)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

THIN = Side(style="thin", color="999999")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="1F3A5F")
OK_FILL = PatternFill("solid", fgColor="C6EFCE")
NG_FILL = PatternFill("solid", fgColor="FFC7CE")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
KIND_LABEL = {"lwall": "L형옹벽", "uflume": "U형수로", "pcbox": "PC박스", "vwall": "직벽식옹벽",
              "cpole": "전철주기초", "walkway": "안전점검로", "platform": "승강장기초"}


def _header(ws, row: int, cols: list[str], widths: list[int]):
    for i, (c, w) in enumerate(zip(cols, widths), start=1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BOX
        ws.column_dimensions[cell.column_letter].width = w


def write_calc_xlsx(result: dict, path: str | Path, author: str = "") -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "표지"
    ws["B3"] = result["title"]
    ws["B3"].font = Font(size=18, bold=True)
    lt = result["inputs"].get("load_type", "road")
    rows = [("구조물 형식", KIND_LABEL.get(result["kind"], result["kind"])),
            ("하중 타입", "철도" if lt == "rail" else "도로"),
            ("작성일", dt.date.today().isoformat()), ("작성자", author or "-"),
            ("종합 판정", "O.K" if result["summary"]["ok"] else f"N.G ({result['summary']['count_ng']}건)")]
    for i, (k, v) in enumerate(rows, start=5):
        ws.cell(row=i, column=2, value=k).font = Font(bold=True)
        ws.cell(row=i, column=3, value=v)
    ws.cell(row=11, column=2, value="※ 본 계산은 참고용 검토이며 최종 책임은 설계자 확인이 필요합니다.").font = Font(italic=True, color="C00000")
    if result.get("needs_input"):
        ws.cell(row=13, column=2, value="현장 확인 필요 입력값").font = Font(bold=True)
        for j, n in enumerate(result["needs_input"], start=14):
            c = ws.cell(row=j, column=2, value=n)
            c.fill = INPUT_FILL
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 40

    # 입력
    wi = wb.create_sheet("입력")
    _header(wi, 1, ["항목", "값"], [24, 24])
    for i, (k, v) in enumerate(result["inputs"].items(), start=2):
        wi.cell(row=i, column=1, value=k).border = BOX
        c = wi.cell(row=i, column=2, value=str(v) if isinstance(v, list) else v)
        c.fill = INPUT_FILL
        c.border = BOX

    for sec in result["sections"]:
        wsx = wb.create_sheet(f"{sec['no']}.{sec['title']}"[:31])
        r = 1
        if sec["items"]:
            _header(wsx, r, ["항목", "값", "단위", "산식", "기준"], [40, 18, 12, 50, 18])
            for it in sec["items"]:
                r += 1
                for ci, v in enumerate([it["name"], it["value"], it["unit"], it["formula"], it["ref"]], 1):
                    cell = wsx.cell(row=r, column=ci, value=v)
                    cell.border = BOX
            r += 2
        if sec["checks"]:
            _header(wsx, r, ["검토 항목", "계산값", "조건", "허용값", "단위", "판정", "산식", "기준"],
                    [40, 14, 8, 14, 10, 8, 50, 18])
            for c in sec["checks"]:
                r += 1
                vals = [c["name"], c["value"], c["op"], c["limit"], c["unit"],
                        "O.K" if c["ok"] else "N.G", c["formula"], c["ref"]]
                for ci, v in enumerate(vals, 1):
                    cell = wsx.cell(row=r, column=ci, value=v)
                    cell.border = BOX
                    if ci == 6:
                        cell.fill = OK_FILL if c["ok"] else NG_FILL
                        cell.font = Font(bold=True)
                        cell.alignment = Alignment(horizontal="center")

    wsum = wb.create_sheet("요약")
    _header(wsum, 1, ["구분", "검토 항목", "계산값", "조건", "허용값", "판정"], [14, 44, 14, 8, 14, 8])
    checks = [(s["title"], c) for s in result["sections"] for c in s["checks"]]
    checks.sort(key=lambda x: x[1]["ok"])  # N.G 우선
    for i, (t, c) in enumerate(checks, start=2):
        for ci, v in enumerate([t, c["name"], c["value"], c["op"], c["limit"], "O.K" if c["ok"] else "N.G"], 1):
            cell = wsum.cell(row=i, column=ci, value=v)
            cell.border = BOX
            if ci == 6:
                cell.fill = OK_FILL if c["ok"] else NG_FILL
    wb.move_sheet("요약", offset=-(len(wb.sheetnames) - 2))
    path = Path(path)
    wb.save(path)
    return path
