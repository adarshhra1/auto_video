"""Sub-format A-H renderers for the Satisfying Simulation Engine.

Each mode consumes a validated concept spec, advances a fixed-timestep
deterministic simulation, logs audio events and draws frames in logical
1080x1920 coordinates. One engine, one question, one visible progress signal,
one earned payoff, loopable last frame (handled by the renderer).
"""
from __future__ import annotations

import math
import random
from typing import Any

import numpy as np

from .audio import AudioEvent, PENTATONIC
from .canvas import Canvas, mix, parse_color
from .physics import ArenaParams, CircleArena

FPS = 30
SAFE_CENTER = (540.0, 790.0)


def _luma(rgb: tuple[int, int, int]) -> float:
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


class BaseMode:
    sub_format = "?"
    label = "simulation"

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.duration = float(spec["duration_seconds"])
        self.fps = FPS
        self.nframes = int(round(self.duration * self.fps))
        self.seed = int(spec["seed"])
        self.rng = random.Random(self.seed)
        self.np_rng = np.random.default_rng(self.seed)
        self.palette = [parse_color(c) for c in spec["palette"]]
        self.bg = parse_color(spec["background"])
        self.events: list[AudioEvent] = []
        self.current_t = 0.0
        self.state = "running"
        self.banner: str | None = None
        self.finished_time: float | None = None
        self.rule = dict(spec.get("rule_numbers") or {})

    # ---- helpers -------------------------------------------------------
    def emit(self, t: float, kind: str, intensity: float = 0.5, frequency: float | None = None) -> None:
        self.events.append(AudioEvent(time=max(0.0, t), kind=kind, intensity=intensity, frequency=frequency))

    def ball_color(self, index: int) -> tuple[int, int, int]:
        return self.palette[1 + (index % max(1, len(self.palette) - 1))]

    def draw_ball(self, c: Canvas, x: float, y: float, r: float, color, outline=None, shade: bool = True) -> None:
        c.circle(x, y, r, fill=color, outline=outline, width=1.5 if outline else 0)
        if shade and r > 5:
            c.circle(x - r * 0.30, y - r * 0.32, max(1.5, r * 0.26), fill=(255, 255, 255, int(165 if r < 25 else 185)))

    def draw_background(self, c: Canvas, t: float) -> None:
        # subtle corner decoration, outside the safe content zone
        accent = self.palette[0]
        c.circle(70, 120, 240, fill=(*accent, 18))
        c.circle(1030, 1810, 300, fill=(*accent, 14))

    def overlay(self) -> dict[str, Any]:
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": "",
            "pick": "",
            "pick_color": None,
            "banner": self.banner,
        }

    def step(self, t: float, dt: float) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def draw(self, c: Canvas, t: float) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def summary(self) -> dict[str, Any]:
        return {
            "sub_format": self.sub_format,
            "label": self.label,
            "duration": self.duration,
            "events_logged": len(self.events),
            "finished_time": self.finished_time,
            "state": self.state,
        }


# ---------------------------------------------------------------------------
# A. Multiply and Fill
# ---------------------------------------------------------------------------
class ModeA(BaseMode):
    sub_format = "A"
    label = "Multiply and Fill"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.params = ArenaParams(
            cx=540.0, cy=790.0,
            radius=float(r.get("arena_radius", 390.0)),
            ball_radius=float(r.get("ball_radius", 16.0)),
            gravity=float(r.get("gravity", 1050.0)),
            restitution=float(r.get("restitution", 0.66)),
            friction=float(r.get("friction", 0.16)),
            substeps=int(r.get("substeps", 3)),
            max_balls=int(r.get("max_balls", 900)),
        )
        self.arena = CircleArena(self.params, self.np_rng)
        self.r0 = float(r.get("spawn_r0", 3.0))
        self.k = float(r.get("spawn_k", 0.13))
        self.start_balls = int(r.get("start_balls", 6))
        self.lap = float(r.get("mover_lap_seconds", 7.0))
        self.payoff_coverage = float(r.get("payoff_coverage", 0.68))
        self.max_spawn_rate = float(r.get("max_spawn_rate", 55.0))
        self.credits = 0.0
        self.trigger_t: float | None = None
        self.burst_particles: list[dict[str, float]] = []
        self.ring_shards: list[dict[str, float]] = []
        for _ in range(self.start_balls):
            self._spawn(t=0.0, log=False)
        self.emit(0.05, "pop", 0.4, 520.0)

    def _spawn(self, t: float, log: bool = True) -> None:
        p = self.params
        inner = p.radius - p.ball_radius - 6
        ang = self.rng.uniform(-math.pi * 0.88, -math.pi * 0.12)
        dist = self.rng.uniform(0.10, 0.62) * inner
        x = p.cx + math.cos(ang) * dist
        y = p.cy + math.sin(ang) * dist
        vx = self.rng.uniform(-90, 90)
        vy = self.rng.uniform(-40, 50)
        if self.arena.add_ball(x, y, vx, vy):
            if log:
                prog = min(1.0, self.arena.coverage() / self.payoff_coverage)
                freq = 560.0 + 520.0 * prog + self.rng.uniform(-70, 70)
                self.emit(t, "pop", 0.30 + 0.35 * prog, freq)

    def step(self, t: float, dt: float) -> None:
        if self.state == "running":
            rate = min(self.max_spawn_rate, self.r0 * math.exp(self.k * t))
            self.credits += rate * dt
            while self.credits >= 1.0:
                self.credits -= 1.0
                self._spawn(t)
            arm = 2.0 * math.pi * t / self.lap
            evs = self.arena.step(dt, t, arm_angle=arm)
            for kind, inten in evs:
                if kind == "collision":
                    if inten > 0.42 or self.rng.random() < 0.16:
                        self.emit(t, "pop", inten, 620.0 + 760.0 * inten + self.rng.uniform(-40, 40))
                elif kind == "wall":
                    if self.rng.random() < 0.35:
                        self.emit(t, "click", inten, 700.0 + 500.0 * inten)
            if self.arena.coverage() >= self.payoff_coverage or self.arena.n >= self.params.max_balls:
                self._start_payoff(t)
        elif self.state == "burst":
            self._advance_burst(dt)
            if self.trigger_t is not None and t - self.trigger_t >= 1.15:
                self.state = "cleared"

    def _start_payoff(self, t: float) -> None:
        self.state = "burst"
        self.trigger_t = t
        self.finished_time = t
        self.banner = "FULL!"
        self.emit(t, "payoff", 1.0, 329.63)
        self.burst_particles = self.arena.burst(self.np_rng, speed=560.0)
        self.ring_shards = []
        for i in range(48):
            ang = math.tau * i / 48.0 + self.rng.uniform(-0.04, 0.04)
            speed = self.rng.uniform(380, 760)
            self.ring_shards.append({
                "x": self.params.cx + math.cos(ang) * self.params.radius,
                "y": self.params.cy + math.sin(ang) * self.params.radius,
                "vx": math.cos(ang) * speed,
                "vy": math.sin(ang) * speed - 120,
                "r": self.rng.uniform(8, 22),
                "angle": ang,
            })

    def _advance_burst(self, dt: float) -> None:
        for p in self.burst_particles:
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["vy"] += 620.0 * dt
        for s in self.ring_shards:
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["vy"] += 620.0 * dt
            s["angle"] += 4.0 * dt

    def draw(self, c: Canvas, t: float) -> None:
        p = self.params
        if self.state in ("running", "burst"):
            rim = self.palette[0]
            # outer rim + inner shadow ring + teeth marks for a mechanical look
            c.circle(p.cx, p.cy, p.radius + 14, fill=None, outline=rim, width=14)
            c.circle(p.cx, p.cy, p.radius + 3, fill=None, outline=(255, 255, 255, 55), width=2)
            if self.state == "running":
                for k in range(24):
                    a = math.tau * k / 24.0
                    x = p.cx + math.cos(a) * (p.radius + 14)
                    y = p.cy + math.sin(a) * (p.radius + 14)
                    c.circle(x, y, 5.5, fill=mix(rim, (255, 255, 255), 0.55))
                # rotating sweeper arm
                arm = 2.0 * math.pi * t / self.lap
                ax, ay = math.cos(arm), math.sin(arm)
                c.line([(p.cx, p.cy), (p.cx + ax * (p.radius - 20), p.cy + ay * (p.radius - 20))],
                       fill=self.palette[1], width=14)
                c.circle(p.cx, p.cy, 26, fill=self.palette[1])
                c.circle(p.cx, p.cy, 11, fill=self.bg)
                for off in (0.58, 0.86):
                    c.circle(p.cx + ax * p.radius * off, p.cy + ay * p.radius * off, 13, fill=self.palette[2])
                    c.circle(p.cx + ax * p.radius * off - 4, p.cy + ay * p.radius * off - 4, 4,
                             fill=(255, 255, 255, 170))
                for i in range(self.arena.n):
                    self.draw_ball(c, float(self.arena.x[i]), float(self.arena.y[i]),
                                   float(self.arena.radii[i]), self.ball_color(i))
            else:
                for part in self.burst_particles:
                    if -40 < part["y"] < 1960:
                        c.circle(part["x"], part["y"], part["r"] * 0.85, fill=self.ball_color(int(part["angle"] * 10)))
                for s in self.ring_shards:
                    x, y = s["x"], s["y"]
                    c.circle(x, y, s["r"], fill=mix(self.palette[0], (255, 255, 255), 0.35))
        elif self.state == "cleared":
            rim = self.palette[0]
            c.circle(p.cx, p.cy, p.radius + 14, fill=None, outline=rim, width=14)
            c.circle(p.cx, p.cy, 4, fill=self.palette[1])

    def overlay(self) -> dict[str, Any]:
        pct = int(round(min(1.0, self.arena.coverage() / self.payoff_coverage) * 100))
        if self.state == "burst":
            counter = "Burst!"
        else:
            counter = f"Full {pct}%"
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": counter,
            "pick": "",
            "pick_color": None,
            "banner": self.banner,
        }

    def summary(self) -> dict[str, Any]:
        s = super().summary()
        s.update({"balls": self.arena.n, "coverage": round(self.arena.coverage(), 3)})
        return s


