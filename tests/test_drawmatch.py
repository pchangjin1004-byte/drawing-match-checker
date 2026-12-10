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
    # 사내 도면(REV5) 표준: 문자 3.0, 보조선 띄움 10, 연장 1.0 (출력 mm)
    assert ds.dxf.dimtxt == 3.0 and ds.dxf.dimexo == 10.0 and ds.dxf.dimexe == 1.0
    assert ds.dxf.dimblk.upper().lstrip("_") == "DOT"
    assert ds.dxf.dimscale == doc.header["$DIMSCALE"]


def test_learn_recovers_rules(lwall_dxf):
    _, p = lwall_dxf
    learned = learn_dxf(p)["learned"]
    assert learned["dim"]["row_spacing"] == pytest.approx(10.0, abs=0.1)
    assert learned["dim"]["first_offset"] == pytest.approx(20.0, abs=0.1)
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
    r = check_compliance(p, Profile(instructions={"dim": {"text_height": 2.0}}))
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


# ======================================================================= 색·철근 간격 치수
def _styled_sample(path, dim_color=3, outline_color=4, rebar_text="10@200=2000"):
    """다른 회사 양식 샘플: 치수 색·구조물 색·철근 간격 치수 표기가 기본과 다름."""
    doc = ezdxf.new("R2010", setup=True)
    doc.layers.add("CONC", color=outline_color)
    doc.layers.add("DIM", color=dim_color)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (3000, 0), (3000, 400), (0, 400)], close=True, dxfattribs={"layer": "CONC"})
    ds = doc.dimstyles.new("S1")
    ds.dxf.dimscale, ds.dxf.dimclrd, ds.dxf.dimclre, ds.dxf.dimclrt = 30, dim_color, dim_color, dim_color
    ds.set_arrows(blk="DOT")
    for i, (a, b) in enumerate([(0, 3000), (0, 1500)]):
        msp.add_linear_dim(base=(0, -300 - 210 * i), p1=(a, 0), p2=(b, 0), dimstyle="S1",
                           dxfattribs={"layer": "DIM"}).render()
    msp.add_linear_dim(base=(0, 700), p1=(500, 400), p2=(2500, 400), dimstyle="S1", text=rebar_text,
                       dxfattribs={"layer": "DIM"}).render()
    doc.saveas(path)
    return path


def test_default_colors_and_rebar_dims(tmp_path):
    s = run_project("lwall", {}, tmp_path, total_length_m=10, preview=False)
    doc = ezdxf.readfile(tmp_path / s["files"]["dxf"])
    ds = doc.dimstyles.get("DM-STD")
    assert (ds.dxf.dimclrd, ds.dxf.dimclre) == (1, 1)                      # 치수선·보조선 빨강
    assert doc.layers.get("OUTLINE").color == 4                            # 구조물 하늘색
    rebar = [e.dxf.text for e in doc.modelspace().query("DIMENSION") if "@" in e.dxf.text]
    # 철근 간격 치수: 간격수@간격=길이, 1,000 이상은 '.' 천단위 (예: 10@150=1.500)
    assert rebar and all(__import__("re").fullmatch(r"\d+@\d+=\d{1,3}(\.\d{3})?", t) for t in rebar)
    assert any("@250=" in t for t in rebar) and any(t.count(".") for t in rebar)
    # 원형 기호 라벨: 원 안 기호 + 규격 H13 (SD400 → H), 지시선은 LEADER 레이어
    msp = doc.modelspace()
    assert len(msp.query('CIRCLE[layer=="LEADER"]')) >= 4
    txt = [e.dxf.text for e in msp.query("TEXT")]
    assert "W1" in txt and "H13" in txt and "H19" in txt
    assert s["compliance"]["rate"] == 100.0 and s["match"]["rate"] == 100.0


def test_learn_colors_and_rebar_format_from_sample(tmp_path):
    prof, _ = build_profile([_styled_sample(tmp_path / "sample.dxf")])
    assert prof.rules["color"]["dim_line"] == 3 and prof.rules["color"]["outline"] == 4
    assert prof.rules["rebar_dim"]["format"] == "{n}@{s}={L}"
    s = run_project("uflume", {}, tmp_path / "o", profile=prof, total_length_m=10, preview=False)
    doc = ezdxf.readfile(tmp_path / "o" / s["files"]["dxf"])
    texts = [e.dxf.text for e in doc.modelspace().query("DIMENSION") if "@" in e.dxf.text]
    assert texts and all(__import__("re").match(r"^\d+@\d+=\d{1,3}(\.\d{3})?$", t) for t in texts)
    assert doc.dimstyles.get("DM-STD").dxf.dimclrd == 3
    assert s["compliance"]["rate"] == 100.0


