"""Deterministic 2D circle physics with a spatial hash grid (numpy).

Used by sub-formats A (Multiply and Fill), C (Escape and Multiply) and H (Versus).
Everything runs in logical 1080x1920 pixels with a fixed timestep.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class ArenaParams:
    cx: float = 540.0
    cy: float = 790.0
    radius: float = 390.0
    ball_radius: float = 15.0
    gravity: float = 1100.0
    restitution: float = 0.68
    friction: float = 0.18
    damping: float = 0.999
    substeps: int = 3
    gap_angle_deg: float | None = None  # screen-space angle, 90 = bottom
    gap_half_width_deg: float = 12.0
    max_balls: int = 900
    collision_iterations: int = 2


@dataclass
class CircleArena:
    params: ArenaParams
    rng: np.random.Generator
    x: np.ndarray = field(init=False)
    y: np.ndarray = field(init=False)
    vx: np.ndarray = field(init=False)
    vy: np.ndarray = field(init=False)
    radii: np.ndarray = field(init=False)
    n: int = field(default=0, init=False)
    escaped: int = field(default=0, init=False)
    events: list[tuple[str, float]] = field(default_factory=list, init=False)
    state: str = field(default="running", init=False)

    def __post_init__(self) -> None:
        cap = self.params.max_balls
        self.x = np.zeros(cap, dtype=np.float64)
        self.y = np.zeros(cap, dtype=np.float64)
        self.vx = np.zeros(cap, dtype=np.float64)
        self.vy = np.zeros(cap, dtype=np.float64)
        self.radii = np.full(cap, self.params.ball_radius, dtype=np.float64)

    @property
    def r(self) -> float:
        return self.params.ball_radius

    def coverage(self) -> float:
        if self.n == 0:
            return 0.0
        inner = max(1.0, self.params.radius - self.r)
        return float(np.sum(self.radii[: self.n] ** 2) / (inner * inner))

    def add_ball(self, x: float | None = None, y: float | None = None, vx: float | None = None,
                 vy: float | None = None, radius: float | None = None) -> bool:
        if self.n >= self.params.max_balls:
            return False
        p = self.params
        rad = radius if radius is not None else p.ball_radius
        if x is None:
            ang = float(self.rng.uniform(-math.pi * 0.92, -math.pi * 0.08))
            dist = float(self.rng.uniform(0.08, 0.68) * (p.radius - rad))
            x = p.cx + math.cos(ang) * dist
            y = p.cy + math.sin(ang) * dist
        if vx is None:
            vx = float(self.rng.uniform(-90, 90))
        if vy is None:
            vy = float(self.rng.uniform(-40, 60))
        i = self.n
        self.x[i], self.y[i], self.vx[i], self.vy[i], self.radii[i] = x, y, vx, vy, rad
        self.n += 1
        return True

    def _remove(self, idx: int) -> None:
        last = self.n - 1
        if idx != last:
            self.x[idx] = self.x[last]
            self.y[idx] = self.y[last]
            self.vx[idx] = self.vx[last]
            self.vy[idx] = self.vy[last]
            self.radii[idx] = self.radii[last]
        self.n -= 1

    def _in_gap(self, dx: float, dy: float) -> bool:
        p = self.params
        if p.gap_angle_deg is None:
            return False
        ang = math.degrees(math.atan2(dy, dx)) % 360.0
        target = p.gap_angle_deg % 360.0
        diff = abs((ang - target + 180.0) % 360.0 - 180.0)
        return diff <= p.gap_half_width_deg

    def step(self, dt: float, time: float, arm_angle: float | None = None, arm_push: float = 210.0) -> list[tuple[str, float]]:
        """Advance physics by dt (one frame) using substeps. Returns new events."""
        p = self.params
        new_events: list[tuple[str, float]] = []
        if self.n == 0:
            return new_events
        sub = max(1, p.substeps)
        h = dt / sub
        for _ in range(sub):
            n = self.n
            # gravity
            self.vy[:n] += p.gravity * h
            self.vx[:n] *= p.damping
            self.vy[:n] *= p.damping
            self.x[:n] += self.vx[:n] * h
            self.y[:n] += self.vy[:n] * h

            # wall collisions / escapes
            dx = self.x[:n] - p.cx
            dy = self.y[:n] - p.cy
            dist = np.hypot(dx, dy)
            limit = p.radius - self.radii[:n]
            outside = dist > limit
            if np.any(outside):
                idxs = np.nonzero(outside)[0]
                escape_remove = []
                for idx in idxs:
                    if self._in_gap(float(dx[idx]), float(dy[idx])):
                        escape_remove.append(idx)
                        continue
                    d = max(1e-6, float(dist[idx]))
                    nx, ny = float(dx[idx]) / d, float(dy[idx]) / d
                    self.x[idx] = p.cx + nx * limit[idx]
                    self.y[idx] = p.cy + ny * limit[idx]
                    vn = float(self.vx[idx] * nx + self.vy[idx] * ny)
                    if vn > 0:
                        self.vx[idx] -= (1.0 + p.restitution) * vn * nx
                        self.vy[idx] -= (1.0 + p.restitution) * vn * ny
                        # tangential friction + a little energy loss
                        tx, ty = -ny, nx
                        vt = float(self.vx[idx] * tx + self.vy[idx] * ty)
                        self.vx[idx] -= vt * p.friction * tx
                        self.vy[idx] -= vt * p.friction * ty
                        if abs(vn) > 80:
                            new_events.append(("wall", min(1.0, abs(vn) / 900.0)))
                for idx in sorted(escape_remove, reverse=True):
                    speed = math.hypot(float(self.vx[idx]), float(self.vy[idx]))
                    self._remove(idx)
                    self.escaped += 1
                    new_events.append(("escape", min(1.0, speed / 700.0)))
                n = self.n
                if n == 0:
                    continue

            # optional rotating sweeper arm (A) pushes balls along its motion
            if arm_angle is not None and n > 0:
                ang = arm_angle % (2 * math.pi)
                ax, ay = math.cos(ang), math.sin(ang)
                # signed distance to the radial arm segment from centre to radius
                rel_x = self.x[:n] - p.cx
                rel_y = self.y[:n] - p.cy
                along = rel_x * ax + rel_y * ay
                perp = -rel_x * ay + rel_y * ax
                near = (along > 40) & (along < p.radius) & (np.abs(perp) < self.r + 16)
                if np.any(near):
                    idxs = np.nonzero(near)[0]
                    tangent_x, tangent_y = -ay, ax
                    for idx in idxs:
                        side = 1.0 if perp[idx] >= 0 else -1.0
                        # push away from the arm and drag along its rotation
                        self.vx[idx] += (tangent_x * arm_push + ax * side * 40) * 0.06
                        self.vy[idx] += (tangent_y * arm_push + ay * side * 40) * 0.06
                        self.x[idx] += ax * side * 1.2
                        self.y[idx] += ay * side * 1.2

            # pairwise collisions via spatial grid
            n = self.n
            if n > 1:
                cell = self.r * 2.2
                grid: dict[tuple[int, int], list[int]] = {}
                gx = np.floor((self.x[:n] - p.cx) / cell).astype(int)
                gy = np.floor((self.y[:n] - p.cy) / cell).astype(int)
                for i in range(n):
                    grid.setdefault((int(gx[i]), int(gy[i])), []).append(i)
                checked: set[tuple[int, int]] = set()
                for i in range(n):
                    ci, cj = int(gx[i]), int(gy[i])
                    for ox in (-1, 0, 1):
                        for oy in (-1, 0, 1):
                            for j in grid.get((ci + ox, cj + oy), ()):  # type: ignore[assignment]
                                if j <= i:
                                    continue
                                key = (i, j)
                                if key in checked:
                                    continue
                                checked.add(key)
                                ddx = float(self.x[j] - self.x[i])
                                ddy = float(self.y[j] - self.y[i])
                                min_d = float(self.radii[i] + self.radii[j])
                                d2 = ddx * ddx + ddy * ddy
                                if d2 >= min_d * min_d or d2 < 1e-9:
                                    continue
                                d = math.sqrt(d2)
                                nx, ny = ddx / d, ddy / d
                                overlap = min_d - d
                                corr = overlap * 0.5
                                self.x[i] -= nx * corr
                                self.y[i] -= ny * corr
                                self.x[j] += nx * corr
                                self.y[j] += ny * corr
                                rvx = float(self.vx[j] - self.vx[i])
                                rvy = float(self.vy[j] - self.vy[i])
                                vn = rvx * nx + rvy * ny
                                if vn < 0:
                                    jimp = -(1.0 + p.restitution) * vn * 0.5
                                    self.vx[i] -= jimp * nx
                                    self.vy[i] -= jimp * ny
                                    self.vx[j] += jimp * nx
                                    self.vy[j] += jimp * ny
                                    if -vn > 120:
                                        new_events.append(("collision", min(1.0, -vn / 800.0)))
        self.events.extend(new_events)
        return new_events

    def burst(self, rng: np.random.Generator, speed: float = 520.0) -> list[dict]:
        """Compute outward burst trajectories for all active balls (payoff)."""
        out = []
        p = self.params
        for i in range(self.n):
            dx = float(self.x[i] - p.cx)
            dy = float(self.y[i] - p.cy)
            d = max(1.0, math.hypot(dx, dy))
            extra = float(rng.uniform(0.5, 1.25))
            out.append({
                "x": float(self.x[i]),
                "y": float(self.y[i]),
                "vx": dx / d * speed * extra,
                "vy": dy / d * speed * extra - 160.0,
                "r": float(self.radii[i]),
                "angle": float(rng.uniform(0, math.tau)),
                "spin": float(rng.uniform(-8, 8)),
            })
        return out