# ---------------------------------------------------------------------------
# C. Escape and Multiply
# ---------------------------------------------------------------------------
class ModeC(BaseMode):
    sub_format = "C"
    label = "Escape and Multiply"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.spawn_per_escape = int(r.get("spawn_per_escape", 2))
        self.target_escapes = int(r.get("target_escapes", 16))
        self.gap_angle = float(r.get("gap_angle_deg", 90.0))
        self.gap_half = float(r.get("gap_half_width_deg", 26.0))
        self.speed_min = float(r.get("spawn_speed_min", 420.0))
        self.speed_max = float(r.get("spawn_speed_max", 620.0))
        self.params = ArenaParams(
            cx=540.0, cy=790.0,
            radius=float(r.get("arena_radius", 390.0)),
            ball_radius=float(r.get("ball_radius", 14.0)),
            gravity=float(r.get("gravity", 0.0)),
            restitution=float(r.get("restitution", 0.98)),
            friction=float(r.get("friction", 0.0)),
            damping=float(r.get("damping", 1.0)),
            substeps=int(r.get("substeps", 2)),
            gap_angle_deg=self.gap_angle,
            gap_half_width_deg=self.gap_half,
            max_balls=int(r.get("max_balls", 650)),
        )
        self.arena = CircleArena(self.params, self.np_rng)
        self.start_balls = int(r.get("start_balls", 10))
        self.escaped = 0
        self.total_spawned = 0
        self.trigger_t = None
        for i in range(self.start_balls):
            self._spawn_one(initial=True)
        self.emit(0.04, "pop", 0.4, 540.0)

    def _spawn_one(self, initial: bool = False) -> bool:
        p = self.params
        ang = self.rng.uniform(0, math.tau)
        dist = self.rng.uniform(0.08, 0.78) * (p.radius - p.ball_radius)
        speed = self.rng.uniform(self.speed_min, self.speed_max)
        vel_ang = self.rng.uniform(0, math.tau)
        x = p.cx + math.cos(ang) * dist
        y = p.cy + math.sin(ang) * dist
        if self.arena.add_ball(x, y, math.cos(vel_ang) * speed, math.sin(vel_ang) * speed):
            self.total_spawned += 1
            return True
        return False

    def _spawn_near_top(self, count: int, t: float) -> None:
        for _ in range(count):
            if self._spawn_one():
                self.emit(t, "pop", 0.35, 620.0 + self.rng.uniform(-90, 160))

    def step(self, t: float, dt: float) -> None:
        if self.state == "running":
            evs = self.arena.step(dt, t)
            new_escapes = sum(1 for kind, _ in evs if kind == "escape")
            for kind, inten in evs:
                if kind == "escape":
                    self.emit(t, "sweep", min(1.0, 0.4 + inten * 0.5), 240.0 + self.escaped * 14.0)
                elif kind == "collision" and (inten > 0.5 or self.rng.random() < 0.08):
                    self.emit(t, "pop", inten * 0.7, 620.0 + 600.0 * inten)
            if new_escapes:
                self.escaped += new_escapes
                self._spawn_near_top(self.spawn_per_escape * new_escapes, t)
                if self.escaped >= self.target_escapes:
                    self._start_payoff(t)
        elif self.state == "burst":
            self._advance_burst(dt)
            if self.trigger_t is not None and t - self.trigger_t >= 1.1:
                self.state = "cleared"

    def _start_payoff(self, t: float) -> None:
        self.state = "burst"
        self.trigger_t = t
        self.finished_time = t
        self.banner = f"{self.target_escapes} ESCAPED"
        self.emit(t, "payoff", 1.0, 293.66)
        self.burst_particles = self.arena.burst(self.np_rng, speed=540.0)
        self.ring_shards = []
        for i in range(44):
            ang = math.tau * i / 44.0
            speed = self.rng.uniform(360, 720)
            self.ring_shards.append({
                "x": self.params.cx + math.cos(ang) * self.params.radius,
                "y": self.params.cy + math.sin(ang) * self.params.radius,
                "vx": math.cos(ang) * speed,
                "vy": math.sin(ang) * speed - 100,
                "r": self.rng.uniform(8, 20),
                "angle": ang,
            })

    def _advance_burst(self, dt: float) -> None:
        for p in self.burst_particles:
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["vy"] += 600.0 * dt
        for s in self.ring_shards:
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["vy"] += 600.0 * dt

    def draw(self, c: Canvas, t: float) -> None:
        p = self.params
        rim = self.palette[0]
        if self.state == "running":
            start = self.gap_angle + self.gap_half
            end = self.gap_angle + 360.0 - self.gap_half
            c.arc(p.cx, p.cy, p.radius + 10, start=start, end=end, fill=rim, width=16)
            c.circle(p.cx, p.cy, p.radius + 10, fill=None, outline=(255, 255, 255, 35), width=2)
            # highlight the opening
            for edge in (self.gap_angle - self.gap_half, self.gap_angle + self.gap_half):
                a = math.radians(edge)
                x0 = p.cx + math.cos(a) * (p.radius - 2)
                y0 = p.cy + math.sin(a) * (p.radius - 2)
                x1 = p.cx + math.cos(a) * (p.radius + 20)
                y1 = p.cy + math.sin(a) * (p.radius + 20)
                c.line([(x0, y0), (x1, y1)], fill=self.palette[2], width=10)
            for i in range(self.arena.n):
                self.draw_ball(c, float(self.arena.x[i]), float(self.arena.y[i]),
                               float(self.arena.radii[i]), self.ball_color(i))
        elif self.state == "burst":
            for part in self.burst_particles:
                if -40 < part["y"] < 1960:
                    c.circle(part["x"], part["y"], part["r"] * 0.85, fill=self.ball_color(int(part["angle"] * 10)))
            for s in self.ring_shards:
                c.circle(s["x"], s["y"], s["r"], fill=mix(rim, (255, 255, 255), 0.35))
        else:
            c.circle(p.cx, p.cy, p.radius + 10, fill=None, outline=rim, width=16)
            c.circle(p.cx, p.cy, 4, fill=self.palette[2])

    def overlay(self) -> dict[str, Any]:
        if self.state == "burst":
            counter = f"Escaped {self.target_escapes} / {self.target_escapes}"
        elif self.state == "cleared":
            counter = f"Escaped {self.target_escapes} / {self.target_escapes}"
        else:
            counter = f"Escaped {self.escaped} / {self.target_escapes}"
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": counter,
            "pick": "",
            "pick_color": None,
            "banner": self.banner,
        }

    def summary(self) -> dict[str, Any]:
        s = super().summary()
        s.update({"escaped": self.escaped, "spawned": self.total_spawned, "balls_left": self.arena.n})
        return s


