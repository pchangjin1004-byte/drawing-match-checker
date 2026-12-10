"""웹 대시보드 API (FastAPI). 실행: python -m drawmatch serve"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
from dataclasses import asdict
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse

from ..calc import CALCULATORS
from ..calc.common import LOAD_FACTORS, REBAR
from ..compliance import check_compliance
from ..importer import compare_reference, import_sources
from ..learn import build_profile, ocr_available, parse_instructions
from ..match import compare_drawings, visual_diff
from ..project import run_project
from ..quantity import DEFAULT_PRICES
from ..standards import COLOR_NAMES, DEFAULT_STANDARD, RULE_LABELS, Profile, flatten

WORK = Path(os.environ.get("DRAWMATCH_WORKSPACE", "workspace")).resolve()
PROJECTS = WORK / "projects"
UPLOADS = WORK / "uploads"
PROFILE_PATH = WORK / "profile.json"
STATIC = Path(__file__).parent / "static"
for d in (PROJECTS, UPLOADS):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="도면자동화 대시보드")

# 입력 항목 표시정보: (라벨, 단위, 그룹, 현장값 여부)
FIELD_META = {
    "project": ("공사명", "", "일반", False), "load_type": ("하중 타입", "", "일반", False),
    "H": ("전체 높이 H", "m", "형상", False), "t_top": ("벽체 상단 두께", "m", "형상", False),
    "t_bot": ("벽체 하단 두께", "m", "형상", False), "B": ("저판 폭 B", "m", "형상", False),
    "toe": ("앞굽 길이", "m", "형상", False), "D": ("저판 두께 D", "m", "형상", False),
    "W_in": ("내폭", "m", "형상", False), "Hw": ("내측 높이", "m", "형상", False),
    "tw": ("측벽 두께", "m", "형상", False), "tb": ("저판 두께", "m", "형상", False),
    "length": ("PC 1개 길이", "m", "형상", False),
    "fck": ("콘크리트 fck", "MPa", "재료", False), "fy": ("철근 fy", "MPa", "재료", False),
    "gamma_c": ("콘크리트 단위중량", "kN/m³", "재료", False),
    "gamma": ("흙 단위중량 γ", "kN/m³", "지반·하중", True), "gamma_sat": ("포화 단위중량", "kN/m³", "지반·하중", True),
    "phi": ("내부마찰각 φ", "°", "지반·하중", True), "c": ("점착력 c", "kPa", "지반·하중", True),
    "beta": ("배면 경사 β", "°", "지반·하중", False), "qa": ("허용지지력 qa", "kN/m²", "지반·하중", True),
    "mu": ("저판 마찰계수 μ", "", "지반·하중", True), "cb": ("저판 부착력 cb", "kPa", "지반·하중", True),
    "q": ("상재하중 q", "kN/m²", "지반·하중", True), "hw": ("지하수위 (저판 하면 위)", "m", "지반·하중", True),
    "kh": ("수평지진계수 kh", "", "지반·하중", True), "q_seismic_ratio": ("지진시 상재 비율", "", "지반·하중", False),
    "cover_soil": ("피복 (흙 접함)", "mm", "철근", False), "cover_exposed": ("피복 (노출)", "mm", "철근", False),
}
FIELD_META.update({
    # PC 박스
    "Wi": ("내폭", "m", "형상", False), "Hi": ("내공 높이", "m", "형상", False),
    "tt": ("상부 슬래브 두께", "m", "형상", False), "haunch": ("헌치", "m", "형상", False),
    "Hc": ("토피", "m", "지반·하중", True), "w_pave": ("포장/도상 하중", "kN/m²", "지반·하중", False),
    "P_live": ("활하중 (도로 후륜/철도 축중)", "kN", "지반·하중", True), "impact": ("충격계수", "", "지반·하중", True),
    "defl_limit": ("처짐 목표", "mm", "지반·하중", False),
    # 직벽식
    "De": ("H-PILE 근입깊이", "m", "형상", True), "tp": ("PC 벽판 두께", "m", "형상", False),
    "panel_embed": ("벽판 근입", "m", "형상", False), "spacing": ("H-PILE 간격", "m", "형상", False),
    "pile": ("H-PILE 규격", "", "형상", False), "fa_steel": ("강재 허용휨응력", "MPa", "재료", False),
    "N": ("지반 N값", "", "지반·하중", True), "disp_limit": ("허용 두부변위", "mm", "지반·하중", True),
    # 전철주 기초
    "M0": ("전철주 반력 모멘트 M0", "kN·m", "하중", True), "H0": ("전철주 반력 수평력 H0", "kN", "하중", True),
    "V0": ("전철주 연직력 V0", "kN", "하중", False), "pole_h": ("전주 높이", "m", "하중", False),
    "pole_b": ("전주 폭", "m", "하중", False), "wind": ("설계 풍압", "kN/m²", "하중", True),
    "L": ("기초 길이 L (선로방향)", "m", "형상", False), "top_proj": ("지표 위 돌출", "m", "형상", False),
    "passive_ratio": ("수동토압 감소계수", "", "지반·하중", False),
    # 점검로
    "Lc": ("캔틸레버 길이", "m", "형상", False), "t_root": ("고정단 두께", "m", "형상", False),
    "t_tip": ("끝단 두께", "m", "형상", False), "back_h": ("부착판 높이", "m", "형상", False),
    "back_t": ("부착판 두께", "m", "형상", False), "w_finish": ("마감/그레이팅", "kN/m²", "하중", False),
    "q_crowd": ("군집하중", "kN/m²", "하중", True), "rail_h": ("난간 수평하중", "kN/m", "하중", False),
    "rail_height": ("난간 높이", "m", "하중", False), "defl_ratio": ("처짐 한계 L/", "", "하중", False),
    "n_anchor": ("앵커 수 (PC 1개)", "본", "앵커", False), "anchor_z": ("앵커 상하 간격", "m", "앵커", False),
    "Ta": ("앵커 허용인장 (제품)", "kN", "앵커", True), "Va": ("앵커 허용전단 (제품)", "kN", "앵커", True),
    # 승강장
    "platform_type": ("승강장 형식", "", "일반", False),
    # 헬리컬파일
    "use_helical": ("헬리컬파일 보강", "", "헬리컬파일", False), "hp_count": ("말뚝 수 (1개소)", "본", "헬리컬파일", False),
    "hp_per_row": ("열별 본수 (PC 1개, 2열)", "본", "헬리컬파일", False), "hp_edge": ("끝단~말뚝 중심", "m", "헬리컬파일", False),
    "hp_shaft_d": ("강관 외경", "mm", "헬리컬파일", False), "hp_shaft_t": ("강관 두께", "mm", "헬리컬파일", False),
    "hp_fy": ("강관 fy", "MPa", "헬리컬파일", False), "hp_helix": ("헬릭스 직경 (아래부터, 쉼표)", "mm", "헬리컬파일", False),
    "hp_helix_spacing": ("헬릭스 간격", "m", "헬리컬파일", False), "hp_length": ("근입 길이", "m", "헬리컬파일", False),
    "hp_head_depth": ("말뚝 두부 깊이", "m", "헬리컬파일", False), "hp_disp_limit": ("허용 수평변위", "mm", "헬리컬파일", False),
    "hp_gwl_depth": ("지하수위 깊이 (0=없음)", "m", "헬리컬파일", True),
})
for k in ("stem", "heel", "toe", "dist", "wall", "slab", "slab_top", "out", "in", "panel", "main"):
    name = {"stem": "벽체 주철근", "heel": "뒷굽 주철근", "toe": "앞굽 철근", "dist": "배력철근",
            "wall": "측벽 주철근", "slab": "저판 하면", "slab_top": "저판 상면", "out": "외측(우각부) 주철근",
            "in": "내측(중앙) 주철근", "panel": "벽판 수평 주철근", "main": "주철근"}[k]
    FIELD_META[f"{k}_bar"] = (f"{name} 규격", "", "철근", False)
    FIELD_META[f"{k}_spacing"] = (f"{name} 간격", "mm", "철근", False)


def _profile() -> Profile:
    return Profile.load(PROFILE_PATH)


def _profile_view(p: Profile) -> dict:
    rows = []
    for k, v in flatten(p.rules).items():
        if k == "layers":
            continue
        if k.startswith("color.") and isinstance(v, int):
            v = f"{v} ({COLOR_NAMES.get(v, '')})"
        rows.append({"key": k, "label": RULE_LABELS.get(k, k), "value": v, "source": p.source_of(k)})
    return {"rules": p.rules, "rows": rows, "meta": p.meta, "raw": p.to_dict()}


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\-가-힣]", "_", Path(name).name)


async def _save_upload(f: UploadFile, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / _safe(f.filename or "upload")
    with dst.open("wb") as out:
        shutil.copyfileobj(f.file, out)
    return dst


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text("utf-8")


@app.get("/api/meta")
def meta():
    calcs = {}
    for k, (Inp, _) in CALCULATORS.items():
        d = asdict(Inp())
        d.pop("confirmed", None)
        from ..calc.calc_meta import site_keys
        calcs[k] = {"defaults": d, "site_keys": site_keys(k)}
    from ..calc.calc_meta import CHOICES, KIND_NAMES
    return {"calculators": calcs, "fields": FIELD_META, "load_factors": LOAD_FACTORS,
            "choices": CHOICES, "kinds": KIND_NAMES,
            "rebars": list(REBAR), "prices": DEFAULT_PRICES, "ocr": ocr_available(),
            "standard": DEFAULT_STANDARD}


@app.post("/api/run")
def api_run(payload: dict = Body(...)):
    kind = payload.get("kind", "lwall")
    if kind not in CALCULATORS:
        raise HTTPException(400, "알 수 없는 구조물 형식")
    pid = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    try:
        s = run_project(kind, payload.get("params", {}), PROJECTS / pid, _profile(),
                        float(payload.get("total_length", 20)), payload.get("prices"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except (ArithmeticError, np.linalg.LinAlgError, TypeError) as e:
        raise HTTPException(400, f"입력값으로 계산할 수 없습니다 ({type(e).__name__}: {e}) — 입력값을 확인하세요")
    s["id"] = pid
    ref = payload.get("reference")
    if ref:
        s["reference"] = compare_reference(s, ref)
        (PROJECTS / pid / "project.json").write_text(json.dumps(s, ensure_ascii=False, indent=1, default=str), "utf-8")
    return s


@app.post("/api/import")
async def api_import(files: list[UploadFile] = File(default=[]), text: str = Form(""), kind: str = Form("auto"),
                     fallback: str = Form("lwall")):
    """기존 구조계산서·내역서(엑셀·PDF·Word·이미지) 또는 붙여넣은 글에서 입력값·결과값 인식."""
    folder = UPLOADS / dt.datetime.now().strftime("import-%Y%m%d-%H%M%S-%f")
    paths = [await _save_upload(f, folder) for f in files if f.filename]
    try:
        # PDF·OCR은 오래 걸릴 수 있어 별도 스레드에서 — 그동안 다른 요청(화면)이 멈추지 않게
        return await run_in_threadpool(import_sources, paths, text, kind, fallback)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # 손상 파일 등
        raise HTTPException(400, f"불러오기 실패 ({type(e).__name__}): {e}")


@app.get("/api/projects")
def projects():
    out = []
    for d in sorted(PROJECTS.iterdir(), reverse=True)[:30]:
        f = d / "project.json"
        if not f.exists():
            continue
        s = json.loads(f.read_text("utf-8"))
        out.append({"id": d.name, "created": s["created"], "label": s["label"], "load_type": s["load_type"],
                    "project": s["calc"]["inputs"].get("project"), "ok": s["calc"]["summary"]["ok"],
                    "count_ng": s["calc"]["summary"]["count_ng"], "count": s["calc"]["summary"]["count"],
                    "compliance": s["compliance"]["rate"], "match": s["match"]["rate"],
                    "total": s["quantities"]["total"]})
    return out


@app.get("/api/projects/{pid}")
def project(pid: str):
    f = PROJECTS / _safe(pid) / "project.json"
    if not f.exists():
        raise HTTPException(404)
    s = json.loads(f.read_text("utf-8"))
    s["id"] = pid
    return s


@app.get("/files/{folder}/{pid}/{name}")
def files(folder: str, pid: str, name: str):
    base = {"projects": PROJECTS, "uploads": UPLOADS}.get(folder)
    if base is None:
        raise HTTPException(404)
    f = (base / _safe(pid) / _safe(name)).resolve()
    if not str(f).startswith(str(base)) or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, filename=f.name)


@app.get("/api/profile")
def get_profile():
    return _profile_view(_profile())


@app.put("/api/profile")
def put_profile(payload: dict = Body(...)):
    p = Profile.from_dict(payload)
    p.save(PROFILE_PATH)
    return _profile_view(p)


@app.post("/api/profile/reset")
def reset_profile():
    Profile().save(PROFILE_PATH)
    return _profile_view(Profile())


@app.post("/api/instructions/parse")
def api_parse(payload: dict = Body(...)):
    return parse_instructions(payload.get("text", ""))


@app.post("/api/learn")
async def api_learn(files: list[UploadFile] = File(default=[]), instructions: str = Form("")):
    folder = UPLOADS / dt.datetime.now().strftime("learn-%Y%m%d-%H%M%S")
    paths = [await _save_upload(f, folder) for f in files if f.filename]
    try:
        prof, rep = build_profile(paths, instructions, _profile())
    except Exception as e:  # 손상 파일 등
        raise HTTPException(400, f"학습 실패: {e}")
    prof.save(PROFILE_PATH)
    return {"report": rep, "profile": _profile_view(prof)}


@app.post("/api/compare")
async def api_compare(a: UploadFile = File(...), b: UploadFile = File(...)):
    sid = dt.datetime.now().strftime("cmp-%Y%m%d-%H%M%S-%f")
    folder = UPLOADS / sid
    pa, pb = await _save_upload(a, folder / "a"), await _save_upload(b, folder / "b")
    try:
        r = compare_drawings(pa, pb)
        v = visual_diff(pa, pb, folder / "diff.png")
    except Exception as e:
        raise HTTPException(400, f"비교 실패: {e}")
    r["visual"] = v | {"url": f"/files/uploads/{sid}/diff.png"}
    return r


@app.post("/api/check-standard")
async def api_check(file: UploadFile = File(...)):
    folder = UPLOADS / dt.datetime.now().strftime("chk-%Y%m%d-%H%M%S-%f")
    p = await _save_upload(file, folder)
    if p.suffix.lower() != ".dxf":
        raise HTTPException(400, "표준 적용률 검사는 DXF만 지원합니다")
    return check_compliance(p, _profile())
