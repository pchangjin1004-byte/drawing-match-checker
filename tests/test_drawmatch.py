import json
import math

import ezdxf
import pytest

from drawmatch.calc import LWallInput, UFlumeInput, calc_lwall, calc_uflume
from drawmatch.calc.common import ka_rankine, kae_mononobe
from drawmatch.compliance import check_compliance
from drawmatch.drawing.generate import generate_drawing
from drawmatch.learn import build_profile, learn_dxf, parse_instructions
from drawmatch.match import check_drawing_vs_calc, compare_drawings, visual_diff
from drawmatch.project import run_project
from drawmatch.quantity import compute_quantities
from drawmatch.standards import Profile


# ------------------------------------------------------------- 구조계산
def test_rankine_ka():
    assert ka_rankine(30) == pytest.approx(1 / 3, rel=1e-6)
    assert ka_rankine(30, 10) > ka_rankine(30)


def test_mononobe_greater_than_static():
    assert kae_mononobe(30, 0.15) > ka_rankine(30)


def test_lwall_hand_check_earth_pressure():
    r = calc_lwall(LWallInput(H=3.0, q=0.0, c=0.0, phi=30, gamma=19))
    items = {i["name"]: i["value"] for s in r["sections"] for i in s["items"]}
    # Ph = 1/2 Ka γ H² = 0.5 × 1/3 × 19 × 9 = 28.5
    assert items["토압 수평성분 Ph"] == pytest.approx(28.5, rel=1e-3)
    assert [s["no"] for s in r["sections"]] == ["1", "2", "3", "4"]


def test_lwall_ng_detected_for_short_footing():
    r = calc_lwall(LWallInput(B=1.0))
    assert not r["summary"]["ok"]
    assert any("전도" in c["name"] or "활동" in c["name"] for c in r["summary"]["ng"])


def test_load_type_switch_changes_factors():
    road = calc_lwall(LWallInput(load_type="road"))
    rail = calc_lwall(LWallInput(load_type="rail"))
    assert road["key_results"]["stem"]["as_req"] != rail["key_results"]["stem"]["as_req"]


def test_uflume_runs_and_uplift():
    r = calc_uflume(UFlumeInput(hw=1.0))
    assert any("부상" in c["name"] for s in r["sections"] for c in s["checks"])


def test_site_values_flagged_until_confirmed():
    r = calc_lwall(LWallInput())
    assert r["needs_input"]
    r2 = calc_lwall(LWallInput(confirmed=["gamma", "phi", "c", "qa", "mu", "cb", "q", "hw", "kh"]))
    assert r2["needs_input"] == []


# ------------------------------------------------------------- 도면 · 학습
@pytest.fixture
def lwall_dxf(tmp_path):
    r = calc_lwall(LWallInput(toe=0.3, B=2.4))
    p = tmp_path / "l.dxf"
    generate_drawing(r, p)
    return r, p


def test_dimstyle_follows_standard(lwall_dxf):
    _, p = lwall_dxf
    doc = ezdxf.readfile(p)
    ds = doc.dimstyles.get("DM-STD")
    assert ds.dxf.dimtxt == 2.0 and ds.dxf.dimexo == 1.0 and ds.dxf.dimexe == 2.0
    assert ds.dxf.dimblk.upper().lstrip("_") == "DOT"
    assert ds.dxf.dimscale == doc.header["$DIMSCALE"]


def test_learn_recovers_rules(lwall_dxf):
    _, p = lwall_dxf
    learned = learn_dxf(p)["learned"]
    assert learned["dim"]["row_spacing"] == pytest.approx(7.0, abs=0.1)
    assert learned["dim"]["first_offset"] == pytest.approx(10.0, abs=0.1)
    assert learned["dim"]["arrow"] == "DOT"


def test_instruction_parser():
    r = parse_instructions("치수 문자높이 2.5\n치수선 간격 8\n끝표시는 화살표\n축척 1:50\n피복 흙 100, 노출 60\n메모")
    assert r["rules"]["dim"] == {"text_height": 2.5, "row_spacing": 8.0, "arrow": "CLOSED_FILLED"}
    assert r["rules"]["scale"] == 50
    assert r["rules"]["rebar"] == {"cover_soil": 100.0, "cover_exposed": 60.0}
    assert [u["line"] for u in r["unparsed"]] == ["메모"]