# ---------------------------------------------------------------------------
# B. Wait for the Nth Event
# ---------------------------------------------------------------------------
class ModeB(BaseMode):
    sub_format = "B"
    label = "Wait for the Nth Event"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.nth = int(r.get("nth", 3))
        self.hold = float(r.get("hold_seconds", 1.0))
        self.g = float(r.get("gravity", 1900.0))
        self.h = float(r.get("drop_height", 560.0))
        self.e = float(r.get("restitution", 0.70))
        self.platform_y = 1150.0
        self.platform_rx, self.platform_ry = 172.0, 34.0
        self.ring_count = int(r.get("tower_rings", 24))
        self.t_fall = math.sqrt(2.0 * self.h / self.g)
        self.release_t = self.hold
        self.impact_times: list[float] = []
        t_imp = self.t_fall
        for k in range(max(self.nth, 8)):
            if k == 0:
                t_imp = self.t_fall
            else:
                t_imp += 2.0 * self.t_fall * (self.e ** k)
            self.impact_times.append(self.release_t + t_imp)
        self.ball_r = 46.0
        self.tower_start: float | None = None
        self.ring_peaks = 0
        self.last_squash = -10.0
        self.collapse = False
        for i in range(self.nth):
            self.emit(max(0.01, self.impact_times[i]), "bounce", 0.45 + 0.15 * i, 210.0 + 70.0 * i)
        self.emit(self.impact_times[self.nth - 1], "note", 0.8, 392.0)

    def _position(self, t: float) -> tuple[float, float, float]:
        """Return ball centre (x, y), squash factor and vertical velocity sign."""
        if t < self.release_t:
            return 540.0, self.platform_y - self.platform_ry - self.ball_r - self.h, 0.0
        if self.nth >= 1 and t >= self.impact_times[self.nth - 1]:
            return 540.0, self.platform_y - self.platform_ry - self.ball_r, 0.0
        # walk through bounce intervals
        prev_t = self.release_t
        prev_v = 0.0
        y0 = self.platform_y - self.platform_ry - self.ball_r - self.h
        floor_y = self.platform_y - self.platform_ry - self.ball_r
        for k in range(self.nth):
            t_hit = self.impact_times[k]
            if t <= t_hit:
                tau = t - prev_t
                y = y0 + prev_v * tau + 0.5 * self.g * tau * tau
                v = prev_v + self.g * tau
                return 540.0, min(y, floor_y), v
            # impact: upward velocity after bounce
            v_down = math.sqrt(2.0 * self.g * max(0.0, floor_y - y0) if k == 0 else 2 * self.g)
            # compute actual impact speed from energy: first = sqrt(2gh), later e-scaled
            v_hit = math.sqrt(2.0 * self.g * self.h) * (self.e ** k)
            prev_v = -v_hit
            prev_t = t_hit
            y0 = floor_y
        return 540.0, floor_y, 0.0

    def step(self, t: float, dt: float) -> None:
        t3 = self.impact_times[self.nth - 1]
        if t >= t3 and self.tower_start is None:
            self.tower_start = t3
            self.finished_time = t3
            self.banner = "TRANSFORM"
            self.emit(t3, "payoff", 0.85, 261.63)
        if self.tower_start is not None:
            # pentatonic notes on breathing peaks (about 0.9 Hz)
            elapsed = t - self.tower_start
            cycles = elapsed * 0.9
            peaks = int(cycles - 0.25)
            if peaks > self.ring_peaks:
                self.ring_peaks = peaks
                freq = PENTATONIC[(self.ring_peaks - 1) % len(PENTATONIC)]
                self.emit(t, "note", 0.5, freq)
            if self.banner and t > self.tower_start + 1.4:
                self.banner = None
        if t >= self.duration - 1.4 and not self.collapse:
            self.collapse = True

    def _tower_height(self, t: float) -> float:
        if self.tower_start is None:
            return 0.0
        elapsed = t - self.tower_start
        settle = 1.0 - math.exp(-elapsed * 2.2)
        grow = 620.0 * settle
        breath = 92.0 * math.sin(2.0 * math.pi * 0.9 * elapsed) * settle
        return max(390.0, min(622.0, 505.0 + breath * 0.9 + grow * 0.12))

    def draw(self, c: Canvas, t: float) -> None:
        pal = self.palette
        floor_top = self.platform_y - self.platform_ry
        # platform / pedestal
        c.ellipse(540, self.platform_y + 16, 230, 52, fill=mix(pal[0], self.bg, 0.55))
        c.ellipse(540, self.platform_y, self.platform_rx + 42, self.platform_ry + 10, fill=mix(pal[0], (0, 0, 0), 0.25))
        c.ellipse(540, self.platform_y, self.platform_rx, self.platform_ry, fill=pal[0])
        c.ellipse(540, self.platform_y - 4, self.platform_rx - 26, self.platform_ry - 10, fill=mix(pal[0], (255, 255, 255), 0.35))

        t_first = self.impact_times[0]
        t3 = self.impact_times[self.nth - 1]
        if self.tower_start is None or (t < t3):
            # shadow under the bouncing ball
            x, y, v = self._position(t)
            floor_y = floor_top - self.ball_r
            height_frac = max(0.0, min(1.0, (floor_y - y) / self.h))
            sh_rx = self.ball_r * (1.15 - 0.55 * height_frac)
            c.ellipse(540, floor_top + 2, sh_rx, sh_rx * 0.26, fill=(0, 0, 0, 95))
            # squash near impacts
            squash = 0.0
            for ti in self.impact_times[: self.nth]:
                dt_i = t - ti
                if 0 <= dt_i <= 0.14:
                    squash = max(squash, 1.0 - dt_i / 0.14)
            r = self.ball_r
            rx = r * (1.0 + 0.28 * squash)
            ry = r * (1.0 - 0.38 * squash)
            col = pal[1]
            c.ellipse(x, y, rx, ry, fill=col, outline=mix(col, (0, 0, 0), 0.35), width=3)
            c.circle(x - r * 0.32, y - ry * 0.34, r * 0.24, fill=(255, 255, 255, 185))
            c.arc(x, y, r * 0.78, 200, 330, fill=(255, 255, 255, 80), width=4)
        else:
            elapsed = t - self.tower_start
            if self.collapse:
                # collapse back to the ball position for a clean loop
                frac = max(0.0, min(1.0, (t - (self.duration - 1.4)) / 0.55))
                h = self._tower_height(t + 0.3) * (1.0 - frac)
            else:
                frac = 0.0
                h = self._tower_height(t)
            if h < 24:
                x = 540.0
                y = floor_top - self.ball_r - 260 * (1.0 - frac)
                self.draw_ball(c, x, y, self.ball_r, pal[1])
                return
            n = self.ring_count
            for i in range(n):
                f = i / max(1, n - 1)
                y = floor_top - 34 - f * (h - 34)
                grow = min(1.0, elapsed * 2.6)
                rx = (150 - 50 * f) * (0.55 + 0.45 * grow)
                ry = rx * 0.30
                col = self.ball_color(i)
                alpha = int(215 - 70 * f)
                c.ellipse(540, y, rx, ry, fill=None, outline=(*col, alpha), width=7)
                # dotted highlights along the front of each ring
                for dot_ang in (0.35, 0.75, 1.05):
                    dx = math.cos(math.pi * dot_ang) * rx
                    dy = math.sin(math.pi * dot_ang) * ry
                    c.circle(540 + dx, y + dy, 4.5, fill=(*mix(col, (255, 255, 255), 0.45), 220))
                c.ellipse(540, y - 2, rx * 0.72, ry * 0.72, fill=(0, 0, 0, 40))
            # soft base glow
            c.ellipse(540, floor_top, 130, 26, fill=(*pal[2], 40))
        # counter dots (three for N=3)
        for i in range(self.nth):
            active = t >= self.impact_times[i]
            col = pal[1 + (i % (len(pal) - 1))] if active else (255, 255, 255, 55)
            c.circle(540 + (i - (self.nth - 1) / 2) * 54, 430, 15, fill=col)
            if active:
                c.circle(540 + (i - (self.nth - 1) / 2) * 54, 430, 6, fill=(255, 255, 255, 200))

    def overlay(self) -> dict[str, Any]:
        if self.collapse:
            counter = "Reset"
        elif self.tower_start is None:
            hits = sum(1 for ti in self.impact_times[: self.nth] if self.current_t >= ti)
            counter = f"Hits {hits} / {self.nth}"
        else:
            counter = f"{self.nth}th bounce!"
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": counter,
            "pick": "",
            "pick_color": None,
            "banner": self.banner,
        }


