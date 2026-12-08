import math

import pytest

from drawmatch.calc import CALCULATORS, CPoleInput, PCBoxInput, PlatformInput, VWallInput, WalkwayInput
from drawmatch.calc import calc_cpole, calc_pcbox, calc_platform, calc_vwall, calc_walkway
from drawmatch.calc.calc_meta import site_keys
from drawmatch.calc.frame import Frame, member_extremes
from drawmatch.calc.piles import HelicalSpec, chang_free_head, helical_capacity, nq_bearing
from drawmatch.project import run_project
from drawmatch.quantity import compute_quantities

NEW = ["pcbox", "vwall", "cpole", "walkway", "platform"]


# ------------------------------------------------------------- 해석 기초 (손계산 대조)
def test_closed_frame_corner_moment():
    E, t, L, w = 3e7, 0.3, 2.0, 10.0
    f = Frame()
    f.member("bot", (0, 0), (L, 0), E, t, t ** 3 / 12, w, w)
    f.member("r", (L, 0), (L, L), E, t, t ** 3 / 12)
    f.member("top", (L, L), (0, L), E, t, t ** 3 / 12, w, w)
    f.member("l", (0, L), (0, 0), E, t, t ** 3 / 12)
    f.support(0, True, True)
    f.support(f.node(L, 0), False, True)
    ex = member_extremes(f.solve()["members"]["top"])
    assert ex["M_start"] == pytest.approx(w * L ** 2 / 24, rel=1e-3)
    assert ex["M_mid"] == pytest.approx(-(w * L ** 2 / 8 - w * L ** 2 / 24), rel=1e-3)


def test_chang_ground_load():
    beta, ei, H = 0.5, 1e4, 10.0
    r = chang_free_head(H, 0.0, ei, beta)
    assert r["Mmax"] == pytest.approx(0.3224 * H / beta, rel=1e-3)
    assert r["d_top"] == pytest.approx(H / (2 * ei * beta ** 3), rel=1e-9)


def test_helical_single_helix_hand_calc():
    hp = HelicalSpec(helix=(300.0,), length=6.0)
    cap = helical_capacity(hp, gamma=18, phi=30, c=0)
    a = math.pi / 4 * (0.3 ** 2 - 0.0891 ** 2)
    assert cap["Qu_comp"] == pytest.approx(a * 18 * 6 * nq_bearing(30), rel=1e-6)
    assert cap["Qa_comp"] == pytest.approx(min(cap["Qu_comp"] / 2, cap["P_steel"]))


# ------------------------------------------------------------- 형식별
def test_pcbox_symmetry_and_rail_heavier():
    road = calc_pcbox(PCBoxInput(load_type="road", P_live=96))
    rail = calc_pcbox(PCBoxInput(load_type="rail", P_live=220))
    assert rail["key_results"]["envelope"]["top"][0] > road["key_results"]["envelope"]["top"][0]
    assert [s["no"] for s in road["sections"]] == ["1", "2", "3", "4"]


def test_pcbox_uplift_checked_with_groundwater():
    r = calc_pcbox(PCBoxInput(hw=2.0, Hc=0.3))
    assert any("부상" in c["name"] for s in r["sections"] for c in s["checks"])


def test_vwall_short_embedment_ng():
    r = calc_vwall(VWallInput(De=3.0))
    assert any("βDe" in c["name"] for c in r["summary"]["ng"])
    assert calc_vwall(VWallInput(De=6.0, N=10))["summary"]["ok"]


def test_cpole_helical_rescues_block():
    block = calc_cpole(CPoleInput(use_helical=False))
    assert any("전도" in c["name"] for c in block["summary"]["ng"])
    piles = calc_cpole(CPoleInput(use_helical=True))
    names = [c["name"] for s in piles["sections"] for c in s["checks"]]
    assert any("인발" in n for n in names) and any("압축" in n for n in names)
    assert piles["summary"]["ok"]


def test_walkway_anchor_ng_when_overloaded():
    ok = calc_walkway(WalkwayInput())
    ng = calc_walkway(WalkwayInput(q_crowd=6.0))
    assert ok["summary"]["ok"]
    assert any("앵커" in c["name"] or "상호작용" in c["name"] for c in ng["summary"]["ng"])


def test_platform_helical_replaces_bearing():
    r = calc_platform(PlatformInput(platform_type="low", H=1.0))
    assert r["title"].startswith("저상홈")
    s3 = r["sections"][2]
    assert not any("지지력" in c["name"] for c in s3["checks"])
    assert r["sections"][-1]["title"] == "헬리컬파일 검토"
    r2 = calc_platform(PlatformInput(use_helical=False))
    assert any("지지력" in c["name"] for c in r2["sections"][2]["checks"])


def test_pcbox_quantity_subtracts_hole():
    r = calc_pcbox(PCBoxInput(Wi=2.0, Hi=2.0, tt=0.25, tb=0.3, tw=0.25, haunch=0.0, length=1.0))
    q = compute_quantities(r, 1.0)
    assert q["area_m2"] == pytest.approx(2.5 * 2.55 - 2.0 * 2.0, rel=1e-6)


def test_cpole_quantity_counts_sites():
    q = compute_quantities(calc_cpole(CPoleInput()), 7)
    assert q["n_pc"] == 7 and q["unit"] == "개소"
    assert next(i for i in q["items"] if i["key"] == "helical")["qty"] == 28


@pytest.mark.parametrize("kind", list(CALCULATORS))
def test_confirmed_site_values_clear_flags(kind):
    Inp, fn = CALCULATORS[kind]
    assert fn(Inp())["needs_input"]
    assert fn(Inp.from_dict({"confirmed": site_keys(kind)}))["needs_input"] == []


@pytest.mark.parametrize("kind", NEW)
def test_pipeline_100_percent(tmp_path, kind):
    s = run_project(kind, {}, tmp_path / kind, total_length_m=10, preview=False)
    assert s["compliance"]["rate"] == 100.0, [c for c in s["compliance"]["checks"] if not c["ok"]]
    assert s["match"]["rate"] == 100.0, [i for i in s["match"]["items"] if not i["ok"]]
    assert (tmp_path / kind / s["files"]["dxf"]).exists()
    assert s["quantities"]["total"] > 0


@pytest.mark.parametrize("kind,bad", [
    ("lwall", {"H": 0}), ("lwall", {"t_top": 0.9, "t_bot": 0.5}), ("uflume", {"W_in": -1}),
    ("pcbox", {"haunch": 5.0}), ("vwall", {"phi": 60}), ("cpole", {"hp_count": 1}),
    ("walkway", {"main_bar": "D99"}), ("platform", {"load_type": "air"}),
])
def test_bad_input_gives_clear_message(kind, bad):
    Inp, fn = CALCULATORS[kind]
    with pytest.raises(ValueError, match="입력값 오류"):
        fn(Inp.from_dict(bad))


def test_instruction_layer_map_creates_layer(tmp_path):
    import ezdxf
    from drawmatch.learn import build_profile
    prof, _ = build_profile([], "치수 레이어 = D-DIM")
    s = run_project("lwall", {}, tmp_path, total_length_m=10, preview=False, profile=prof)
    doc = ezdxf.readfile(tmp_path / s["files"]["dxf"])
    assert "D-DIM" in doc.layers
    assert any(e.dxf.layer == "D-DIM" for e in doc.modelspace().query("DIMENSION"))
    assert s["compliance"]["rate"] == 100.0