def test_instructions_applied_100_percent(tmp_path, lwall_dxf):
    _, sample = lwall_dxf
    prof, _ = build_profile([sample], "치수 문자높이 2.5\n치수선 간격 8\n보조선 연장 3\n축척 1:25\n피복 흙 70, 노출 45")
    s = run_project("lwall", {}, tmp_path / "p", prof, preview=False)
    assert s["compliance"]["rate"] == 100.0
    assert s["match"]["rate"] == 100.0
    assert s["drawing"]["scale"] == 25
    doc = ezdxf.readfile(tmp_path / "p" / s["files"]["dxf"])
    ds = doc.dimstyles.get("DM-STD")
    assert ds.dxf.dimtxt == 2.5 and ds.dxf.dimexe == 3.0
    assert s["calc"]["inputs"]["cover_soil"] == 70


def test_compliance_detects_violation(lwall_dxf):
    _, p = lwall_dxf
    r = check_compliance(p, Profile(instructions={"dim": {"text_height": 3.0}}))
    assert r["rate"] < 100
    assert not next(c for c in r["checks"] if c["key"] == "dim.text_height")["ok"]


# ------------------------------------------------------------- 내역 · 일치
def test_quantities_consistent_with_geometry():
    r = calc_lwall(LWallInput(toe=0.0, t_top=0.3, t_bot=0.3, B=2.0, D=0.4, H=3.0, length=2.0))
    q = compute_quantities(r, total_length_m=10)
    assert q["n_pc"] == 5
    area = 2.0 * 0.4 + 0.3 * 2.6
    assert q["area_m2"] == pytest.approx(area, rel=1e-6)
    assert q["items"][0]["qty"] == pytest.approx(area * 2.0 * 5, rel=1e-3)


def test_drawing_vs_calc_match(lwall_dxf):
    r, p = lwall_dxf
    q = compute_quantities(r, 20)
    m = check_drawing_vs_calc(p, r, q)
    assert m["rate"] == 100.0


def test_drawing_vs_calc_mismatch_detected(tmp_path):
    r = calc_lwall(LWallInput())
    p = tmp_path / "a.dxf"
    generate_drawing(r, p)
    r2 = calc_lwall(LWallInput(B=2.5))
    m = check_drawing_vs_calc(p, r2)
    assert m["rate"] < 100
    assert any(i["name"] == "저판 폭 B" and not i["ok"] for i in m["items"])


def test_compare_and_visual_diff(tmp_path):
    a, b = tmp_path / "a.dxf", tmp_path / "b.dxf"
    generate_drawing(calc_lwall(LWallInput()), a)
    generate_drawing(calc_lwall(LWallInput(H=3.2)), b)
    r = compare_drawings(a, b)
    assert not r["identical"] and 3000 in r["dims_only_a"] and 3200 in r["dims_only_b"]
    assert compare_drawings(a, a)["identical"]
    v = visual_diff(a, b, tmp_path / "d.png")
    assert v["diff_ratio"] > 0


# ======================================================================= 기존 계산서·내역서 불러오기
from drawmatch.calc import CALCULATORS  # noqa: E402
from drawmatch.importer import compare_reference, extract, import_sources, rows_from_text  # noqa: E402

PASTED = """U형 수로 구조계산서 (철도)
내폭\t1,500\tmm
내측 높이\t1.8\tm
측벽 두께\t200\tmm
콘크리트 설계기준강도 fck\t270\tkgf/cm²
흙의 단위중량\t1.9\ttf/m³
내부마찰각 φ = 30°
허용지지력\t20\ttf/m²
1\t철근가공조립\tSD400\tton\t2.5
2\t레미콘\t25-24-15\tm3\t30.2
총 연장 L = 60 m"""


@pytest.mark.parametrize("kind", list(CALCULATORS))
def test_import_own_report_roundtrip(tmp_path, kind):
    """이 프로그램이 만든 계산서·내역서 엑셀을 다시 불러오면 입력값이 그대로, 결과는 100% 일치."""
    s = run_project(kind, {}, tmp_path, total_length_m=30, preview=False)
    r = import_sources([tmp_path / s["files"]["calc_xlsx"], tmp_path / s["files"]["boq_xlsx"]])
    assert r["kind"] == kind
    assert r["params"] and all(v["value"] == s["calc"]["inputs"][k] for k, v in r["params"].items())
    c = compare_reference(s, r["results"])
    assert c["n"] >= 3 and c["n_ok"] == c["n"]


