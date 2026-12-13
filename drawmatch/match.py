"""일치 검사 — 도면↔구조계산서, 도면↔철근상세/내역, 도면↔도면(DXF), PDF/이미지 시각 비교."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

TOL = 0.5  # mm


# ---------------------------------------------------------------- 추출
def dim_value_from_text(t: str) -> float | None:
    """치수 재정의 문자 → 값. '2.000'·'2,000'(천단위) → 2000, '350' → 350, '<>'·문자 섞임 → None."""
    t = t.strip()
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", t):
        return float(re.sub(r"[.,]", "", t))
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return float(t)
    return None


def extract_dxf(path: str | Path) -> dict:
    import ezdxf
    from ezdxf.entities import Dimension

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    dims, texts, layers = [], [], Counter()
    for e in msp:
        layers[e.dxf.layer] += 1
        if isinstance(e, Dimension):
            if "@" in (e.dxf.get("text", "") or ""):   # 철근 간격 치수는 형상 치수가 아님
                texts.append(e.dxf.text.replace("\\X", "").strip())
                continue
            v = dim_value_from_text(e.dxf.get("text", "") or "")
            if v is not None:              # 문자 재정의(2.000, 줄여 그린 파일 5.000 등)는 표기값이 치수
                dims.append(v)
                continue
            try:
                dims.append(round(e.get_measurement(), 2))
            except Exception:
                pass
        elif e.dxftype() == "TEXT":
            texts.append(e.dxf.text.strip())
        elif e.dxftype() == "MTEXT":
            texts.append(e.plain_text().strip())
    return {"dims": dims, "texts": texts, "layers": dict(layers)}


def extract_pdf(path: str | Path) -> dict:
    import fitz

    doc = fitz.open(str(path))
    texts = [l.strip() for p in doc for l in p.get_text("text").splitlines() if l.strip()]
    dims = [float(x) for t in texts for x in re.findall(r"(?<![\d.])(\d{2,5}(?:\.\d+)?)(?![\d.])", t)]
    return {"dims": dims, "texts": texts, "layers": {}}


def extract(path: str | Path) -> dict:
    ext = Path(path).suffix.lower()
    if ext == ".dxf":
        return extract_dxf(path)
    if ext == ".pdf":
        return extract_pdf(path)
    from .learn import learn_image
    r = learn_image(path)
    return {"dims": r.get("dim_values", []), "texts": (r.get("text") or "").splitlines(), "layers": {},
            "warning": r.get("warning")}


# ---------------------------------------------------------------- 도면 ↔ 계산서
def expected_dims(result: dict) -> list[tuple[str, float]]:
    g = result["geometry"]
    t = g["type"]
    if t in ("lwall", "platform"):
        out = [("전체 높이 H", g["H"]), ("벽체 높이", g["H"] - g["D"]), ("저판 두께 D", g["D"]),
               ("저판 폭 B", g["B"]), ("벽체 하단 두께", g["t_bot"]), ("벽체 상단 두께", g["t_top"]),
               ("뒷굽 길이", g["heel"])]
        if g["toe"] > 0:
            out.append(("앞굽 길이", g["toe"]))
        if g.get("helical"):
            out.append(("헬리컬파일 길이", g["helical"]["length"]))
    elif t == "uflume":
        out = [("외폭 B", g["B"]), ("전체 높이 H", g["H"]), ("저판 두께", g["tb"]),
               ("내측 높이", g["Hw"]), ("측벽 두께", g["tw"]), ("내폭", g["W_in"])]
    elif t == "pcbox":
        out = [("외폭", g["B"]), ("외측 높이", g["H"]), ("내폭", g["Wi"]), ("내공 높이", g["Hi"]),
               ("측벽 두께", g["tw"]), ("상부 슬래브", g["tt"]), ("하부 슬래브", g["tb"])]
    elif t == "vwall":
        out = [("노출 높이 H", g["H"]), ("근입깊이 De", g["De"]), ("H-PILE 길이", g["H"] + g["De"]),
               ("벽판 두께", g["tp"]), ("H-PILE 높이", g["pile_d"])]
    elif t == "cpole":
        out = [("기초 폭 B", g["B"]), ("근입깊이 D", g["D"]), ("기초 높이", g["H"]), ("돌출", g["top_proj"])]
        if g.get("helical"):
            out += [("헬리컬파일 길이", g["helical"]["length"]),
                    ("말뚝 열간격", g["B"] - 2 * g["helical"]["edge"])]
    elif t == "cfwall":
        out = [("전체 높이 H", g["H"]), ("벽체 높이", g["H"] - g["D"]), ("저판 두께 D", g["D"]),
               ("저판 폭 B", g["B"]), ("벽체 두께", g["t"]), ("부벽 하단 길이", g["cf_len"]),
               ("부벽 높이", g["cf_h"])]
        if g["key_h"] > 0:
            out += [("활동방지벽 두께", g["key_t"]), ("활동방지벽 높이", g["key_h"])]
        if g["cap_w"] > 0:
            out.append(("상단보 폭", g["cap_w"]))
    elif t == "walkway":
        out = [("캔틸레버 길이", g["Lc"]), ("부착판 두께", g["back_t"]), ("부착판 높이", g["back_h"]),
               ("고정단 두께", g["t_root"]), ("끝단 두께", g["t_tip"]), ("앵커 간격", g["anchor_z"])]
    else:
        out = []
    return out


def check_drawing_vs_calc(drawing: str | Path, result: dict, quantities: dict | None = None) -> dict:
    ex = extract(drawing)
    items = []
    pool = list(ex["dims"])
    for name, val in expected_dims(result):
        hit = next((d for d in pool if abs(d - val) <= TOL), None)
        items.append({"group": "치수", "name": name, "expected": round(val, 1),
                      "actual": hit, "ok": hit is not None})
    # 철근 표기 (배근 = 계산서 배근)
    all_text = " ".join(ex["texts"]).replace(" ", "")
    rb = result["rebar"]
    for key, spec in rb.items():
        if isinstance(spec, dict) and "bar" in spec and "spacing" in spec and key != "dist":
            label = f"{spec['bar']}@{spec['spacing']:.0f}"
            # 표기 방식: '기호 D19@200' 한 줄 또는 원형 기호 + 규격(H19) 라벨과 간격 치수(…@200=…)
            num = re.sub(r"^[A-Z]+", "", spec["bar"])
            sp = f"@{spec['spacing']:.0f}"
            ok = label in all_text or (
                any(re.fullmatch(rf"[DH]{num}", t.strip()) for t in ex["texts"])
                and any(re.search(rf"{re.escape(sp)}(?!\d)", t) for t in ex["texts"]))
            items.append({"group": "철근", "name": f"{key} 배근", "expected": label,
                          "actual": label if ok else None, "ok": ok})
    # 철근상세표 ↔ 내역 수량
    if quantities:
        for b in quantities["bars"]:
            row_ok = all(s in ex["texts"] for s in (b["mark"], f"{b['length']:.0f}", str(b["count"])))
            items.append({"group": "철근상세표", "name": f"{b['mark']} {b['bar']} L={b['length']:.0f} ×{b['count']}",
                          "expected": f"{b['total_kg']:.2f} kg", "actual": "표기됨" if row_ok else None,
                          "ok": row_ok})
        tot = f"{quantities['per_pc']['rebar_kg']:.2f}"
        items.append({"group": "철근상세표", "name": "철근 합계 (PC 1개)", "expected": f"{tot} kg",
                      "actual": tot if tot in ex["texts"] else None, "ok": tot in ex["texts"]})
    # 재료
    fck = f"fck = {result['inputs']['fck']:.0f} MPa"
    items.append({"group": "주기", "name": "콘크리트 강도", "expected": fck,
                  "actual": fck if fck in " ".join(ex["texts"]) else None, "ok": fck in " ".join(ex["texts"])})
    n_ok = sum(i["ok"] for i in items)
    return {"items": items, "n": len(items), "n_ok": n_ok,
            "rate": round(100 * n_ok / len(items), 1) if items else 0.0, "warning": ex.get("warning")}


# ---------------------------------------------------------------- 도면 ↔ 도면
def _multiset_diff(a, b, tol=TOL):
    a, b = sorted(a), sorted(b)
    only_a, used = [], [False] * len(b)
    for x in a:
        j = next((j for j, y in enumerate(b) if not used[j] and abs(x - y) <= tol), None)
        if j is None:
            only_a.append(x)
        else:
            used[j] = True
    only_b = [y for y, u in zip(b, used) if not u]
    return only_a, only_b


def compare_drawings(a: str | Path, b: str | Path) -> dict:
    ea, eb = extract(a), extract(b)
    dim_a, dim_b = _multiset_diff(ea["dims"], eb["dims"])
    ta, tb = Counter(ea["texts"]), Counter(eb["texts"])
    text_a = sorted((ta - tb).elements())
    text_b = sorted((tb - ta).elements())
    layers = sorted(set(ea["layers"]) | set(eb["layers"]))
    layer_diff = [{"layer": l, "a": ea["layers"].get(l, 0), "b": eb["layers"].get(l, 0)}
                  for l in layers if ea["layers"].get(l, 0) != eb["layers"].get(l, 0)]
    same = not (dim_a or dim_b or text_a or text_b or layer_diff)
    return {"identical": same, "dims_only_a": dim_a, "dims_only_b": dim_b,
            "texts_only_a": text_a, "texts_only_b": text_b, "layer_diff": layer_diff,
            "n_dims": [len(ea["dims"]), len(eb["dims"])], "n_texts": [len(ea["texts"]), len(eb["texts"])]}


# ---------------------------------------------------------------- 시각 비교
def rasterize(path: str | Path, width: int = 1800) -> Image.Image:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".dxf":
        import tempfile

        from .drawing.render import render_dxf
        with tempfile.TemporaryDirectory() as td:
            out = render_dxf(p, Path(td) / "r.png", dpi=110, dark=True)
            from PIL import ImageOps
            im = ImageOps.invert(Image.open(out).convert("L"))
            im.load()
    elif ext == ".pdf":
        import fitz
        page = fitz.open(str(p))[0]
        zoom = width / page.rect.width
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY)
        im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    else:
        im = Image.open(p).convert("L")
    h = int(im.height * width / im.width)
    return im.resize((width, h), Image.LANCZOS)


def visual_diff(a: str | Path, b: str | Path, out_png: str | Path, threshold: int = 60) -> dict:
    """두 도면을 같은 크기로 래스터화해 겹쳐 비교. A에만 있는 선=빨강, B에만=파랑, 공통=검정."""
    ia, ib = rasterize(a), rasterize(b)
    h = max(ia.height, ib.height)
    pa = Image.new("L", (ia.width, h), 255)
    pa.paste(ia, (0, 0))
    pb = Image.new("L", (ib.width, h), 255)
    pb.paste(ib, (0, 0))
    A = np.asarray(pa) < 255 - threshold
    Bm = np.asarray(pb) < 255 - threshold
    out = np.full((h, ia.width, 3), 255, np.uint8)
    out[A & Bm] = (60, 60, 60)
    out[A & ~Bm] = (220, 30, 30)
    out[~A & Bm] = (30, 90, 230)
    Image.fromarray(out).save(out_png)
    ink = int((A | Bm).sum())
    diff = int((A ^ Bm).sum())
    return {"image": str(out_png), "diff_ratio": round(diff / ink, 4) if ink else 0.0,
            "only_a_px": int((A & ~Bm).sum()), "only_b_px": int((~A & Bm).sum())}