# ---------------------------------------------------------------------------
# D. Arena Elimination
# ---------------------------------------------------------------------------
class ModeD(BaseMode):
    sub_format = "D"
    label = "Arena Elimination"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.n = int(r.get("entrants", 8))
        self.arena_r = float(r.get("arena_radius", 390.0))
        self.shrink_floor = float(r.get("shrink_floor", 0.42))
        self.center = (540.0, 790.0)
        self.entrants: list[dict[str, Any]] = []
        self.eliminated = 0
        self.winner: int | None = None
        self.particles: list[dict[str, float]] = []
        for i in range(self.n):
            ang = -math.pi / 2 + math.tau * i / self.n
            self.entrants.append({
                "id": i + 1,
                "x": self.center[0] + math.cos(ang) * 280,
                "y": self.center[1] + math.sin(ang) * 280,
                "vx": self.rng.uniform(-260, 260),
                "vy": self.rng.uniform(-260, 260),
                "hp": 100.0,
                "r": 32.0,
                "alive": True,
            })
        self.emit(0.05, "click", 0.5, 880.0)

    def step(self, t: float, dt: float) -> None:
        if self.state == "finished":
            for p in self.particles:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vy"] += 500.0 * dt
            return
        shrink = max(self.shrink_floor, 1.0 - (1.0 - self.shrink_floor) * min(1.0, t / (self.duration * 0.72)))
        radius = self.arena_r * shrink
        alive = [e for e in self.entrants if e["alive"]]
        if len(alive) <= 1:
            self._finish(t)
            return
        # steady duel pacing: speed floor rises as the arena tightens
        pace = 240.0 + 190.0 * (t / self.duration)
        dmg_scale = 0.85 + 1.15 * (t / self.duration)
        for e in alive:
            sp = math.hypot(e["vx"], e["vy"])
            if sp < pace:
                factor = pace / max(sp, 1e-3)
                e["vx"] *= factor
                e["vy"] *= factor
            elif sp > 430:
                e["vx"] *= 0.94
                e["vy"] *= 0.94
            e["x"] += e["vx"] * dt
            e["y"] += e["vy"] * dt
            dx, dy = e["x"] - self.center[0], e["y"] - self.center[1]
            d = math.hypot(dx, dy)
            limit = radius - e["r"]
            if d > limit:
                nx, ny = dx / max(d, 1e-6), dy / max(d, 1e-6)
                e["x"] = self.center[0] + nx * limit
                e["y"] = self.center[1] + ny * limit
                vn = e["vx"] * nx + e["vy"] * ny
                if vn > 0:
                    e["vx"] -= 1.75 * vn * nx
                    e["vy"] -= 1.75 * vn * ny
                    if t > self.duration * 0.35:
                        edge_dmg = (0.9 + abs(vn) * 0.03) * max(0.0, (t / self.duration - 0.35) / 0.65) * 1.5
                        e["hp"] -= edge_dmg
                    self.emit(t, "click", 0.25, 600 + self.rng.uniform(0, 300))
        for i in range(len(alive)):
            for j in range(i + 1, len(alive)):
                a, b = alive[i], alive[j]
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                d = math.hypot(dx, dy)
                min_d = a["r"] + b["r"]
                if d < min_d and d > 1e-6:
                    nx, ny = dx / d, dy / d
                    overlap = min_d - d
                    a["x"] -= nx * overlap * 0.5
                    a["y"] -= ny * overlap * 0.5
                    b["x"] += nx * overlap * 0.5
                    b["y"] += ny * overlap * 0.5
                    rvx, rvy = b["vx"] - a["vx"], b["vy"] - a["vy"]
                    vn = rvx * nx + rvy * ny
                    if vn < 0:
                        imp = -(1.6 * vn) * 0.5
                        a["vx"] -= imp * nx
                        a["vy"] -= imp * ny
                        b["vx"] += imp * nx
                        b["vy"] += imp * ny
                        dmg = min(58.0, 16.0 + abs(vn) * 0.22 * dmg_scale)
                        a["hp"] -= dmg
                        b["hp"] -= dmg
                        if self.rng.random() < 0.3:
                            self.emit(t, "pop", 0.35, 650 + self.rng.uniform(0, 450))
        for e in alive:
            if e["hp"] <= 0:
                e["alive"] = False
                self.eliminated += 1
                for k in range(10):
                    ang = math.tau * k / 10 + self.rng.random() * 0.3
                    self.particles.append({
                        "x": e["x"], "y": e["y"],
                        "vx": math.cos(ang) * self.rng.uniform(120, 380),
                        "vy": math.sin(ang) * self.rng.uniform(120, 380),
                        "r": self.rng.uniform(4, 10),
                        "color_idx": e["id"],
                        "life": 1.0,
                    })
                self.emit(t, "elimination", 0.8, 140.0)
        remaining = [e for e in self.entrants if e["alive"]]
        if len(remaining) <= 1:
            self._finish(t)

    def _finish(self, t: float) -> None:
        if self.state == "finished":
            return
        self.state = "finished"
        remaining = [e for e in self.entrants if e["alive"]]
        self.winner = remaining[0]["id"] if remaining else None
        self.finished_time = t
        self.winner = self.winner or 1
        self.banner = f"Winner #{self.winner}"
        self.emit(t, "win", 0.95, 392.0)

    def draw(self, c: Canvas, t: float) -> None:
        shrink = max(self.shrink_floor, 1.0 - (1.0 - self.shrink_floor) * min(1.0, t / (self.duration * 0.72)))
        radius = self.arena_r * (shrink if self.state != "finished" else self.shrink_floor)
        rim = self.palette[0]
        c.circle(self.center[0], self.center[1], radius + 10, fill=None, outline=rim, width=14)
        c.circle(self.center[0], self.center[1], radius + 2, fill=None, outline=(255, 255, 255, 35), width=2)
        for p in self.particles:
            if p["x"] < 0 or p["x"] > 1080 or p["y"] < 0 or p["y"] > 1920:
                continue
            c.circle(p["x"], p["y"], p["r"], fill=self.ball_color(int(p["color_idx"])))
        for e in self.entrants:
            if not e["alive"]:
                continue
            col = self.ball_color(e["id"])
            r = e["r"] * (0.72 + 0.28 * max(0.0, e["hp"]) / 100.0)
            self.draw_ball(c, e["x"], e["y"], r, col, outline=mix(col, (0, 0, 0), 0.35))
            c.text(e["x"], e["y"] + 1, str(e["id"]), 26, (255, 255, 255), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
            # hp bar
            bar_w = 54
            frac = max(0.0, min(1.0, e["hp"] / 100.0))
            c.rect(e["x"] - bar_w / 2, e["y"] + r + 10, e["x"] + bar_w / 2, e["y"] + r + 16, fill=(255, 255, 255, 45))
            c.rect(e["x"] - bar_w / 2, e["y"] + r + 10, e["x"] - bar_w / 2 + bar_w * frac, e["y"] + r + 16, fill=col)
        if self.state == "finished" and self.winner is not None:
            col = self.ball_color(self.winner)
            c.circle(self.center[0], self.center[1], 74, fill=col, outline=(255, 255, 255, 180), width=5)
            c.text(self.center[0], self.center[1] + 1, str(self.winner), 60, (255, 255, 255), anchor="mm",
                   stroke_width=3, stroke_fill=(0, 0, 0))

    def overlay(self) -> dict[str, Any]:
        alive = sum(1 for e in self.entrants if e["alive"])
        pick_val = str(self.spec.get("prediction_choice", "1"))
        pick_col = None
        try:
            pick_idx = int("".join(ch for ch in pick_val if ch.isdigit()) or "1")
            pick_col = self.ball_color(pick_idx)
        except ValueError:
            pick_col = self.palette[1]
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": f"Left {alive}",
            "pick": f"Pick #{pick_val}",
            "pick_color": pick_col,
            "banner": self.banner,
        }

    def summary(self) -> dict[str, Any]:
        s = super().summary()
        s.update({"eliminated": self.eliminated, "winner": self.winner})
        return s


