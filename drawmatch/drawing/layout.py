"""철근 라벨 자동 배치 — 지시선이 치수선·치수 문자·다른 라벨과 겹치지 않는 위치를 고른다.

후보 위치(격자)마다 비용을 numpy로 한 번에 계산한다.
- 라벨 상자가 치수 띠·다른 라벨·콘크리트 선·철근과 겹치면 제외
- 지시선이 치수선(문자 포함 띠)을 지나면 큰 비용, 치수보조선·다른 지시선은 중간, 길이는 작은 비용
"""
from __future__ import annotations

import numpy as np
from matplotlib.path import Path as MPath

W_DIM, W_EXT, W_LEADER, W_LABEL, W_OUTLINE, W_BAR = 1000.0, 120.0, 400.0, 1000.0, 15.0, 8.0


def _ccw(ax, ay, bx, by, cx, cy):
    return (cy - ay) * (bx - ax) - (by - ay) * (cx - ax)


def seg_cross(p1, p2, segs):
    """선분 p1→p2 (각각 (N,2)) 와 segs (M,4) 의 교차 여부 (N,M)."""
    if len(segs) == 0:
        return np.zeros((len(p1), 0), bool)
    ax, ay = p1[:, 0:1], p1[:, 1:2]
    bx, by = p2[:, 0:1], p2[:, 1:2]
    cx, cy, dx, dy = (segs[:, i][None, :] for i in range(4))
    d1 = _ccw(cx, cy, dx, dy, ax, ay)
    d2 = _ccw(cx, cy, dx, dy, bx, by)
    d3 = _ccw(ax, ay, bx, by, cx, cy)
    d4 = _ccw(ax, ay, bx, by, dx, dy)
    return (d1 * d2 < 0) & (d3 * d4 < 0)


def box_hits_segs(boxes, segs):
    """상자 (N,4: x0,y0,x1,y1) 가 선분 (M,4) 과 겹치는지 (N,) — 끝점 포함 또는 변 교차."""
    if len(segs) == 0:
        return np.zeros(len(boxes), bool)
    x0, y0, x1, y1 = (boxes[:, i][:, None] for i in range(4))
    hit = np.zeros((len(boxes), len(segs)), bool)
    for px, py in ((segs[:, 0], segs[:, 1]), (segs[:, 2], segs[:, 3])):
        hit |= (px[None] >= x0) & (px[None] <= x1) & (py[None] >= y0) & (py[None] <= y1)
    corners = [(boxes[:, [0, 1]], boxes[:, [2, 1]]), (boxes[:, [2, 1]], boxes[:, [2, 3]]),
               (boxes[:, [2, 3]], boxes[:, [0, 3]]), (boxes[:, [0, 3]], boxes[:, [0, 1]])]
    for a, b in corners:
        hit |= seg_cross(a, b, segs)
    return hit.any(axis=1)


def box_hits_boxes(boxes, others):
    if len(others) == 0:
        return np.zeros(len(boxes), bool)
    o = np.asarray(others)
    return ((boxes[:, 0:1] < o[None, :, 2]) & (boxes[:, 2:3] > o[None, :, 0]) &
            (boxes[:, 1:2] < o[None, :, 3]) & (boxes[:, 3:4] > o[None, :, 1])).any(axis=1)


def box_edges(b):
    x0, y0, x1, y1 = b
    return [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]


