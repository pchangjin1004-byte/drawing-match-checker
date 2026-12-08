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


def render_dxf(dxf_path: str | Path, out_path: str | Path, dpi: int = 150, dark: bool = False) -> Path:
    """DXF를 PNG 또는 SVG(확장자로 결정)로 저장."""
    _ensure_fonts()
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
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