# ---------------------------------------------------------------------------
# E. Race and Pick One
# ---------------------------------------------------------------------------
class ModeE(BaseMode):
    sub_format = "E"
    label = "Race and Pick One"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.powers = list(r.get("launch_power", [0.96, 1.00, 1.04, 0.98]))
        self.lanes = len(self.powers)
        self.lane_x = [200.0, 427.0, 653.0, 880.0][: self.lanes]
        for i in range(self.lanes, 4):
            self.lane_x[i] = 200.0 + 226.6 * i
        self.start_y = 1120.0
        self.finish_y = 500.0
        self.dist = self.start_y - self.finish_y
        # Same rule per lane, one variable (launch power). Higher power adds hop
        # distance but costs recovery time -> deterministic photo finish.
        self.factors = [p / (0.72 + 0.28 * p * p) for p in self.powers]
        slowest = min(self.factors)
        winner_t = max(6.0, self.duration - 2.45)
        self.scale = winner_t * slowest
        self.finish_times = [self.scale / f for f in self.factors]
        order = sorted(range(self.lanes), key=lambda i: self.finish_times[i])
        self.place = {lane: rank + 1 for rank, lane in enumerate(order)}
        self.winner = order[0]
        self.winner_time = self.finish_times[self.winner]
        self.finished_time = None
        self.confetti: list[dict[str, float]] = []
        self.last_hop: list[int] = [0] * self.lanes
        self.emit(0.04, "click", 0.5, 720.0)

    def _progress(self, lane: int, t: float) -> float:
        return min(1.0, t / self.finish_times[lane])

    def step(self, t: float, dt: float) -> None:
        for lane in range(self.lanes):
            if t < self.finish_times[lane]:
                hop_idx = int(t / 0.42 + lane * 0.23)
                if hop_idx > self.last_hop[lane]:
                    self.last_hop[lane] = hop_idx
                    if self.rng.random() < 0.35:
                        self.emit(t, "note", 0.22, PENTATONIC[(hop_idx + lane * 2) % len(PENTATONIC)])
        if self.finished_time is None and t >= self.winner_time:
            self.finished_time = t
            self.banner = f"Winner #{self.winner + 1}"
            self.emit(t, "win", 0.95, 392.0)
            self.state = "finished"
            for k in range(60):
                self.confetti.append({
                    "x": self.lane_x[self.winner] + self.rng.uniform(-30, 30),
                    "y": self.finish_y + self.rng.uniform(-10, 20),
                    "vx": self.rng.uniform(-260, 260),
                    "vy": self.rng.uniform(-520, -120),
                    "r": self.rng.uniform(5, 12),
                    "ci": k,
                })
        if self.state == "finished":
            for p in self.confetti:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vy"] += 720.0 * dt

    def draw(self, c: Canvas, t: float) -> None:
        pal = self.palette
        # track backgrounds and finish/start lines
        for i, x in enumerate(self.lane_x):
            c.rounded_rect(x - 92, self.finish_y - 40, x + 92, self.start_y + 40, 34,
                           fill=(255, 255, 255, 16), outline=(*pal[0], 90), width=3)
        c.line([(140, self.finish_y - 40), (940, self.finish_y - 40)], fill=mix(pal[0], (255, 255, 255), 0.4), width=6)
        for k in range(16):
            c.rect(150 + k * 50, self.finish_y - 52, 172 + k * 50, self.finish_y - 40,
                   fill=(250, 250, 250) if k % 2 == 0 else (45, 45, 45))
        c.line([(140, self.start_y + 40), (940, self.start_y + 40)], fill=(255, 255, 255, 80), width=4)
        for lane, x in enumerate(self.lane_x):
            p = self._progress(lane, t)
            base_y = self.start_y - p * self.dist
            hop_phase = (t * 2.2 + lane * 0.37) * math.pi
            hop = -abs(math.sin(hop_phase)) * 18.0 if p < 1.0 else 0.0
            y = base_y + hop
            col = self.ball_color(lane + 1)
            r = 32.0
            # motion trail
            if p < 1.0:
                for k in range(1, 4):
                    c.circle(x, min(self.start_y, y + k * 18), r * (1 - k * 0.18), fill=(*col, 42 - k * 9))
            self.draw_ball(c, x, y, r, col, outline=mix(col, (0, 0, 0), 0.35))
            c.text(x, y + 1, str(lane + 1), 28, (255, 255, 255), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
            if p >= 1.0:
                place = self.place[lane]
                c.text(x, self.finish_y - 74, f"#{place}", 28, mix(col, (255, 255, 255), 0.5), anchor="mm",
                       stroke_width=2, stroke_fill=(0, 0, 0))
            else:
                c.text(x, self.finish_y - 74, f"Lane {lane + 1}", 24, (230, 230, 230), anchor="mm")
        for p in self.confetti:
            if 0 < p["x"] < 1080 and 0 < p["y"] < 1920:
                c.circle(p["x"], p["y"], p["r"], fill=self.ball_color(int(p["ci"])))

    def overlay(self) -> dict[str, Any]:
        pick = str(self.spec.get("prediction_choice", "1"))
        pick_idx = max(0, min(self.lanes - 1, int("".join(ch for ch in pick if ch.isdigit()) or "1") - 1))
        done = sum(1 for ft in self.finish_times if self.current_t >= ft)
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": f"Finished {done} / {self.lanes}",
            "pick": f"Pick #{pick}",
            "pick_color": self.ball_color(pick_idx + 1),
            "banner": self.banner,
        }

    def summary(self) -> dict[str, Any]:
        s = super().summary()
        s.update({"winner": self.winner + 1, "finish_times": [round(x, 3) for x in self.finish_times]})
        return s