class LabelLayout:
    """치수·외곽·철근·라벨 장애물을 모아 두고 라벨 위치를 하나씩 고른다."""

    def __init__(self, area):
        self.area = area                     # 라벨이 들어갈 수 있는 영역 (x0,y0,x1,y1)
        self.dim_boxes: list = []            # 치수선 + 문자 띠 (상자)
        self.ext_segs: list = []             # 치수보조선
        self.outline_segs: list = []
        self.bar_segs: list = []
        self.solid: list = []                # 콘크리트 (외곽, 구멍) 폐합선
        self.label_boxes: list = []
        self.leader_segs: list = []
        self.horizontal = False              # 사내 도면처럼 수평 지시선(선반 연장) 우선

    def _inside_concrete(self, pts):
        inside = np.zeros(len(pts), bool)
        for loop, hole in self.solid:
            m = MPath(np.asarray(loop)).contains_points(pts)
            inside = inside & ~m if hole else inside | m
        return inside

    def _grid(self, region, step):
        """장애물 점유 격자 (라벨 상자가 놓일 수 없는 칸) + 누적합."""
        x0, y0, x1, y1 = region
        nx, ny = int((x1 - x0) / step) + 1, int((y1 - y0) / step) + 1
        occ = np.zeros((ny, nx), bool)

        def cell(x, y):
            return np.clip(((y - y0) / step).astype(int), 0, ny - 1), np.clip(((x - x0) / step).astype(int), 0, nx - 1)

        segs = self.outline_segs + self.bar_segs + self.ext_segs + self.leader_segs
        for sx0, sy0, sx1, sy1 in segs:
            n = int(max(abs(sx1 - sx0), abs(sy1 - sy0)) / (step * 0.5)) + 2
            t = np.linspace(0, 1, n)
            xs, ys = sx0 + (sx1 - sx0) * t, sy0 + (sy1 - sy0) * t
            keep = (xs >= x0) & (xs <= x1) & (ys >= y0) & (ys <= y1)
            r, c = cell(xs[keep], ys[keep])
            occ[r, c] = True
        for bx0, by0, bx1, by1 in self.dim_boxes + self.label_boxes:
            if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1:
                continue
            r0, c0 = cell(np.array([bx0]), np.array([by0]))
            r1, c1 = cell(np.array([bx1]), np.array([by1]))
            occ[r0[0]:r1[0] + 1, c0[0]:c1[0] + 1] = True
        gx, gy = np.meshgrid(x0 + (np.arange(nx) + 0.5) * step, y0 + (np.arange(ny) + 0.5) * step)
        occ |= self._inside_concrete(np.column_stack([gx.ravel(), gy.ravel()])).reshape(ny, nx)
        ax0, ay0, ax1, ay1 = self.area
        occ |= (gx < ax0) | (gx > ax1) | (gy < ay0) | (gy > ay1)
        integ = np.zeros((ny + 1, nx + 1), int)
        integ[1:, 1:] = occ.cumsum(0).cumsum(1)
        return integ, nx, ny

    def best(self, anchors, size, region, step, min_len, pref_len, max_len=None, fans=None):
        """anchors: [(x,y)], size: (w, h_below, h_above). 반환: (anchor, attach(x,y), dir, box) 또는 None."""
        w, hb, ha = size
        x0, y0 = region[0], region[1]
        integ, nx, ny = self._grid(region, step)
        cw, cb, ca = int(np.ceil(w / step)) + 1, int(np.ceil(hb / step)) + 1, int(np.ceil(ha / step)) + 1
        J, I = np.meshgrid(np.arange(nx), np.arange(ny))
        I, J = I.ravel(), J.ravel()
        cand = np.column_stack([x0 + J * step, y0 + I * step])

        def free(c_lo, c_hi):
            r_lo, r_hi = I - cb, I + ca
            ok = (c_lo >= 0) & (c_hi <= nx) & (r_lo >= 0) & (r_hi <= ny)
            cl, ch = np.clip(c_lo, 0, nx), np.clip(c_hi, 0, nx)
            rl, rh = np.clip(r_lo, 0, ny), np.clip(r_hi, 0, ny)
            s = integ[rh, ch] - integ[rl, ch] - integ[rh, cl] + integ[rl, cl]
            return ok & (s == 0)

        ok_dir = {1: free(J, J + cw), -1: free(J - cw, J)}
        A = lambda lst: np.asarray(lst, float).reshape(-1, 4)
        dim_segs = A([e for b in self.dim_boxes for e in box_edges(b)])
        lab_segs = A([e for b in self.label_boxes for e in box_edges(b)])
        ext, lead, outl, bars = A(self.ext_segs), A(self.leader_segs), A(self.outline_segs), A(self.bar_segs)
        max_len = max_len or pref_len * 6
        fans = fans or {}

        def cross_cost(p1, p2):
            c = W_DIM * seg_cross(p1, p2, dim_segs).sum(1)
            c += W_LABEL * seg_cross(p1, p2, lab_segs).sum(1)
            c += W_EXT * seg_cross(p1, p2, ext).sum(1)
            c += W_LEADER * seg_cross(p1, p2, lead).sum(1)
            c += W_OUTLINE * np.maximum(seg_cross(p1, p2, outl).sum(1) - 1, 0)
            c += W_BAR * seg_cross(p1, p2, bars).sum(1)
            return c

        best = None
        for anc in anchors:
            a = np.asarray(anc, float)
            d_arr = np.where(cand[:, 0] >= a[0], 1, -1)
            ok = np.where(d_arr > 0, ok_dir[1], ok_dir[-1])
            length = np.hypot(cand[:, 0] - a[0], cand[:, 1] - a[1])
            ok &= (length >= min_len) & (length <= max_len)
            idx = np.where(ok)[0]
            if len(idx) == 0:
                continue
            p2 = cand[idx]
            p1 = np.repeat(a[None], len(idx), axis=0)
            L = length[idx]
            cost = np.abs(L - pref_len) / max(step, 1e-9) * 0.5
            cost += cross_cost(p1, p2)
            # 수평에 가까운 지시선은 선반과 겹쳐 보여 불리, 기울기 30~70°가 보기 좋다
            ang = np.degrees(np.arctan2(np.abs(p2[:, 1] - a[1]), np.abs(p2[:, 0] - a[0]) + 1e-9))
            if self.horizontal:   # 수평(선반이 철근까지 이어짐) 우선, 그 다음 30~60°
                cost += np.where(ang < 2, 0, np.where((ang > 25) & (ang < 65), 12, 30))
            else:
                cost += np.where(ang < 20, 40, 0) + np.where(ang > 80, 15, 0)
            k = int(np.argmin(cost))
            if best is None or cost[k] < best[0]:
                d = int(d_arr[idx[k]])
                px, py = p2[k]
                bx0 = px if d > 0 else px - w
                best = (float(cost[k]), tuple(anc), (float(px), float(py)), d, (bx0, py - hb, bx0 + w, py + ha))
        if best is None:
            return None
        return best[1:] + (best[0],)

    def clean_fan(self, attach, pts):
        """보조 지시선(인접 철근으로 뻗는 선) 중 치수·라벨·다른 지시선과 겹치지 않는 것만."""
        A = lambda lst: np.asarray(lst, float).reshape(-1, 4)
        heavy = A([e for b in self.dim_boxes + self.label_boxes for e in box_edges(b)] + self.leader_segs
                  + self.ext_segs)
        out = []
        for p in pts:
            if not seg_cross(np.asarray([p], float), np.asarray([attach], float), heavy).any():
                out.append(p)
        return tuple(out)

    def commit(self, box, leaders):
        self.label_boxes.append(tuple(box))
        self.leader_segs += [tuple(s) for s in leaders]
