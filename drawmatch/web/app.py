"""웹 대시보드 API (FastAPI). 실행: python -m drawmatch serve"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
from dataclasses import asdict
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from ..calc import CALCULATORS
from ..calc.common import LOAD_FACTORS, REBAR
from ..compliance import check_compliance
from ..learn import build_profile, ocr_available, parse_instructions
from ..match import compare_drawings, visual_diff
from ..project import run_project
from ..quantity import DEFAULT_PRICES
from ..standards import DEFAULT_STANDARD, RULE_LABELS, Profile, flatten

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
for k in ("stem", "heel", "toe", "dist", "wall", "slab", "slab_top"):
    name = {"stem": "벽체 주철근", "heel": "뒷굽 주철근", "toe": "앞굽 철근", "dist": "배력철근",
            "wall": "측벽 주철근", "slab": "저판 하면", "slab_top": "저판 상면"}[k]
    FIELD_META[f"{k}_bar"] = (f"{name} 규격", "", "철근", False)
    FIELD_META[f"{k}_spacing"] = (f"{name} 간격", "mm", "철근", False)


def _profile() -> Profile:
    return Profile.load(PROFILE_PATH)


def _profile_view(p: Profile) -> dict:
    rows = []
    for k, v in flatten(p.rules).items():
        if k == "layers":
            continue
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
        calcs[k] = {"defaults": d, "site_keys": [f for f in d if FIELD_META.get(f, ("", "", "", False))[3]]}
    return {"calculators": calcs, "fields": FIELD_META, "load_factors": LOAD_FACTORS,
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
    s["id"] = pid
    return s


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