# ---------------------------------------------------------------------------
# F. Evolve or Hazard
# ---------------------------------------------------------------------------
class ModeF(BaseMode):
    sub_format = "F"
    label = "Evolve or Hazard"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.target_stage = int(r.get("target_evolutions", 8))
        self.g = float(r.get("gravity", 1400.0))
        self.e = float(r.get("restitution", 0.88))
        self.h = float(r.get("drop_height", 520.0))
        self.wall_l, self.wall_r = 150.0, 930.0
        self.floor_y = 1130.0
        self.hold = 0.9
        self.x = 350.0
        self.y = self.floor_y - 32 - self.h
        self.vx = float(r.get("start_vx", 310.0))
        self.vy = 0.0
        self.r = 26.0
        self.stage = 0
        self.t_prev = 0.0
        self.hit_stage_time: list[float] = []
        self.bounce_xs: list[float] = []
        self.hazards: list[tuple[float, float]] = []
        self.payoff_t: float | None = None
        self.particles: list[dict[str, float]] = []
        self._predict_hazards()
        self.emit(0.04, "click", 0.4, 700.0)

    def _predict_hazards(self) -> None:
        # Use the exact same integration resolution as step() so hazard strips
        # can sit close to the ball's deterministic path without being hit.
        x, y, vx, vy = self.x, self.y, self.vx, 0.0
        r = 26.0
        h = (1.0 / 30.0) / 4.0
        xs: list[float] = []
        for _frame in range(int((self.duration - self.hold) * 30)):
            for _sub in range(4):
                vy += self.g * h
                x += vx * h
                y += vy * h
                if x < self.wall_l + r:
                    x = self.wall_l + r
                    vx = abs(vx)
                elif x > self.wall_r - r:
                    x = self.wall_r - r
                    vx = -abs(vx)
                if y >= self.floor_y - r and vy > 0:
                    xs.append(x)
                    y = self.floor_y - r
                    vy = -abs(vy) * self.e
                    if abs(vy) < 70:
                        break
            if len(xs) >= self.target_stage + 1:
                break
        self.bounce_xs = xs
        half = 24.0
        chosen: list[tuple[float, float]] = []
        margin = 58.0
        for bx in xs:
            for side in (1, -1):
                left = bx + side * (margin + half) - half
                right = left + 2 * half
                if left < self.wall_l + 8 or right > self.wall_r - 8:
                    continue
                if any(a - 18 <= bx <= b + 18 for a, b in [(left, right)]):
                    continue
                if any(not (right < a - 14 or left > b + 14) for a, b in chosen):
                    continue
                if any(a - 18 <= other <= b + 18 for other in xs for a, b in [(left, right)]):
                    continue
                chosen.append((left, right))
                if len(chosen) >= 4:
                    break
            if len(chosen) >= 4:
                break
        self.hazards = chosen

    def _safe(self, x: float) -> bool:
        return not any(a <= x <= b for a, b in self.hazards)

    def step(self, t: float, dt: float) -> None:
        if self.state == "finished":
            for p in self.particles:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vy"] += 520.0 * dt
            if self.banner and self.payoff_t is not None and t > self.payoff_t + 1.4:
                self.banner = None
            return
        if t < self.hold:
            return
        steps = 4
        h = dt / steps
        for _ in range(steps):
            self.vy += self.g * h
            self.x += self.vx * h
            self.y += self.vy * h
            if self.x < self.wall_l + self.r:
                self.x = self.wall_l + self.r
                self.vx = abs(self.vx)
            elif self.x > self.wall_r - self.r:
                self.x = self.wall_r - self.r
                self.vx = -abs(self.vx)
            if self.y >= self.floor_y - self.r and self.vy > 0:
                self.y = self.floor_y - self.r
                if not self._safe(self.x):
                    self.emit(t, "elimination", 0.9, 150.0)
                    self.stage = 0
                    self.r = 26.0
                    self.vy = -abs(self.vy) * 0.55
                    self.banner = "Hazard reset!"
                    continue
                self.vy = -abs(self.vy) * self.e
                self.stage += 1
                self.r = min(48.0, 26.0 + self.stage * 2.4)
                freq = PENTATONIC[(self.stage - 1) % len(PENTATONIC)]
                self.emit(t, "bounce", 0.4 + 0.08 * self.stage, 160.0 + 30 * self.stage)
                self.emit(t, "note", 0.5, freq)
                self.hit_stage_time.append(t)
                if self.stage >= self.target_stage:
                    self._finish(t)
                    return

    def _finish(self, t: float) -> None:
        self.state = "finished"
        self.finished_time = t
        self.payoff_t = t
        self.banner = f"Evolved x{self.target_stage}"
        self.emit(t, "payoff", 1.0, 329.63)
        for k in range(48):
            ang = math.tau * k / 48
            speed = self.rng.uniform(160, 520)
            self.particles.append({
                "x": self.x, "y": self.y,
                "vx": math.cos(ang) * speed,
                "vy": math.sin(ang) * speed - 140,
                "r": self.rng.uniform(4, 11),
                "ci": k,
            })

    def draw(self, c: Canvas, t: float) -> None:
        pal = self.palette
        # arena side walls and floor
        c.line([(self.wall_l, 470), (self.wall_l, self.floor_y)], fill=pal[0], width=12)
        c.line([(self.wall_r, 470), (self.wall_r, self.floor_y)], fill=pal[0], width=12)
        c.line([(self.wall_l, self.floor_y), (self.wall_r, self.floor_y)], fill=mix(pal[0], (255, 255, 255), 0.25), width=14)
        # hazard zones with spikes
        for a, b in self.hazards:
            c.rect(a, self.floor_y - 14, b, self.floor_y + 6, fill=self.palette[2])
            spikes = max(2, int((b - a) / 16))
            for k in range(spikes):
                sx = a + (k + 0.5) * (b - a) / spikes
                c.polygon([(sx - 7, self.floor_y - 14), (sx + 7, self.floor_y - 14), (sx, self.floor_y - 44)], fill=self.palette[2])
        # safe pads glow
        if self.hazards:
            cursor = self.wall_l + 8
            for a, b in sorted(self.hazards):
                if a > cursor:
                    c.rect(cursor, self.floor_y - 4, a - 6, self.floor_y + 6, fill=(*self.palette[1], 120))
                cursor = b + 6
        # ball with halo layers
        col = self.ball_color(self.stage)
        if self.stage > 0:
            for layer in range(min(self.stage, 6)):
                rr = self.r + 8 + layer * 7
                c.circle(self.x, self.y, rr, fill=None, outline=(*self.ball_color(layer + 1), 110 - layer * 12), width=3)
        self.draw_ball(c, self.x, self.y, self.r, col, outline=mix(col, (0, 0, 0), 0.35))
        if self.stage > 0:
            c.text(self.x, self.y + 1, str(self.stage), 24, (255, 255, 255), anchor="mm",
                   stroke_width=2, stroke_fill=(0, 0, 0))
        for p in self.particles:
            if 0 < p["x"] < 1080 and 0 < p["y"] < 1920:
                c.circle(p["x"], p["y"], p["r"], fill=self.ball_color(int(p["ci"])))

    def overlay(self) -> dict[str, Any]:
        pick = str(self.spec.get("prediction_choice", "evolve"))
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": f"Evolve {self.stage} / {self.target_stage}",
            "pick": f"Pick: {pick}",
            "pick_color": self.palette[1],
            "banner": self.banner,
        }

    def summary(self) -> dict[str, Any]:
        s = super().summary()
        s.update({"stage": self.stage, "hazards": len(self.hazards), "bounces": [round(x, 2) for x in self.hit_stage_time]})
        return s


