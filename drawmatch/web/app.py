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
from fastapi.responses import FileResponse, HTMLResponse

from ..calc import CALCULATORS
from ..calc.calc_meta import FIELD_META
from ..calc.common import LOAD_FACTORS, REBAR
from ..compliance import check_compliance
from ..importer import compare_reference, import_sources, learn_alias, load_aliases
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
    from ..calc.calc_meta import CHOICES, KIND_FIELD_META, KIND_NAMES
    return {"calculators": calcs, "fields": FIELD_META, "fields_kind": KIND_FIELD_META, "load_factors": LOAD_FACTORS,
            "choices": CHOICES, "kinds": KIND_NAMES,
            "rebars": list(REBAR), "prices": DEFAULT_PRICES, "ocr": ocr_available(),
            "standard": DEFAULT_STANDARD}


@app.post("/api/run")
def api_run(payload: dict = Body(...)):
    kind = payload.get("kind", "lwall")
    if payload.get("design_input"):                 # 공통 설계 입력 JSON (스타터 양식) — null은 HOLD
        from ..design_input import from_design_input
        try:
            kind, params, _ = from_design_input(payload["design_input"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        payload = payload | {"params": params | payload.get("params", {})}
    if kind not in CALCULATORS:
        raise HTTPException(400, "알 수 없는 구조물 형식")
    pid = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    try:
        s = run_project(kind, payload.get("params", {}), PROJECTS / pid, _profile(),
                        float(payload.get("total_length", 20)), payload.get("prices"),
                        auto_fix=bool(payload.get("auto_fix")))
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
        return import_sources(paths, text, kind, fallback)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # 손상 파일 등
        raise HTTPException(400, f"불러오기 실패 ({type(e).__name__}): {e}")


@app.post("/api/import/learn")
def api_import_learn(payload: dict = Body(...)):
    """인식 못 한 라벨을 입력 키로 학습 (다음 불러오기부터 자동 인식). key가 빈 값이면 학습 삭제."""
    key, kind = payload.get("key", ""), payload.get("kind") or None
    if key and kind in CALCULATORS and key not in asdict(CALCULATORS[kind][0]()):
        raise HTTPException(400, f"{kind} 형식에 없는 입력 키: {key}")
    try:
        al = learn_alias(payload.get("label", ""), key, kind)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"n": len(al)}


@app.get("/api/import/aliases")
def api_import_aliases():
    return load_aliases()


@app.get("/api/lessons")
def api_lessons(all: bool = False):
    """오류 사례: 통계·오늘 복습할 사례(all=true면 전체)·재발 연습 결과."""
    from .. import lessons as L
    return {"stats": L.stats(), "items": L.load() if all else L.due(), "drill": L.drill()}


@app.post("/api/lessons/review")
def api_lessons_review(payload: dict = Body(...)):
    from .. import lessons as L
    try:
        return L.review(str(payload.get("id", "")), bool(payload.get("ok", True)))
    except KeyError as e:
        raise HTTPException(404, str(e))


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