def test_import_pasted_text_units():
    r = extract(rows_from_text(PASTED))
    p = {k: v["value"] for k, v in r["params"].items()}
    assert r["kind"] == "uflume" and r["load_type"] == "rail"
    assert p["W_in"] == 1.5 and p["tw"] == 0.2 and p["Hw"] == 1.8 and p["phi"] == 30
    assert p["fck"] == pytest.approx(26.478, abs=1e-3)          # kgf/cm² → MPa
    assert p["gamma"] == pytest.approx(18.633, abs=1e-3)        # tf/m³ → kN/m³
    assert p["qa"] == pytest.approx(196.133, abs=1e-3)          # tf/m² → kN/m²
    assert r["total_length"]["value"] == 60
    assert r["results"]["rebar"]["value"] == 2.5 and r["results"]["concrete"]["value"] == 30.2


def test_import_detects_mismatch_and_suspect_values(tmp_path):
    s = run_project("lwall", {}, tmp_path, total_length_m=20, preview=False)
    c = compare_reference(s, {"fs_ot": {"name": "전도", "value": 1.0}, "concrete": {"name": "콘크리트", "value": 999}})
    assert c["n"] == 2 and c["n_ok"] == 0 and all(x["ok"] is False for x in c["rows"])
    r = extract(rows_from_text("L형 옹벽\n허용지지력 | 99999 | kN/m2\n벽체 상단 두께 | 250"))
    assert r["params"]["qa"]["confidence"] == "check"           # 상식 범위 밖
    assert r["params"]["t_top"]["value"] == 0.25 and r["params"]["t_top"]["confidence"] == "check"  # 단위 추정


def test_import_keeps_current_kind_without_clue_and_warns(tmp_path):
    assert extract(rows_from_text("허용지지력 200"), fallback="pcbox")["kind"] == "pcbox"
    (tmp_path / "a.hwp").write_bytes(b"x")
    (tmp_path / "b.xls").write_bytes(b"x")
    r = import_sources([tmp_path / "a.hwp", tmp_path / "b.xls"])
    assert len(r["warnings"]) == 2 and not r["params"]


def test_import_api_and_run_reference(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from drawmatch.web.app import app
    c = TestClient(app)
    r = c.post("/api/import", data={"text": PASTED, "kind": "auto", "fallback": "lwall"}).json()
    assert r["kind"] == "uflume" and "W_in" in r["params"]
    params = {k: v["value"] for k, v in r["params"].items()} | {"load_type": "rail"}
    s = c.post("/api/run", json={"kind": "uflume", "params": params, "total_length": 60,
                                 "reference": r["results"]}).json()
    assert s["reference"]["n"] == 2 and {x["key"] for x in s["reference"]["rows"]} == {"rebar", "concrete"}


def test_import_ocr_image(tmp_path):
    from drawmatch.learn import ocr_available
    if not ocr_available():
        pytest.skip("OCR(tesseract) 없음")
    import glob
    from PIL import Image, ImageDraw, ImageFont
    fonts = glob.glob("/usr/share/fonts/**/NanumGothic.ttf", recursive=True)
    if not fonts:
        pytest.skip("한글 글꼴 없음")
    font = ImageFont.truetype(fonts[0], 26)
    lines = ["L형 옹벽 구조계산서", "전체 높이 H = 4.0 m", "저판 폭 B = 3.2 m", "허용지지력    250 kN/m2", "전도 안전율    2.85"]
    im = Image.new("RGB", (800, 60 + 42 * len(lines)), "white")
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        d.text((30, 30 + 42 * i), l, fill="black", font=font)
    im.save(tmp_path / "cap.png")
    r = import_sources([tmp_path / "cap.png"])
    p = {k: v["value"] for k, v in r["params"].items()}
    assert p.get("H") == 4.0 and p.get("B") == 3.2 and p.get("qa") == 250
    assert r["results"]["fs_ot"]["value"] == 2.85