# ---------------------------------------------------------------------------
# G. Chain Reaction (flat 2D)
# ---------------------------------------------------------------------------
class ModeG(BaseMode):
    sub_format = "G"
    label = "Chain Reaction"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.dominoes = int(r.get("dominoes", 8))
        self.blocks = int(r.get("blocks", 8))
        self.start_t = float(r.get("start_seconds", 0.7))
        self.domino_gap = float(r.get("domino_gap_seconds", 0.38))
        self.fall_dur = float(r.get("domino_fall_seconds", 0.45))
        self.ball_roll_start = self.start_t + self.dominoes * self.domino_gap + 0.20
        self.ball_roll_dur = float(r.get("ball_roll_seconds", 2.55))
        self.trigger_t = self.ball_roll_start + self.ball_roll_dur + 0.05
        self.blocks_start = self.trigger_t + 0.15
        self.blocks_gap = float(r.get("block_gap_seconds", 0.22))
        self.emit(0.04, "click", 0.5, 760.0)
        for i in range(self.dominoes):
            self.emit(self.start_t + i * self.domino_gap, "click", 0.35 + 0.04 * i, 820 + i * 62)
        self.emit(self.ball_roll_start, "sweep", 0.55, 260.0)

    def step(self, t: float, dt: float) -> None:
        if self.state == "running" and t >= self.trigger_t:
            self.emit(self.trigger_t, "payoff", 0.95, 349.23)
            self.banner = "Chain complete!"
            self.finished_time = self.trigger_t
            self.state = "finished"
        if self.state == "finished":
            if t >= self.blocks_start:
                idx = int((t - self.blocks_start) / self.blocks_gap)
                if idx < self.blocks:
                    total = idx * self.blocks_gap
                    prev = int((t - dt - self.blocks_start) / self.blocks_gap)
                    if total >= 0 and prev != idx:
                        self.emit(t, "note", 0.5, PENTATONIC[idx % len(PENTATONIC)])
            if self.banner and self.finished_time is not None and t > self.finished_time + 1.6:
                self.banner = None

    def draw(self, c: Canvas, t: float) -> None:
        pal = self.palette
        # --- stage 1: striker and dominoes on a left shelf ----------------
        base_y = 1030.0
        c.rounded_rect(128, base_y, 640, base_y + 26, 12, fill=mix(pal[0], self.bg, 0.45))
        # striker slides in to push the first domino
        push_frac = max(0.0, min(1.0, (t - (self.start_t - 0.55)) / 0.55))
        striker_x = 86 + push_frac * 46
        self.draw_ball(c, striker_x, base_y - 22, 20, pal[1], outline=mix(pal[1], (0, 0, 0), 0.3))
        start_x = 172.0
        for i in range(self.dominoes):
            x = start_x + i * 58.0
            t_fall = self.start_t + i * self.domino_gap
            frac = max(0.0, min(1.0, (t - t_fall) / self.fall_dur))
            ang = frac * (math.pi / 2) * 0.95
            h, w = 116.0, 22.0
            tip_x = x + math.sin(ang) * h
            tip_y = base_y - math.cos(ang) * h
            nx = math.sin(ang + math.pi / 2)
            ny = -math.cos(ang + math.pi / 2)
            hw = w / 2
            pts = [
                (x - nx * hw, base_y - ny * hw),
                (x + nx * hw, base_y + ny * hw),
                (tip_x + nx * hw, tip_y + ny * hw),
                (tip_x - nx * hw, tip_y - ny * hw),
            ]
            col = self.ball_color(i)
            c.polygon(pts, fill=col, outline=mix(col, (0, 0, 0), 0.35))
            # highlight stripe near the top of each domino
            if frac < 0.6:
                c.circle(tip_x - nx * 2, tip_y - ny * 2, 0.0 + 4.5, fill=(255, 255, 255, 150))

        # --- stage 2: ramp, rolling ball and bell on the right ------------
        ramp_x0, ramp_y0 = 648.0, 800.0
        ramp_x1, ramp_y1 = 838.0, 1012.0
        c.line([(ramp_x0, ramp_y0), (ramp_x1, ramp_y1)], fill=pal[0], width=12)
        c.line([(ramp_x0, ramp_y0 + 8), (ramp_x1, ramp_y1 + 8)], fill=(255, 255, 255, 40), width=2)
        if t >= self.ball_roll_start:
            frac = min(1.0, (t - self.ball_roll_start) / self.ball_roll_dur)
            bx = ramp_x0 + (ramp_x1 - ramp_x0) * frac
            by = ramp_y0 + (ramp_y1 - ramp_y0) * frac - 28
            self.draw_ball(c, bx, by, 26, pal[1])
        else:
            self.draw_ball(c, ramp_x0 - 18, ramp_y0 - 28, 26, pal[1])
        ring = 1.0 + 0.16 * math.sin((t - self.trigger_t) * 22.0) if t >= self.trigger_t else 1.0
        c.circle(ramp_x1, ramp_y1 + 10, 44 * ring, fill=pal[2] if t >= self.trigger_t else mix(pal[2], self.bg, 0.4))
        c.circle(ramp_x1, ramp_y1 + 10, 17, fill=(255, 255, 255, 180))

        # --- stage 3: block shelf at the top, cascading on the bell -------
        shelf_y = 690.0
        c.rounded_rect(160, shelf_y, 604, shelf_y + 18, 9, fill=mix(pal[0], self.bg, 0.45))
        for i in range(self.blocks):
            col_i, row_i = i % 4, i // 4
            rest_x = 196.0 + col_i * 106.0
            rest_y = 640.0 - row_i * 74.0
            t_b = self.blocks_start + i * self.blocks_gap
            frac = max(0.0, min(1.0, (t - t_b) / 0.55)) if t >= self.trigger_t else 0.0
            x = rest_x + frac * (col_i - 1.5) * 26.0
            y = rest_y - frac * 46.0
            ang = frac * (math.pi * 1.2 + i * 0.18)
            s = 32
            corners = [(-s, -s), (s, -s), (s, s), (-s, s)]
            pts = [
                (x + cx * math.cos(ang) - cy * math.sin(ang), y + cx * math.sin(ang) + cy * math.cos(ang))
                for cx, cy in corners
            ]
            col = self.ball_color(i)
            c.polygon(pts, fill=col, outline=mix(col, (0, 0, 0), 0.35))
            c.circle(x - 8 * math.cos(ang), y - 8 * math.sin(ang), 4.5, fill=(255, 255, 255, 130))

        # --- stage progress dots inside the safe area ---------------------
        stage = 1 if t < self.ball_roll_start else (2 if t < self.trigger_t else 3)
        for i in range(3):
            active = stage >= i + 1
            col = self.ball_color(i + 1) if active else (255, 255, 255, 50)
            c.circle(500 + i * 40, 448, 10, fill=col)

    def overlay(self) -> dict[str, Any]:
        if self.finished_time is not None:
            stage = 3
        elif self.current_t >= self.ball_roll_start:
            stage = 2
        else:
            stage = 1
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": f"Stage {stage} / 3",
            "pick": "",
            "pick_color": None,
            "banner": self.banner,
        }


