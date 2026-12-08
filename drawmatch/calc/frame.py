"""2차원 골조 강성도법 (박스 구조 해석용). 단위 kN, m.

부재를 n개 요소로 나누고, 요소별 선형분포하중(국부 수직방향)을 등가절점하중으로 바꿔 푼다.
"""
from __future__ import annotations

import math

import numpy as np


def _k_local(E, A, I, L):
    k = np.zeros((6, 6))
    a, b, c, d = E * A / L, 12 * E * I / L ** 3, 6 * E * I / L ** 2, 4 * E * I / L
    k[0, 0] = k[3, 3] = a
    k[0, 3] = k[3, 0] = -a
    k[1, 1] = k[4, 4] = b
    k[1, 4] = k[4, 1] = -b
    k[1, 2] = k[2, 1] = k[1, 5] = k[5, 1] = c
    k[2, 4] = k[4, 2] = k[4, 5] = k[5, 4] = -c
    k[2, 2] = k[5, 5] = d
    k[2, 5] = k[5, 2] = d / 2
    return k


def _T(c, s):
    t = np.zeros((6, 6))
    for i in (0, 3):
        t[i, i] = t[i + 1, i + 1] = c
        t[i, i + 1] = s
        t[i + 1, i] = -s
        t[i + 2, i + 2] = 1
    return t


def _fixed_end(w1, w2, L):
    """국부 y방향 선형분포하중(w1→w2, +는 국부 +y) 고정단력 (국부좌표, 절점에 작용하는 등가하중)."""
    # 등분포 + 삼각형 분해
    wu, wt = w1, w2 - w1
    f = np.zeros(6)
    f[1] += wu * L / 2 + wt * L * 3 / 20
    f[4] += wu * L / 2 + wt * L * 7 / 20
    f[2] += wu * L ** 2 / 12 + wt * L ** 2 / 30
    f[5] += -wu * L ** 2 / 12 - wt * L ** 2 / 20
    return f


class Frame:
    def __init__(self):
        self.nodes: list[tuple[float, float]] = []
        self.elems: list[dict] = []
        self.fixed: dict[int, tuple[bool, bool, bool]] = {}

    def node(self, x, y):
        for i, (a, b) in enumerate(self.nodes):
            if abs(a - x) < 1e-9 and abs(b - y) < 1e-9:
                return i
        self.nodes.append((x, y))
        return len(self.nodes) - 1

    def member(self, name, p1, p2, E, A, I, w1=0.0, w2=0.0, n=20):
        """p1→p2 부재를 n분할. w: 국부 +y(진행방향 왼쪽) 선형분포하중 kN/m."""
        x1, y1 = p1
        x2, y2 = p2
        ids = [self.node(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(n + 1)]
        for i in range(n):
            wa = w1 + (w2 - w1) * i / n
            wb = w1 + (w2 - w1) * (i + 1) / n
            self.elems.append({"m": name, "i": ids[i], "j": ids[i + 1], "E": E, "A": A, "I": I,
                               "w1": wa, "w2": wb, "s": i / n, "s2": (i + 1) / n})

    def support(self, node_id, ux=True, uy=True, rz=False):
        self.fixed[node_id] = (ux, uy, rz)

    def solve(self) -> dict:
        n = len(self.nodes)
        K = np.zeros((3 * n, 3 * n))
        F = np.zeros(3 * n)
        cache = []
        for e in self.elems:
            (x1, y1), (x2, y2) = self.nodes[e["i"]], self.nodes[e["j"]]
            L = math.hypot(x2 - x1, y2 - y1)
            c, s = (x2 - x1) / L, (y2 - y1) / L
            kl = _k_local(e["E"], e["A"], e["I"], L)
            T = _T(c, s)
            kg = T.T @ kl @ T
            fe = _fixed_end(e["w1"], e["w2"], L)
            dofs = [3 * e["i"], 3 * e["i"] + 1, 3 * e["i"] + 2, 3 * e["j"], 3 * e["j"] + 1, 3 * e["j"] + 2]
            K[np.ix_(dofs, dofs)] += kg
            F[dofs] += T.T @ fe
            cache.append((dofs, kl, T, fe, L))
        free = np.ones(3 * n, bool)
        for nid, (ux, uy, rz) in self.fixed.items():
            free[3 * nid] &= not ux
            free[3 * nid + 1] &= not uy
            free[3 * nid + 2] &= not rz
        U = np.zeros(3 * n)
        U[free] = np.linalg.solve(K[np.ix_(free, free)], F[free])
        R = K @ U - F
        res: dict[str, list] = {}
        for e, (dofs, kl, T, fe, L) in zip(self.elems, cache):
            f = kl @ (T @ U[dofs]) - fe  # 국부 부재력 (i단, j단)
            # 부호: 내부 휨모멘트 M(s) — i단 M=-f[2], j단 M=f[5] (국부 +y쪽 인장을 +로 하는 보 규약)
            res.setdefault(e["m"], []).append({"s": e["s"], "s2": e["s2"], "M_i": -f[2], "M_j": f[5],
                                               "V_i": f[1], "N_i": -f[0], "L": L})
        return {"members": res, "U": U, "R": R}


def member_extremes(rows: list[dict]) -> dict:
    """부재 분할 결과에서 단부/중앙/최대·최소 모멘트와 최대 전단."""
    m_vals = [r["M_i"] for r in rows] + [rows[-1]["M_j"]]
    mid = m_vals[len(m_vals) // 2]
    v = max(abs(r["V_i"]) for r in rows)
    return {"M_start": m_vals[0], "M_end": m_vals[-1], "M_mid": mid, "M_max": max(m_vals),
            "M_min": min(m_vals), "V_max": v, "values": m_vals}
