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


OLD_CALC = """L형 옹벽 구조계산서 (도로)
H(mm)\tt1(mm)\tt2(mm)\tD(mm)\t앞굽(mm)
4500\t300\t450\t500\t0
뒷굽 길이\t1,500\tmm
벽체 주철근\tH22@250
뒷굽 주철근 D19@200 , 배력철근 D13@250
허용지지력 qa = 250 kN/m2
전도 안전율\t1.65\t>2.0\tN.G
벽 기준 높이 3.9 m"""


def test_import_table_rebar_heel_and_dimension_check(tmp_path, monkeypatch):
    """표(머리글+값 줄)·철근 표기(H→D)·뒷굽→저판 폭 유도, 전체 치수 정합성, 기존 N.G 줄 인식."""
    monkeypatch.setenv("DRAWMATCH_WORKSPACE", str(tmp_path))
    r = extract(rows_from_text(OLD_CALC))
    p = {k: v["value"] for k, v in r["params"].items()}
    assert (p["H"], p["t_top"], p["t_bot"], p["D"], p["toe"]) == (4.5, 0.3, 0.45, 0.5, 0.0)
    assert (p["stem_bar"], p["stem_spacing"], p["heel_bar"], p["dist_spacing"]) == ("D22", 250, "D19", 250)
    assert p["B"] == pytest.approx(1.95) and r["params"]["B"]["confidence"] == "derived"
    assert r["dims"]["ok"] and r["dims"]["found"] >= 6 and r["dims"]["derived"] == ["B"]
    assert len(r["ng_rows"]) == 1 and any(u["label"].startswith("벽 기준 높이") for u in r["unmatched"])
    # 저판 폭이 따로 적혀 있는데 앞굽+벽체+뒷굽과 다르면 불일치로 잡는다
    bad = extract(rows_from_text(OLD_CALC + "\n저판 폭 B = 2.5 m"))
    assert not bad["dims"]["ok"] and any("≠" in c["detail"] for c in bad["dims"]["checks"])


def test_import_learns_user_label(tmp_path, monkeypatch):
    from drawmatch.importer import learn_alias
    monkeypatch.setenv("DRAWMATCH_WORKSPACE", str(tmp_path))
    assert "H" not in extract(rows_from_text("L형 옹벽\n벽 기준 높이 3.9 m"))["params"]
    learn_alias("벽 기준 높이", "H", "lwall")
    r = extract(rows_from_text("L형 옹벽\n벽 기준 높이 4,100 mm"))
    assert r["params"]["H"]["value"] == 4.1 and "학습" in r["params"]["H"]["note"]
    assert "H" not in extract(rows_from_text("U형 수로\n벽 기준 높이 3.9 m"))["params"]   # 다른 형식엔 적용 안 함


def test_auto_revise_fixes_stability_then_section():
    from drawmatch.revise import auto_revise
    from drawmatch.calc.calc_meta import site_keys
    p = {"H": 4.5, "B": 2.0, "stem_spacing": 300, "heel_bar": "D13"}
    r = auto_revise("lwall", p)
    assert not r["ok_before"] and r["ok_after"] and r["count_ng_after"] == 0
    ch = {c["key"]: c for c in r["changes"]}
    assert ch["B"]["after"] > 2.0                                        # 안정: 저판 폭 증가
    assert {"stem_bar", "stem_spacing"} & set(ch)                       # 단면: 벽체 철근 보강
    phases = [s["phase"] for s in r["steps"]]
    assert phases == sorted(phases, key=lambda x: x.startswith("4"))    # 3.안정 → 4.단면 순서
    assert all(r["params_after"][k] == r["params_before"][k] for k in site_keys("lwall"))
    assert auto_revise("lwall", {})["revised"] is False                 # O.K면 그대로