# ---------------------------------------------------------------------------
# H. Versus Split Screen
# ---------------------------------------------------------------------------
class ModeH(BaseMode):
    sub_format = "H"
    label = "Versus Split Screen"

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        r = self.rule
        self.target_escapes = int(r.get("target_escapes", 14))
        self.spawn_per_escape = int(r.get("spawn_per_escape", 2))
        self.start_balls = int(r.get("start_balls", 8))
        self.gap_left = float(r.get("gap_half_width_left_deg", 14.0))
        self.gap_right = float(r.get("gap_half_width_right_deg", 26.0))
        self.arena_radius = float(r.get("arena_radius", 200.0))
        self.ball_r = float(r.get("ball_radius", 8.0))
        self.speed_min = float(r.get("spawn_speed_min", 280.0))
        self.speed_max = float(r.get("spawn_speed_max", 430.0))
        self.sides = []
        for idx, (cx, half) in enumerate(((285.0, self.gap_left), (795.0, self.gap_right))):
            params = ArenaParams(
                cx=cx, cy=800.0, radius=self.arena_radius, ball_radius=self.ball_r,
                gravity=float(r.get("gravity", 0.0)), restitution=float(r.get("restitution", 0.98)),
                friction=0.0, damping=1.0, substeps=2,
                gap_angle_deg=90.0, gap_half_width_deg=half, max_balls=260,
            )
            arena = CircleArena(params, np.random.default_rng(self.seed + 17 * (idx + 1)))
            side_rng = random.Random(self.seed * 31 + idx)
            for j in range(self.start_balls):
                ang = side_rng.uniform(0, math.tau)
                dist = side_rng.uniform(0.10, 0.75) * (self.arena_radius - self.ball_r)
                spd = side_rng.uniform(self.speed_min, self.speed_max)
                va = side_rng.uniform(0, math.tau)
                arena.add_ball(cx + math.cos(ang) * dist, 800 + math.sin(ang) * dist,
                               math.cos(va) * spd, math.sin(va) * spd)
            self.sides.append({"arena": arena, "escaped": 0, "label": "WIDE" if idx else "NARROW", "rng": side_rng})
        self.winner: int | None = None
        self.burst_particles: list[dict[str, float]] = []
        self.trigger_t: float | None = None
        self.emit(0.04, "pop", 0.4, 520.0)

    def step(self, t: float, dt: float) -> None:
        if self.state == "running":
            for idx, side in enumerate(self.sides):
                evs = side["arena"].step(dt, t)
                escapes = sum(1 for kind, _ in evs if kind == "escape")
                for kind, inten in evs:
                    if kind == "escape":
                        self.emit(t, "sweep", 0.35 + 0.3 * inten, 230.0 + idx * 90 + side["escaped"] * 10)
                    elif kind == "collision" and inten > 0.55 and self.rng.random() < 0.15:
                        self.emit(t, "pop", inten * 0.5, 600 + 500 * inten)
                if escapes:
                    side["escaped"] += escapes
                    srng = side["rng"]
                    for _ in range(self.spawn_per_escape * escapes):
                        ang = srng.uniform(0, math.tau)
                        dist = srng.uniform(0.0, 0.80) * (self.arena_radius - self.ball_r)
                        spd = srng.uniform(self.speed_min, self.speed_max)
                        va = srng.uniform(0, math.tau)
                        side["arena"].add_ball(
                            side["arena"].params.cx + math.cos(ang) * dist,
                            800 + math.sin(ang) * dist,
                            math.cos(va) * spd, math.sin(va) * spd,
                        )
                if side["escaped"] >= self.target_escapes and self.winner is None:
                    self._finish(t, idx)
        elif self.state == "burst":
            for p in self.burst_particles:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vy"] += 560.0 * dt
            if self.trigger_t is not None and t - self.trigger_t >= 1.0:
                self.state = "cleared"

    def _finish(self, t: float, side_idx: int) -> None:
        self.winner = side_idx
        self.trigger_t = t
        self.finished_time = t
        self.state = "burst"
        self.banner = f"{self.sides[side_idx]['label']} WINS"
        self.emit(t, "win", 1.0, 392.0 if side_idx else 329.63)
        arena = self.sides[side_idx]["arena"]
        self.burst_particles = arena.burst(np.random.default_rng(self.seed + 99), speed=320.0)

    def draw(self, c: Canvas, t: float) -> None:
        pal = self.palette
        for idx, side in enumerate(self.sides):
            arena = side["arena"]
            p = arena.params
            rim = pal[0] if idx == 0 else pal[2]
            if self.state == "burst" and self.winner == idx:
                for part in self.burst_particles:
                    c.circle(part["x"], part["y"], part["r"], fill=self.ball_color(int(part["angle"] * 10)))
                c.circle(p.cx, p.cy, p.radius + 8, fill=None, outline=rim, width=10)
            else:
                c.arc(p.cx, p.cy, p.radius + 8, start=90 + p.gap_half_width_deg,
                      end=450 - p.gap_half_width_deg, fill=rim, width=12)
                for i in range(arena.n):
                    self.draw_ball(c, float(arena.x[i]), float(arena.y[i]), float(arena.radii[i]),
                                   self.ball_color(i + idx * 2), shade=False)
            c.text(p.cx, 566, side["label"], 30, rim, anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
            c.text(p.cx, 1018, f"{side['escaped']} / {self.target_escapes}", 34, (240, 240, 240), anchor="mm",
                   stroke_width=2, stroke_fill=(0, 0, 0))
        # versus divider
        c.line([(540, 520), (540, 1040)], fill=(255, 255, 255, 60), width=4)
        c.circle(540, 800, 30, fill=mix(pal[0], pal[2], 0.5))
        c.text(540, 801, "VS", 22, (255, 255, 255), anchor="mm")

    def overlay(self) -> dict[str, Any]:
        return {
            "hook": self.spec.get("hook_text", ""),
            "counter": f"Escapes: {self.sides[0]['escaped']} vs {self.sides[1]['escaped']}",
            "pick": self.spec.get("single_variable", ""),
            "pick_color": None,
            "banner": self.banner,
        }

    def summary(self) -> dict[str, Any]:
        s = super().summary()
        s.update({
            "winner": self.winner,
            "left_escapes": self.sides[0]["escaped"],
            "right_escapes": self.sides[1]["escaped"],
        })
        return s


MODE_CLASSES = {
    "A": ModeA,
    "B": ModeB,
    "C": ModeC,
    "D": ModeD,
    "E": ModeE,
    "F": ModeF,
    "G": ModeG,
    "H": ModeH,
}


def create_mode(spec: dict[str, Any]) -> BaseMode:
    fmt = spec.get("sub_format")
    if fmt not in MODE_CLASSES:
        raise ValueError(f"Unsupported sub-format: {fmt!r}")
    return MODE_CLASSES[fmt](spec)