def test_instruction_overrides_learned_colors_and_detects_mismatch(tmp_path):
    # 학습(초록·하늘)보다 지시사항(빨강·파랑)이 우선
    prof, _ = build_profile([_styled_sample(tmp_path / "sample.dxf")],
                            "치수선 치수보조선은 붉은색 구조물 파랑색, 치수선에 D19@200 표기, 치수선 양끝은 점")
    c = prof.rules["color"]
    assert (c["dim_line"], c["dim_ext"], c["outline"]) == (1, 1, 5)
    assert prof.rules["rebar_dim"]["format"] == "{bar}@{s}" and prof.rules["dim"]["arrow"] == "DOT"
    # 학습한 다른 양식 샘플을 지시사항 기준으로 검사하면 색·표기 불일치를 잡는다
    r = check_compliance(tmp_path / "sample.dxf", prof)
    bad = {c["key"] for c in r["checks"] if not c["ok"]}
    assert {"color.dim_line", "color.dim_ext", "color.outline", "rebar_dim.format"} <= bad


def test_parse_user_drawing_sentence():
    r = parse_instructions("도면 구조도  치수선에  D19@200 기존 도면 학습해서 수정하기 치수선 치수보조선은 붉은색 "
                           "구조물 파랑색 기준으로 치수선 양끝은 점으로  도면 크기에 맞게  자동화 조정")
    assert not r["unparsed"]
    assert r["rules"]["color"] == {"dim_line": 1, "dim_ext": 1, "outline": 5}
    assert r["rules"]["dim"]["arrow"] == "DOT" and r["rules"]["scale_mode"] == "auto"
    assert r["rules"]["rebar_dim"]["format"] == "{bar}@{s}"


def test_auto_scale_overrides_fixed_instruction_scale(tmp_path):
    prof, _ = build_profile([], "축척 1:200\n도면 크기에 맞게 자동 조정")
    s = run_project("lwall", {}, tmp_path, profile=prof, total_length_m=10, preview=False)
    assert s["drawing"]["scale"] < 200
    prof2, _ = build_profile([], "축척 1:200")
    s2 = run_project("lwall", {}, tmp_path / "f", profile=prof2, total_length_m=10, preview=False)
    assert s2["drawing"]["scale"] == 200


# ---------------------------------------------------------------- 원형 기호 라벨·지시선·간격 체인
@pytest.mark.parametrize("kind", ["lwall", "uflume", "pcbox", "cpole", "walkway", "vwall", "platform"])
def test_leaders_do_not_cross_dimension_lines(tmp_path, kind):
    from drawmatch.calc import CALCULATORS
    from drawmatch.drawing.generate import generate_drawing
    Inp, fn = CALCULATORS[kind]
    res = generate_drawing(fn(Inp()), tmp_path / "d.dxf")
    assert res["labels"] and all(l["cost"] is not None and l["cost"] < 1000 for l in res["labels"])
    assert res["leader_dim_crossings"] == 0                 # 지시선 ↔ 치수선(문자 포함 띠) 교차 0
    doc = ezdxf.readfile(tmp_path / "d.dxf")
    assert len(doc.modelspace().query('CIRCLE[layer=="LEADER"]')) == len(res["labels"])


def test_length_strip_and_chain_dims(tmp_path):
    from drawmatch.calc import CALCULATORS
    from drawmatch.drawing.generate import generate_drawing
    Inp, fn = CALCULATORS["lwall"]
    r = fn(Inp())
    res = generate_drawing(r, tmp_path / "d.dxf")
    strip = res["length_strip"]
    assert strip, "길이방향 주철근 간격 줄"
    L = r["geometry"]["length"]
    for row in strip:   # 끝 + n@s=L + 끝 = PC 길이
        n, s, tot = __import__("re").match(r"(\d+)@(\d+)=([\d.]+)", row["text"]).groups()
        assert int(n) * int(s) == int(tot.replace(".", ""))
        assert abs(2 * row["edge"] + int(tot.replace(".", "")) - L) < 1
    texts = [e.dxf.text for e in ezdxf.readfile(tmp_path / "d.dxf").modelspace().query("DIMENSION")]
    assert "2.000" in texts                                   # 천단위 '.'


