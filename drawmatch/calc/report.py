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
              "cpole": "전철주기초", "walkway": "안전점검로", "platform": "승강장기초", "cfwall": "2부벽식옹벽"}


def _header(ws, row: int, cols: list[str], widths: list[int]):
    for i, (c, w) in enumerate(zip(cols, widths), start=1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BOX
        ws.column_dimensions[cell.column_letter].width = w


def _hold_sheet(wb, gate: dict) -> None:
    """HOLD 사유 시트: 입력 HOLD / 미구현 검토 / 검증 필요 — 승인 차단."""
    ws = wb.create_sheet("HOLD")
    ws["A1"] = gate["stamp"]
    ws["A1"].font = Font(size=13, bold=True, color="C00000")
    ws["A2"] = "승인 출력 차단 — 아래 항목을 기술자가 확인·보완하기 전에는 시공에 사용할 수 없습니다."
    r = 4
    for title, items in (("입력 HOLD (미입력·미확인)", gate["input_hold"]), ("미구현 검토", gate["limitations"]),
                         ("검증 필요", gate["verify"])):
        ws.cell(row=r, column=1, value=title).font = Font(bold=True)
        r += 1
        for t in items or ["없음"]:
            ws.cell(row=r, column=1, value=f"· {t}")
            r += 1
        r += 1
    ws.column_dimensions["A"].width = 100


def write_calc_xlsx(result: dict, path: str | Path, author: str = "", revision: dict | None = None) -> Path:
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
    gate = result.get("gate")
    if gate:
        ws.cell(row=10, column=2, value="상태").font = Font(bold=True)
        c = ws.cell(row=10, column=3, value=gate["stamp"])
        c.font = Font(bold=True, color="C00000")
        _hold_sheet(wb, gate)
    if result.get("needs_input"):
        ws.cell(row=13, column=2, value="현장 확인 필요 입력값").font = Font(bold=True)
        for j, n in enumerate(result["needs_input"], start=14):
            c = ws.cell(row=j, column=2, value=n)
            c.fill = INPUT_FILL
    if revision and revision.get("revised"):
        ws["B4"] = f"수정본 — 자동 수정 {len(revision['changes'])}개 항목 (수정내역 시트 참조)"
        ws["B4"].font = Font(bold=True, color="0050A0")
        _revision_sheet(wb, revision)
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


def _revision_sheet(wb, rev: dict) -> None:
    """자동 수정 내역: 변경 항목(전→후), 수정 전·후 N.G, 단계 기록."""
    ws = wb.create_sheet("수정내역", 1)
    ws["A1"] = "자동 수정 내역 (3.안정 검토 → 4.단면 검토)"
    ws["A1"].font = Font(size=14, bold=True)
    ws["A2"] = f"N.G {rev['count_ng_before']}건 → {rev['count_ng_after']}건"
    r = 4
    _header(ws, r, ["변경 항목", "키", "수정 전", "수정 후", "단위", "확인"], [28, 16, 22, 22, 8, 28])
    for c in rev["changes"]:
        r += 1
        for ci, v in enumerate([c["label"], c["key"], c["before"], c["after"], c["unit"], c.get("check", "")], 1):
            cell = ws.cell(row=r, column=ci, value=v)
            cell.border = BOX
            if ci == 4:
                cell.fill = INPUT_FILL
    r += 2
    _header(ws, r, ["수정 전 N.G 항목", "구분", "계산값", "조건", "허용값", "수정 후"], [28, 16, 22, 22, 8, 28])
    after = {(x["section"], x["name"]) for x in rev["ng_after"]}
    for x in rev["ng_before"]:
        r += 1
        still = (x["section"], x["name"]) in after
        vals = [x["name"], x["section"], x["value"], x["op"], x["limit"], "N.G (미해결)" if still else "O.K"]
        for ci, v in enumerate(vals, 1):
            cell = ws.cell(row=r, column=ci, value=v)
            cell.border = BOX
            if ci == 6:
                cell.fill = NG_FILL if still else OK_FILL
    for u in rev.get("unresolved", []):
        r += 1
        ws.cell(row=r, column=1, value=f"미해결: {u['name']} — {u['reason']}").font = Font(color="C00000")
    r += 2
    _header(ws, r, ["단계", "구분", "항목", "전", "후", "남은 N.G"], [28, 16, 22, 22, 8, 28])
    for i, st in enumerate(rev["steps"], 1):
        r += 1
        for ci, v in enumerate([i, st["phase"], st["label"], st["before"], st["after"], st["ng_left"]], 1):
            ws.cell(row=r, column=ci, value=v).border = BOX
    r += 2
    ws.cell(row=r, column=1, value="※ " + rev["note"]).font = Font(italic=True, color="C00000")
