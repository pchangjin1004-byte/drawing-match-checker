"""통합 파이프라인: 구조계산 → 도면생성(학습 프로파일 적용) → 내역산출 → 적용률·일치 검사."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .calc import CALCULATORS
from .calc.report import KIND_LABEL, write_calc_xlsx
from .compliance import check_compliance
from .drawing.generate import generate_drawing
from .drawing.render import render_dxf
from .match import check_drawing_vs_calc
from .quantity import compute_quantities, write_boq_xlsx
from .standards import Profile, flatten


def apply_profile_to_inputs(params: dict, profile: Profile) -> dict:
    """프로젝트 지시사항에 명시된 피복 규칙을 계산 입력에 반영 — 도면·계산서 일치.
    (샘플 도면에서 학습한 피복은 구조물마다 달라 참고값으로만 보관)"""
    p = dict(params)
    explicit = flatten(profile.instructions)
    rules = profile.rules["rebar"]
    for key in ("cover_soil", "cover_exposed"):
        if f"rebar.{key}" in explicit and key not in params.get("_lock", []):
            p[key] = rules[key]
    return p


def run_project(kind: str, params: dict, outdir: str | Path, profile: Profile | None = None,
                total_length_m: float = 20.0, prices: dict | None = None, preview: bool = True,
                auto_fix: bool = False) -> dict:
    """auto_fix=True면 N.G일 때 3.안정 → 4.단면 순서로 설계 변수를 조정해 수정본(계산서·도면·내역)을 만든다.
    원본 계산서는 '_원본'으로 같이 남긴다."""
    profile = profile or Profile()
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    Inp, fn = CALCULATORS[kind]
    params = apply_profile_to_inputs(params, profile)
    result = fn(Inp.from_dict(params))
    label = KIND_LABEL[kind]
    lt = "철도" if result["inputs"]["load_type"] == "rail" else "도로"

    revision, suffix, orig_xlsx = None, "", None
    if auto_fix and not result["summary"]["ok"]:
        from .revise import auto_revise
        revision = auto_revise(kind, params)
        if revision["revised"]:
            orig_xlsx = write_calc_xlsx(result, outdir / f"{label}_구조검토서_{lt}_원본.xlsx")
            result = fn(Inp.from_dict(revision["params_after"]))
            suffix = "_수정본"

    calc_xlsx = write_calc_xlsx(result, outdir / f"{label}_구조검토서_{lt}{suffix}.xlsx", revision=revision)
    dxf = outdir / f"{label}_일반도{suffix}.dxf"
    drawing = generate_drawing(result, dxf, profile)
    png = render_dxf(dxf, outdir / f"{label}_일반도{suffix}.png", dpi=130, dark=True) if preview else None
    q = compute_quantities(result, total_length_m, prices)
    boq_xlsx = write_boq_xlsx(q, outdir / f"{label}_내역서{suffix}.xlsx",
                              f"{result['inputs']['project']} — {label} 내역서 (연장 {total_length_m} m)")
    comp = check_compliance(dxf, profile)
    match = check_drawing_vs_calc(dxf, result, q)

    summary = {
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "kind": kind, "label": label, "load_type": lt,
        "calc": result, "quantities": q, "compliance": comp, "match": match,
        "drawing": {"scale": drawing["scale"], "dimstyle": drawing["dimstyle"]},
        "files": {"calc_xlsx": calc_xlsx.name, "dxf": dxf.name, "png": png.name if png else None,
                  "boq_xlsx": boq_xlsx.name, "calc_xlsx_original": orig_xlsx.name if orig_xlsx else None},
        "revision": revision,
    }
    (outdir / "project.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=str), "utf-8")
    return summary