def test_truncated_pile_keeps_real_length(tmp_path):
    s = run_project("platform", {}, tmp_path, total_length_m=10, preview=False)
    assert s["match"]["rate"] == 100.0
    doc = ezdxf.readfile(tmp_path / s["files"]["dxf"])
    assert doc.header["$DIMSCALE"] <= 30                       # 긴 파일 때문에 단면이 작아지지 않음


def test_match_detects_missing_bar_spacing(tmp_path):
    from drawmatch.calc import CALCULATORS
    from drawmatch.drawing.generate import generate_drawing
    from drawmatch.match import check_drawing_vs_calc
    Inp, fn = CALCULATORS["lwall"]
    r = fn(Inp())
    generate_drawing(r, tmp_path / "d.dxf")
    bad = __import__("copy").deepcopy(r)
    bad["rebar"]["stem"]["spacing"] = 125                      # 계산서 배근과 도면이 다르면
    m = check_drawing_vs_calc(tmp_path / "d.dxf", bad)
    assert any(i["name"] == "stem 배근" and not i["ok"] for i in m["items"])


def _bubble_sample(path):
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    doc.dimstyles.new("S1").dxf.dimscale = 20
    msp.add_linear_dim(base=(0, -300), p1=(0, 0), p2=(2500, 0), dimstyle="S1", text="2,500").render()
    for i, (mark, bar) in enumerate([("4-2", "D13"), ("1", "D19"), ("5", "D16")]):
        c = (3000, 1000 * i)
        msp.add_circle(c, 50, dxfattribs={"color": 3})
        msp.add_text(mark, height=40).set_placement(c, align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        msp.add_text(bar, height=50, dxfattribs={"color": 6}).set_placement((2800, 1000 * i + 10))
    doc.saveas(path)
    return path


def test_learn_bubble_labels_and_thousands_sep(tmp_path):
    prof, _ = build_profile([_bubble_sample(tmp_path / "b.dxf")])
    R = prof.rules
    assert R["dim"]["thousands_sep"] == ","
    assert R["rebar"]["label_style"] == "bubble" and R["rebar"]["bar_prefix"] == "D"
    assert R["color"]["bubble"] == 3 and R["color"]["bar_text"] == 6
    s = run_project("lwall", {}, tmp_path / "o", profile=prof, total_length_m=10, preview=False)
    doc = ezdxf.readfile(tmp_path / "o" / s["files"]["dxf"])
    txt = [e.dxf.text for e in doc.modelspace().query("TEXT")]
    assert "D13" in txt and "H13" not in txt
    assert "2,000" in [e.dxf.text for e in doc.modelspace().query("DIMENSION")]
    assert s["match"]["rate"] == 100.0 and s["compliance"]["rate"] == 100.0


def test_parse_bubble_label_instruction_sentence():
    r = parse_instructions("구조물선은 하늘색으로 수정해주고 치수선에 철근이 여러개일경우 10@150=1.500처럼 철근 직경 간격 길이 "
                           "표기해주고 , 철근 표기시 원안에 4-2넣고 H13 표기하기 또한, 지시선은 치수선과 겹치지않게 깔끔하게 처리")
    R = r["rules"]
    assert R["color"]["outline"] == 4 and R["rebar_dim"]["format"] == "{n}@{s}={L}"
    assert R["dim"]["thousands_sep"] == "."
    assert R["rebar"] == {"label_style": "bubble", "bar_prefix": "H", "leader_avoid": True}
    assert not r["unparsed"]


def _rev5_like_sample(path):
    """사내 도면 방식: DIMSCALE=1에 스타일을 모형 크기로(1:30 → 문자 90), 원이 선반 위, 45° 틱, 철근 자홍."""
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    ds = doc.dimstyles.new("일반도면_0030")
    ds.dxf.dimscale, ds.dxf.dimtxt, ds.dxf.dimexo, ds.dxf.dimexe, ds.dxf.dimasz, ds.dxf.dimgap = 1, 90, 300, 30, 30, 37.5
    doc.layers.add("CS-CONC-MAJR", color=4)
    doc.layers.add("CS-RBAR-MAJR", color=6)
    doc.layers.add("CS-LEAL", color=1)
    doc.layers.add("CS-TEXT", color=3)
    doc.layers.add("DIM1", color=1)
    msp.add_lwpolyline([(0, 0), (3000, 0), (3000, 400), (0, 400)], close=True, dxfattribs={"layer": "CS-CONC-MAJR"})
    msp.add_line((100, 100), (2900, 100), dxfattribs={"layer": "CS-RBAR-MAJR"})
    xs = [0, 1000, 3000]
    for row in range(2):     # 첫 치수선 20mm(600), 줄 간격 10mm(300)
        for a, b in (zip(xs, xs[1:]) if row == 0 else [(0, 3000)]):
            msp.add_linear_dim(base=(0, -600 - 300 * row), p1=(a, 0), p2=(b, 0), dimstyle="일반도면_0030",
                               dxfattribs={"layer": "DIM1"}).render()
    msp.add_linear_dim(base=(0, -1200), p1=(0, 0), p2=(1200, 0), dimstyle="일반도면_0030", text="4@300=1.200",
                       dxfattribs={"layer": "DIM1"}).render()
    for i, (mark, bar) in enumerate([("4-2", "H13"), ("1", "H19"), ("5", "H13")]):
        y = 1500 + 600 * i
        cx = 3500
        msp.add_circle((cx, y + 120), 120, dxfattribs={"layer": "CS-LEAL"})            # 원이 선반 위
        msp.add_text(mark, height=90, dxfattribs={"layer": "CS-TEXT", "color": 2}).set_placement(
            (cx, y + 120), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        msp.add_line((cx - 150, y), (cx + 400, y), dxfattribs={"layer": "CS-LEAL"})    # 선반
        msp.add_text(bar, height=90, dxfattribs={"layer": "CS-TEXT", "color": 2}).set_placement((cx + 192, y + 37))
        msp.add_line((cx + 400, y), (cx + 565, y), dxfattribs={"layer": "CS-LEAL"})    # 수평 지시선
        msp.add_line((cx + 546, y - 19), (cx + 584, y + 19), dxfattribs={"layer": "CS-LEAL"})  # 45° 틱
    doc.saveas(path)
    return path


def test_learn_company_drawing_conventions(tmp_path):
    from drawmatch.learn import learn_dxf
    L = learn_dxf(_rev5_like_sample(tmp_path / "rev5.dxf"))["learned"]
    d = L["dim"]
    assert L["scale"] == 30
    assert (d["text_height"], d["ext_offset"], d["ext_extend"], d["text_gap"]) == (3.0, 10.0, 1.0, 1.25)
    assert d["first_offset"] == pytest.approx(20.0) and d["row_spacing"] == pytest.approx(10.0)
    assert d["thousands_sep"] == "."
    rb = L["rebar"]
    assert rb["label_style"] == "bubble" and rb["bubble_radius"] == pytest.approx(4.0)
    assert rb["bubble_shelf"] == "under" and rb["leader_end"] == "tick" and rb["leader_horizontal"] is True
    assert L["color"]["rebar"] == 6 and L["color"]["outline"] == 4 and L["color"]["mark_text"] == 2
    assert L["layer_map"]["REBAR"] == "CS-RBAR-MAJR" and L["layer_map"]["LEADER"] == "CS-LEAL"
    # 학습 프로파일로 생성 → 사내 레이어·색·원 반지름 그대로, 적용률·일치율 100%
    prof, _ = build_profile([tmp_path / "rev5.dxf"])
    s = run_project("uflume", {}, tmp_path / "o", profile=prof, total_length_m=10, preview=False)
    doc = ezdxf.readfile(tmp_path / "o" / s["files"]["dxf"])
    circ = list(doc.modelspace().query('CIRCLE[layer=="CS-LEAL"]'))
    assert circ and all(abs(c.dxf.radius - 4.0 * doc.header["$DIMSCALE"]) < 1e-6 for c in circ)
    assert doc.layers.get("CS-RBAR-MAJR").color == 6
    assert s["compliance"]["rate"] == 100.0 and s["match"]["rate"] == 100.0


def test_rebar_chain_once_per_side_and_inside(tmp_path):
    """같은 간격 체인(앞·뒷면, 상·하면)은 한 줄만, 철근 체인은 구조물 바로 바깥 줄·형상 치수는 그 바깥."""
    from drawmatch.calc import CALCULATORS
    from drawmatch.drawing.generate import generate_drawing
    Inp, fn = CALCULATORS["lwall"]
    res = generate_drawing(fn(Inp()), tmp_path / "d.dxf")
    keys = [(r["side"], r["text"]) for r in res["rebar_dims"]]
    assert len(keys) == len(set(keys)) and len(keys) == 2          # 벽체 1줄 + 저판 1줄
    doc = ezdxf.readfile(tmp_path / "d.dxf")
    below = {}
    for e in doc.modelspace().query("DIMENSION"):
        if round(e.dxf.get("angle", 0)) % 180 == 0 and e.dxf.defpoint.y < res["origin"][1]:
            below.setdefault(round(e.dxf.defpoint.y), []).append(e.dxf.get("text", "") or "")
    rows = sorted(below.items(), reverse=True)                      # 구조물에 가까운 줄부터
    assert any("@" in t for t in rows[0][1])                        # 첫 줄 = 철근 체인
    assert all("@" not in t for _, ts in rows[1:3] for t in ts)      # 형상 치수 줄 (그 아래는 길이방향 줄)


def test_free_scale_enlarges_small_sections():
    from drawmatch.drawing.generate import pick_scale
    assert pick_scale(2200, 2560, (120, 120)) == 22                 # 표준(1:25) 대신 1:22
    assert pick_scale(2200, 2560, (120, 120), free=False) == 25
    assert pick_scale(2400, 2400, (120, 120)) == 20                 # 표준이 딱 맞으면 표준


def test_parse_free_scale_instruction():
    r = parse_instructions("단면이 작은건 임의 축척으로 확대")["rules"]
    assert r["scale_free"] is True and r["scale_mode"] == "auto"
    assert parse_instructions("표준 축척만 사용")["rules"]["scale_free"] is False


def test_learn_label_zone_from_vertical_rebar_chain(tmp_path):
    from drawmatch.learn import learn_dxf
    p = _rev5_like_sample(tmp_path / "rev5.dxf")
    doc = ezdxf.readfile(p)
    msp = doc.modelspace()
    # 연직 철근 체인을 구조물에서 36mm(=20+16) 떨어뜨려 둠
    msp.add_linear_dim(base=(-1080, 0), p1=(0, 50), p2=(0, 350), angle=90, dimstyle="일반도면_0030",
                       text="1@300=<>", dxfattribs={"layer": "DIM1"}).render()
    doc.saveas(p)
    assert learn_dxf(p)["learned"]["dim"]["label_zone"] == pytest.approx(16.0, abs=0.5)


def test_rebar_chain_text_is_exact_and_split_when_short(tmp_path):
    """배력근은 설계 간격으로 배치(n@s=L에서 L=n×s, 끝 간격 ≤ s), 짧은 구간 철근 치수는 두 줄(\\X) 표기."""
    import re
    import ezdxf
    from drawmatch.calc import CALCULATORS
    from drawmatch.compliance import check_compliance
    from drawmatch.drawing.generate import generate_drawing
    from drawmatch.drawing.rebar import _dots_along
    dots = _dots_along([(0, 0), (1552, 0)], 250, 0)
    gaps = [b[0] - a[0] for a, b in zip([(0, 0)] + dots, dots + [(1552, 0)])]
    assert max(gaps) <= 250 + 1e-6 and all(abs(g - 250) < 1e-6 for g in gaps[1:-1])
    for k in ("lwall", "platform"):
        Inp, fn = CALCULATORS[k]
        res = generate_drawing(fn(Inp()), tmp_path / f"{k}.dxf")
        for r in res["rebar_dims"]:
            m = re.match(r"(\d+)@(\d+)(?:\\X)?=([\d.]+)", r["text"])
            assert m and int(m[1]) * int(m[2]) == int(m[3].replace(".", "")), r["text"]
    from drawmatch.drawing.generate import Drafter
    dr = Drafter(scale=25)
    dr.hdim(0, 300, 0, 0, text="2@150=300")          # 짧은 구간 → 두 줄
    dr.hdim(300, 2300, 0, 0, text="8@250=2.000")     # 넉넉한 구간 → 한 줄
    texts = [e.dxf.text for e in dr.msp.query("DIMENSION")]
    assert texts == ["2@150\\X=300", "8@250=2.000"]
    assert check_compliance(tmp_path / "platform.dxf")["rate"] == 100.0


# ----------------------------------------------- 서버 없이 불러오기 (브라우저 엔진 = importer.py 규칙 사본)
def test_offline_bundle_in_sync():
    """index.html에 넣은 인식 규칙 사본이 importer.py와 같아야 한다 (다르면 python -m drawmatch.web.offline)."""
    from drawmatch.web.offline import bundle_json, embedded_json
    assert embedded_json() == bundle_json(), "규칙 사본이 낡았습니다: python -m drawmatch.web.offline 실행"


def _run_js_extract(cases):
    """index.html의 ImportEngine.extract를 node로 돌린다."""
    import shutil
    import subprocess
    from drawmatch.web.offline import INDEX, embedded_json
    if not shutil.which("node"):
        pytest.skip("node 없음")
    html = INDEX.read_text("utf-8")
    eng = html.split("// ====================== IMPORT-ENGINE-START", 1)[1].split("// ====================== IMPORT-ENGINE-END", 1)[0]
    js = (f"const B = {embedded_json()};\n//{eng}\nImportEngine.init(B.rules);\n"
          f"const cases = {json.dumps(cases, ensure_ascii=False)};\n"
          "process.stdout.write(JSON.stringify(cases.map(([rows, kind, fb]) => "
          "ImportEngine.extract(rows, kind, fb, B.meta.calculators))));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _norm(r):
    return json.loads(json.dumps(r, ensure_ascii=False, default=str))


def test_offline_engine_matches_python(tmp_path):
    from drawmatch.importer import rows_from_file
    cases = [(rows_from_text(PASTED), "auto", "lwall"),
             (rows_from_text("L형 옹벽\n허용지지력 | 99999 | kN/m2\n벽체 상단 두께 | 250"), "auto", "lwall"),
             (rows_from_text("허용지지력 200"), "auto", "pcbox"),
             (rows_from_text("앞toe 3\nBOX 암거 구조계산\n토피 1,200 mm\n콘크리트 | m3 | 12.5\n이형철근 | kg | 1,250"), "auto", "lwall")]
    for kind in ("lwall", "pcbox", "walkway"):
        s = run_project(kind, {}, tmp_path / kind, total_length_m=30, preview=False)
        rows = rows_from_file(tmp_path / kind / s["files"]["calc_xlsx"])[0] + rows_from_file(tmp_path / kind / s["files"]["boq_xlsx"])[0]
        cases.append((rows, "auto", "lwall"))
    js = _run_js_extract(cases)
    for (rows, kind, fb), j in zip(cases, js):
        p = _norm(extract(rows, kind, fb))
        for k in ("kind", "kind_guess", "kind_score", "load_type", "params", "total_length", "results", "n_rows"):
            assert j[k] == p[k], (k, rows[:3])
    assert js[1]["params"]["qa"]["confidence"] == "check"       # 불일치(상식 범위 밖) 검출도 같게


def test_offline_import_in_browser_without_server(tmp_path):
    """서버가 꺼진 화면(파일로 연 index.html)에서 엑셀·Word를 넣어도 'Failed to fetch' 없이 값이 인식된다."""
    import shutil
    import subprocess
    import zipfile
    from drawmatch.web.offline import INDEX
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("node playwright 없음")
    s = run_project("uflume", {}, tmp_path, total_length_m=30, preview=False)
    xlsx = tmp_path / s["files"]["calc_xlsx"]
    docx = tmp_path / "보고서.docx"
    body = "".join(f"<w:p><w:r><w:t>{l}</w:t></w:r></w:p>" for l in PASTED.replace("\t", " ").splitlines())
    with zipfile.ZipFile(docx, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body>{body}</w:body></w:document>')
    js = """
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const pg = await b.newPage(); const out = [];
  await pg.goto(process.argv[1]); await pg.waitForSelector('#srvBanner');
  await pg.click('nav button[data-page=run]');
  for (const f of process.argv.slice(2)) {
    await pg.evaluate(() => { document.querySelector('#impResult').innerHTML = ''; });
    await pg.setInputFiles('#impFiles', f);
    await pg.waitForSelector('#impApply', { timeout: 15000 });
    out.push(await pg.evaluate(() => ({ text: document.querySelector('#impResult').innerText,
      kind: IMPORT.res.kind, params: Object.fromEntries(Object.entries(IMPORT.res.params).map(([k, v]) => [k, v.value])) })));
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(1); });
"""
    r = subprocess.run(["node", "-e", js, INDEX.as_uri(), str(xlsx), str(docx)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    for g, f in zip(got, (xlsx, docx)):
        py = import_sources([f], "", "auto", "lwall")
        assert "Failed to fetch" not in g["text"] and "직접 인식" in g["text"]
        assert g["kind"] == py["kind"] and g["params"] == {k: v["value"] for k, v in py["params"].items()}
    assert got[0]["kind"] == "uflume" and got[1]["params"]["W_in"] == 1.5
