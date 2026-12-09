"""DXF → PNG/SVG 미리보기 렌더링 (ezdxf drawing add-on)."""
from __future__ import annotations

from pathlib import Path

import ezdxf
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from ezdxf.addons.drawing import Frontend, RenderContext  # noqa: E402
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration  # noqa: E402
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend  # noqa: E402

_FONT_CACHE_READY = False


def _ensure_fonts():
    global _FONT_CACHE_READY
    if not _FONT_CACHE_READY:
        try:
            from ezdxf.fonts import fonts
            fonts.build_system_font_cache()
        except Exception:
            pass
        _FONT_CACHE_READY = True


def _split_dim_text_preview(doc, msp):
    """치수 문자 '2@250\\X=535'(CAD: 치수선 위/아래 두 줄)를 미리보기에서도 위/아래로 보이게."""
    import math
    for e in msp.query("DIMENSION"):
        if "\\X" not in (e.dxf.get("text", "") or ""):
            continue
        blk = doc.blocks.get(e.dxf.get("geometry", "")) if e.dxf.get("geometry") else None
        if blk is None:
            continue
        for t in blk.query("MTEXT"):
            if "\\X" not in t.text:
                continue
            ang = math.radians(t.dxf.get("rotation", 0.0))
            gap = t.dxf.char_height * 0.45
            nx, ny = -math.sin(ang), math.cos(ang)
            t.text = t.text.replace("\\X", "\\P")
            t.dxf.attachment_point = 5          # 가운데 → 첫 줄은 치수선 위, 둘째 줄은 아래
            ins = t.dxf.insert
            t.dxf.insert = (ins.x - nx * gap, ins.y - ny * gap, ins.z)


def render_dxf(dxf_path: str | Path, out_path: str | Path, dpi: int = 150, dark: bool = False) -> Path:
    """DXF를 PNG 또는 SVG(확장자로 결정)로 저장."""
    _ensure_fonts()
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    _split_dim_text_preview(doc, msp)
    fig = plt.figure(figsize=(16.54, 11.69))
    ax = fig.add_axes([0, 0, 1, 1])
    ctx = RenderContext(doc)
    cfg = Configuration(
        background_policy=BackgroundPolicy.BLACK if dark else BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.COLOR,
        lineweight_scaling=0.6,
    )
    Frontend(ctx, MatplotlibBackend(ax), config=cfg).draw_layout(msp, finalize=True)
    out_path = Path(out_path)
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    return out_path