def test_auto_revise_keeps_site_values_and_reports_unresolved():
    from drawmatch.revise import auto_revise
    r = auto_revise("vwall", {"H": 4.5, "De": 4.0})
    assert r["params_after"]["De"] == 4.0                               # 근입깊이는 현장값 — 안 바꿈
    assert r["unresolved"] and "현장값" in r["unresolved"][0]["reason"]
    assert any(c["check"] for c in r["changes"])                        # 파일 규격·간격 변경은 확인 표시


def test_run_project_auto_fix_writes_revised_set(tmp_path):
    import openpyxl
    s = run_project("lwall", {"H": 4.5, "B": 2.0, "stem_spacing": 300}, tmp_path, preview=False, auto_fix=True)
    f = s["files"]
    assert s["calc"]["summary"]["ok"] and s["revision"]["revised"]
    assert f["calc_xlsx"].endswith("_수정본.xlsx") and f["calc_xlsx_original"].endswith("_원본.xlsx")
    assert f["dxf"].endswith("_수정본.dxf") and f["boq_xlsx"].endswith("_수정본.xlsx")
    wb = openpyxl.load_workbook(tmp_path / f["calc_xlsx"])
    assert "수정내역" in wb.sheetnames and "수정본" in str(wb["표지"]["B4"].value)
    assert s["match"]["rate"] == 100.0                                  # 수정본 도면·계산서 일치
    ok = run_project("lwall", {}, tmp_path / "ok", preview=False, auto_fix=True)
    assert ok["revision"] is None and not ok["files"]["calc_xlsx_original"]


def test_api_auto_fix_and_learn(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from drawmatch.web.app import app
    monkeypatch.setenv("DRAWMATCH_WORKSPACE", str(tmp_path))
    c = TestClient(app)
    s = c.post("/api/run", json={"kind": "lwall", "params": {"H": 4.5, "B": 2.0}, "auto_fix": True}).json()
    assert s["revision"]["revised"] and s["calc"]["summary"]["ok"]
    assert c.post("/api/import/learn", json={"label": "벽 기준 높이", "key": "H", "kind": "lwall"}).status_code == 200
    assert c.post("/api/import/learn", json={"label": "x", "key": "없는키", "kind": "lwall"}).status_code == 400
    r = c.post("/api/import", data={"text": OLD_CALC, "kind": "auto"}).json()
    assert r["params"]["H"]["value"] == 4.5 and r["dims"]["derived"] == ["B"]


COUNTERFORT_ROWS = """1. 설 계 조 건
2부벽식 프리캐스트 옹벽
옹벽높이(H) = | 6.000 | m, 기 초 폭(B) = | 5.000 | m, 옹벽연장(L) = | 2.000 | m
배면높이 = | 3.000 | m, 배면경사 = 1 : | 1.5
1) 콘크리트 단위중량 (Υc) | : | 24.500 | kN/m³
2) 뒷채움 흙의 내부마찰각 (1) | : | 35.0 | °
1) 뒷채움 흙의 단위중량 (Υt1) | : | 20.000 | kN/m³
6) 기초지반의 마찰계수 (tanφB) | 0.431 | (흙과 콘크리트)
7) 기초지반의 점착력 (C) | : | 0.000
1) 과재 사하중(qd) | : | 0.000 | KN/㎡
2) 과재 활하중(ql) | : | 13.000 | KN/㎡
q 1: | 0.000 | KN/㎡ 부벽두께 : | 0.300 | m
q 2: 13.000 | KN/㎡ 부벽간격 : | 1.000 | m
0.150 | 1.300 | 3.550
1.700 (PC 구간) | 3.300 | (현타 구간)
구 분 | D | H | L | E
COMB1 | 1.2 | 1.6 | 1.6
1) 활 동
안전율 (F.S) = Hu / ΣH | = | 1.388 | < | 1.5 | --- | N.G
qmax | = | 299.632 | kN/m² ( 앞 굽 )
qmin | = | 9.140 | kN/m² ( 뒷 굽 )
qmax = | 299.632 | ≤qa | = | 600.000 | --- | O.K
과재하중 | 2.340 | 2.190 | 5.125
5.1 벽 체
B(mm) | H(mm) | d(mm) | 피복(mm) | Mu(kN.m) | Vu(kN) | Mo(kN.m)
1000.0 | 150.0 | 100.0 | 50.0 | 9.504 | 47.520 | 5.940
1 단 | : H | 13 | - | C.T.C 125 | = | 1,013.416
5.2 기 초
B(mm) | H(mm) | d(mm) | 피복(mm) | Mu(kN.m) | Vu(kN) | Mo(kN.m)
1000.0 | 500.0 | 420.0 | 80.0 | 38.486 | 192.430 | 22.865
1 단 | : H | 16 | - | C.T.C 125 | = | 1,588.456
1 단 | : H | 25 | - | C.T.C 125 | = | 4,053.656
5.4 활동방지벽
B(mm) | H(mm) | d(mm) | 피복(mm) | Mu(KN∙m) | Vu(kN) | Mo(KN∙m)
1000.0 | 400.0 | 320.0 | 80.0 | 29.899 | 119.595 | 24.411
1 단 | : H | 16 | - | C.T.C 125 | = | 1,588.456
5.6 배력철근 산정
ⅰ.벽체
Used As | : | H13 - | C.T.C 250 | = | 506.80 | mm²(배면)"""


def test_import_counterfort_calc_layout(tmp_path, monkeypatch):
    """2부벽식 PC 옹벽 계산서 양식: 한 줄 여러 라벨, 띄어 쓴 라벨, 목록 번호 무시, 경사 1:n, 사·활하중 합,
    단원 제목으로 철근 부위, 단면 제원표 두께·피복, 치수 체인(벽체|부벽|나머지), 참고 치수. 오인식 방지 포함."""
    monkeypatch.setenv("DRAWMATCH_WORKSPACE", str(tmp_path))
    r = extract(COUNTERFORT_ROWS.splitlines(), kind="lwall")      # L형으로 직접 지정해도 읽힌다
    p = {k: v["value"] for k, v in r["params"].items()}
    assert r["kind"] == "lwall" and r["kind_guess"] == "cfwall"
    assert (p["H"], p["B"], p["length"]) == (6.0, 5.0, 2.0)
    assert p["beta"] == pytest.approx(33.69, abs=0.01) and p["phi"] == 35.0 and p["gamma"] == 20.0
    assert p["mu"] == 0.431 and p["c"] == 0.0 and p["q"] == 13.0 and p["qa"] == 600.0
    assert (p["t_top"], p["t_bot"], p["toe"], p["D"]) == (0.15, 0.15, 0.0, 0.5)    # D(고정하중) 표·(앞굽) 설명 무시
    assert (p["cover_exposed"], p["cover_soil"]) == (50.0, 80.0)
    assert (p["stem_bar"], p["stem_spacing"]) == ("D13", 125.0)
    assert (p["heel_bar"], p["heel_spacing"]) == ("D25", 125.0)                     # 지배 단면(철근량 큰 쪽)
    assert (p["dist_bar"], p["dist_spacing"]) == ("D13", 250.0)                     # 배력철근 > 벽체 소제목
    ref = {x["key"]: x["value"] for x in r["dims"]["reference"]}
    assert ref == {"__cf_t": 0.3, "__cf_s": 1.0, "__key_t": 0.4, "__cf_len": 1.3, "__pc_len": 1.7,
                   "__cip_len": 3.3, "__qd": 0.0, "__ql": 13.0}
    assert r["dims"]["ok"] and r["dims"]["found"] == r["dims"]["total"]
    assert r["results"]["fs_sl"]["value"] == 1.388 and r["results"]["qmax"]["value"] == 299.632
    assert "total" not in r["results"] and len(r["ng_rows"]) == 1


def test_pdf_lines_merge_offset_values(tmp_path):
    """값과 라벨의 글자 높이가 조금 달라도 같은 줄로 묶는다 (PDF 계산서)."""
    import fitz
    from drawmatch.importer import pdf_lines
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((60, 110), "Height(H) =", fontsize=9)
    pg.insert_text((150, 109.4), "3.000", fontsize=9.5)
    pg.insert_text((200, 110), "m", fontsize=9)
    pg.insert_text((60, 130), "Width(B) =", fontsize=9)
    assert pdf_lines(pg)[0].replace(" ", "") == "Height(H)=|3.000|m"


# ---------------------------------------------------------------- 2부벽식 옹벽 (시행쐐기법)
from drawmatch.calc.cfwall import CFWallInput, Ground, calc_cfwall, trial_wedge  # noqa: E402


def test_trial_wedge_matches_coulomb_and_mononobe():
    """수평 지표·연직 벽: 시행쐐기 최대값 = 쿨롱 Ka (상시), 모노노베-오카베 KAE (지진시)."""
    phi, dl = 30.0, 20.0
    p, d = math.radians(phi), math.radians(dl)
    ka_c = math.cos(p) ** 2 / (math.cos(d) * (1 + math.sqrt(math.sin(p + d) * math.sin(p) / math.cos(d))) ** 2)
    gr = Ground(H=5.0, x0=0.0, n=0.0, hs=0.0)
    w = trial_wedge(gr, 0.0, 0.0, 18.0, 0.0, phi, dl)
    assert w["K"] == pytest.approx(ka_c, rel=0.005)
    assert phi < w["alpha"] < 45 + phi / 2                          # δ>0 이면 45+φ/2 보다 완만
    we = trial_wedge(gr, 0.0, 0.0, 18.0, 0.0, phi, dl, kh=0.15)
    assert we["K"] == pytest.approx(kae_mononobe(phi, 0.15, 0.0, dl), rel=0.01)
    # 상재하중은 쐐기 중량에 포함 → 토압 증가
    assert trial_wedge(gr, 0.0, 0.0, 18.0, 10.0, phi, dl)["P"] > w["P"]


def test_cfwall_hand_calc_vs_existing_report():
    """2부벽식 H3.0 기존 계산서(시행쐐기법) 값과 대조 — 같은 δ를 쓰면 토압·안정 결과가 몇 % 안에서 맞는다."""
    r = calc_cfwall(CFWallInput(delta_n=24.849, delta_e=28.149))
    k = r["key_results"]
    wn, we = k["wedge_normal"], k["wedge_seismic"]
    assert wn["H"] == pytest.approx(4.4, abs=0.01)                  # 가상배면 높이 H' = 3.0 + 2.1/1.5
    assert wn["Ph"] == pytest.approx(72.019, rel=0.04) and wn["Pv"] == pytest.approx(33.299, rel=0.04)
    assert wn["K"] == pytest.approx(0.410, rel=0.04)
    assert we["Ph"] == pytest.approx(78.602, rel=0.03) and we["Pv"] == pytest.approx(42.011, rel=0.03)
    sn, se = k["stability_normal"], k["stability_seismic"]
    assert sn["fs_ot"] == pytest.approx(3.001, rel=0.05) and sn["qmax"] == pytest.approx(147.986, rel=0.03)
    assert sn["fs_sl_no_key"] == pytest.approx(1.322, rel=0.05) and sn["fs_sl"] == pytest.approx(1.926, rel=0.05)
    assert se["e"] == pytest.approx(0.604, rel=0.03) and se["fs_ot"] == pytest.approx(1.687, rel=0.03)
    items = {i["name"]: i["value"] for s in r["sections"] for i in s["items"]}
    conc = sum(v for n, v in items.items() if n.startswith("자중 "))
    assert conc == pytest.approx(34.644, rel=0.01)                  # 옹벽 구체 자중 (부벽 ×tc/s)
    assert r["summary"]["ok"]


def test_cfwall_detects_ng():
    """저판 폭이 좁으면 안정 N.G, 부벽 철근이 모자라면 부벽 휨 N.G, 활동방지벽 없으면 활동 N.G."""
    r = calc_cfwall(CFWallInput(B=1.6, cf_len=0.5, key_x=0.9))
    assert any(c["section"] == "안정 검토" for c in r["summary"]["ng"])
    r2 = calc_cfwall(CFWallInput(H=6, B=5.0, t_wall=0.15, D=0.5, cf_t=0.3, cf_len=1.3, cf_h=4.25, key_x=2.7,
                                 cf_bar="D13", cf_n=1))
    assert any(c["name"].startswith("[부벽] 휨강도") for c in r2["summary"]["ng"])
    r3 = calc_cfwall(CFWallInput(key_h=0.0))
    names = [c["name"] for c in r3["summary"]["ng"]]
    assert "[상시] 활동 안전율" in names
    with pytest.raises(ValueError, match="부벽 높이"):
        calc_cfwall(CFWallInput(cf_h=3.0))


def test_cfwall_project_drawing_and_boq(tmp_path):
    """도면 표준 적용률·도면↔계산서 일치 100%, 내역 콘크리트에 부벽 체적 포함, 자동 수정 동작."""
    s = run_project("cfwall", {}, tmp_path, total_length_m=40, preview=False)
    assert s["calc"]["summary"]["ok"]
    assert s["compliance"]["rate"] == 100.0 and s["match"]["rate"] == 100.0
    g = s["calc"]["geometry"]
    q = s["quantities"]
    assert g["n_cf"] == 2
    assert g["extra_concrete_m3"] == pytest.approx(0.5 * 1.6 * 0.58 * 0.2 * 2)
    from drawmatch.drawing.rebar import section_area
    assert q["per_pc"]["concrete_m3"] == pytest.approx(section_area(g) / 1e6 * 2.0 + g["extra_concrete_m3"])
    marks = {b["mark"]: b for b in q["bars"]}
    assert marks["C1"]["count"] == 4 and marks["W1"]["bar"] == "D13"      # 부벽 2개 × 2개
    doc = ezdxf.readfile(tmp_path / s["files"]["dxf"])
    texts = [e.dxf.text for e in doc.modelspace().query("TEXT")]
    assert any("2부벽식 옹벽 일반도" in t for t in texts)
    rv = run_project("cfwall", {"D": 0.25, "base_bar": "D13"}, tmp_path / "fix", total_length_m=10,
                     preview=False, auto_fix=True)
    assert rv["revision"]["revised"] and rv["revision"]["ok_after"]


def test_import_counterfort_report_as_cfwall(tmp_path, monkeypatch):
    """부벽식 계산서는 2부벽식 옹벽으로 인식 — 벽체 두께·부벽 치수·배면 경사·자중 표 치수·부벽 철근 개수."""
    monkeypatch.setenv("DRAWMATCH_WORKSPACE", str(tmp_path))
    rows = COUNTERFORT_ROWS.splitlines() + [
        "② 4.250 | × 1.300 | × 1/2 x | 0.300 | = | 0.829 | 24.500 | 20.311 | 1.564",
        "④ 0.250 | × 0.250 | × 1/2 x | 0.700 | = | 0.022 | 24.500 | 0.539 | 0.042",
        "⑤ (0.500 | + | 0.700) × 1/2 x | 0.150 | = | 0.090 | 24.500 | 2.205 | 0.170",
        "⑥ 0.400 | × 0.500 | = | 0.200 | 24.500 | 4.900 | 0.377",
        "2.700 | 0.400 | 1.900",
        "1 단 | : H | 25 | - | 3 EA | = | 1,520.121 ㎟",
        "2 단 | : H | 0 | - | EA | = | 0.000 | ㎟"]
    r = extract(rows)
    p = {k: v["value"] for k, v in r["params"].items()}
    assert r["kind"] == "cfwall"
    assert (p["H"], p["B"], p["t_wall"], p["D"]) == (6.0, 5.0, 0.15, 0.5)
    assert (p["cf_t"], p["cf_s"], p["cf_len"], p["cf_h"]) == (0.3, 1.0, 1.3, 4.25)
    assert (p["key_x"], p["key_t"], p["key_h"], p["haunch"]) == (2.7, 0.4, 0.5, 0.25)
    assert (p["cap_w"], p["cap_h1"], p["cap_h2"], p["pc_len"]) == (0.15, 0.7, 0.5, 1.7)
    assert p["slope_n"] == pytest.approx(1.5, abs=0.001) and p["q"] == 13.0
    assert (p["wall_bar"], p["base_bar"], p["cf_bar"], p["cf_n"]) == ("D13", "D25", "D25", 3)
    assert "t_top" not in p and "stem_bar" not in p
    assert r["dims"]["ok"] and r["dims"]["found"] == r["dims"]["total"]
    calc_cfwall(CFWallInput.from_dict(p))                               # 불러온 값으로 바로 계산 가능


# ---------------------------------------------------------------- HOLD 게이트 · 설계 입력 · 오류 사례
STARTER_INPUT = {"project": "IH-DEMO", "revision": "REV00", "type": "H_PILE_PC_WALL",
                 "geometry": {"height_mm": 3000, "width_mm": 1990, "thickness_mm": 300, "joint_mm": 10,
                              "pile_spacing_mm": 4000},
                 "density_kg_m3": 2400, "soil": {"spt_n": 10, "friction_angle_deg": None},
                 "pile": {"section": "H-350x350x12x19", "embedment_mm": None},
                 "concrete_strength_mpa": None, "rebar_strength_mpa": None, "code_edition": None}


def test_gate_always_hold_and_approve_blocked(tmp_path):
    """모든 결과는 HOLD, 승인 출력은 항상 차단. 계산서에 HOLD 시트, 도면에 HOLD 주기, DXF는 AC1015 + 감사."""
    from openpyxl import load_workbook
    from drawmatch.gate import approve
    s = run_project("lwall", {}, tmp_path, preview=False)
    g = s["gate"]
    assert g["status"] == "HOLD" and g["approval_allowed"] is False and "시공 사용 금지" in g["stamp"]
    assert any("현장값 미확인" in x for x in g["input_hold"]) and g["limitations"] and g["verify"]
    with pytest.raises(RuntimeError, match="승인 출력 차단"):
        approve(s)
    wb = load_workbook(tmp_path / s["files"]["calc_xlsx"])
    assert "HOLD" in wb.sheetnames and any("HOLD" in str(c.value) for row in wb.worksheets[0].iter_rows() for c in row)
    assert s["dxf_check"]["ok"] and s["dxf_check"]["version"] == "AC1015" and s["dxf_check"]["codepage"] == "ANSI_949"
    doc = ezdxf.readfile(tmp_path / s["files"]["dxf"])
    assert doc.dxfversion == "AC1015"
    assert any("HOLD" in e.dxf.text for e in doc.modelspace().query("TEXT"))


def test_verify_dxf_detects_broken_file(tmp_path):
    from drawmatch.drawing.generate import verify_dxf
    bad = tmp_path / "bad.dxf"
    bad.write_text("0\nSECTION\n2\nENTITIES\n", "utf-8")
    r = verify_dxf(bad)
    assert r["ok"] is False and r["version"] is None


def test_design_input_json_nulls_go_to_hold(tmp_path):
    """스타터 양식 JSON: mm→m, 밀도→단위중량, null은 기본값 예비 계산 + HOLD, N값만으로 φ 확정 금지, 미사용 항목 보고."""
    from drawmatch.design_input import from_design_input
    kind, p, info = from_design_input(STARTER_INPUT)
    assert kind == "vwall" and (p["H"], p["tp"], p["spacing"], p["N"]) == (3.0, 0.3, 4.0, 10.0)
    assert p["pile"] == "H-350x350x12x19" and p["gamma_c"] == pytest.approx(23.54, abs=0.01)
    assert p["phi"] is None and p["De"] is None and p["fck"] is None and p["project"] == "IH-DEMO REV00"
    assert info["unused"] == ["geometry.width_mm", "geometry.joint_mm"]
    s = run_project(kind, p, tmp_path, preview=False)
    hold = "\n".join(s["gate"]["input_hold"])
    assert "기본값 6.0 으로 예비 계산: H-PILE 근입깊이" in hold and "N값만으로" in hold and "code_edition" in hold
    assert s["calc"]["inputs"]["pile"] == "H-350x350x12x19"
    # 알 수 없는 형식은 거부
    with pytest.raises(ValueError, match="알 수 없는 구조물 type"):
        from_design_input(dict(STARTER_INPUT, type="BRIDGE"))


def test_design_input_cli_and_api(tmp_path):
    from fastapi.testclient import TestClient
    from drawmatch.cli import main
    from drawmatch.web import app as appmod
    f = tmp_path / "in.json"
    f.write_text(json.dumps(STARTER_INPUT), "utf-8")
    assert main(["run", "--params", str(f), "--out", str(tmp_path / "o"), "--no-preview"]) in (None, 0)
    assert list((tmp_path / "o").glob("직벽식옹벽_*.dxf"))
    appmod.PROJECTS = tmp_path / "p"
    r = TestClient(appmod.app).post("/api/run", json={"design_input": STARTER_INPUT}).json()
    assert r["kind"] == "vwall" and r["gate"]["status"] == "HOLD"


def test_lessons_spaced_repetition_and_drill(tmp_path):
    """오류 사례: 과거 오인식으로 시작, 간격 반복(맞힘 3→7일, 틀림 1일), 재발 연습, 라벨 학습·자동 수정 자동 기록."""
    from drawmatch import lessons as L
    from drawmatch.importer import learn_alias
    assert {x["id"] for x in L.load()} >= {"imp-rebar-h", "imp-load-table", "geo-n-only"}
    assert all(d["ok"] for d in L.drill())                       # 과거 오인식이 재발하지 않는다
    x = L.review("imp-rebar-h", True, today="2026-01-01")
    assert x["next_review"] == "2026-01-04"
    x = L.review("imp-rebar-h", True, today="2026-01-04")
    assert x["next_review"] == "2026-01-11"
    x = L.review("imp-rebar-h", False, today="2026-01-11")
    assert x["level"] == 0 and x["next_review"] == "2026-01-12"
    assert "imp-rebar-h" not in {d["id"] for d in L.due(today="2026-01-11")}
    # 재발 검출: 기대값을 틀리게 바꾼 사례는 X
    ls = L.load()
    ls[0]["probe"]["expect"]["H"] = 13.0
    L.save(ls)
    assert not next(d for d in L.drill() if d["id"] == ls[0]["id"])["ok"]
    learn_alias("벽 높이(m)", "H", "lwall")
    assert any(x["source"] == "learn_alias" and x["answer"] == "H" for x in L.load())
    run_project("lwall", {"H": 6.0, "B": 2.0}, tmp_path / "rv", preview=False, auto_fix=True)
    rv = [x for x in L.load() if x.get("source") == "revise"]
    assert rv and rv[0]["category"] == "계산" and "N.G" in rv[0]["case"]
    run_project("lwall", {"H": 6.0, "B": 2.0}, tmp_path / "rv2", preview=False, auto_fix=True)
    assert len([x for x in L.load() if x.get("source") == "revise"]) == 1           # 같은 N.G → 재발 1건
    from drawmatch.cli import main
    assert main(["lessons", "--drill"]) == 1                                    # 재발 있으면 종료코드 1
