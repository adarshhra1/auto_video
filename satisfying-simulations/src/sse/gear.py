"""Internal ring gear + planet spiked-ball meshing geometry.

One source of truth shared by physics (engine colliders/sensors),
validation and the theme renderer, so the teeth you see are exactly
the teeth that collide / split.

Geometry (standard gear proportions, module ``m``):
  ring pitch radius  Rp = m * N_ring / 2   (internal teeth point inward)
  ball pitch radius  rb = m * N_ball / 2   (external teeth point outward)
  centre orbit radius    = Rp - rb         (pitch circles tangent)
  addendum = m, dedendum = 1.25 m
  ring tooth: tip Rp - m,    root Rp + 1.25 m
  ball tooth: tip rb + m,    root rb - 1.25 m
Tooth thickness at the pitch circle is half the circular pitch,
scaled by ``backlash`` (< 1) so trapezoid flanks never visually
overlap while meshing.

Rolling without slipping inside a fixed ring:
  ball spin  omega_ball = -omega_orbit * (N_ring - N_ball) / N_ball
  phase      phi(theta) = pi / N_ball
                          - ((N_ring - N_ball) / N_ball) * theta
where theta is the orbit angle (direction from arena centre to ball
centre) and phi is the ball rotation.  With ring tooth centres at
2*pi*i/N_ring this puts a ball tooth *gap* centred on the outward
contact direction exactly when a ring tooth is centred there, for
every theta:  N_ball * (theta - phi) / (2*pi)
              = N_ring * theta / (2*pi) - 1/2.
Teeth therefore interleave into gaps continuously - the satisfying
gear mesh - with no phase drift however the orbit speed varies
(music envelope included), because phi is a pure function of theta.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_BACKLASH = 0.92


@dataclass(frozen=True)
class GearMesh:
    ring_teeth: int
    ball_teeth: int
    module_px: float
    backlash: float = DEFAULT_BACKLASH

    @property
    def ring_pitch_radius(self) -> float:
        return self.module_px * self.ring_teeth / 2.0

    @property
    def ball_pitch_radius(self) -> float:
        return self.module_px * self.ball_teeth / 2.0

    @property
    def orbit_radius(self) -> float:
        return self.ring_pitch_radius - self.ball_pitch_radius

    @property
    def ring_tip_radius(self) -> float:
        return self.ring_pitch_radius - self.module_px

    @property
    def ring_root_radius(self) -> float:
        return self.ring_pitch_radius + 1.25 * self.module_px

    @property
    def ball_tip_radius(self) -> float:
        return self.ball_pitch_radius + self.module_px

    @property
    def ball_root_radius(self) -> float:
        return self.ball_pitch_radius - 1.25 * self.module_px

    @property
    def spin_ratio(self) -> float:
        """Ball spin per unit orbit angular speed (rolling, internal)."""
        return -(self.ring_teeth - self.ball_teeth) / self.ball_teeth

    def ball_phase(self, orbit_angle: float) -> float:
        """Ball rotation locked to orbit angle so teeth mesh."""
        return math.pi / self.ball_teeth + self.spin_ratio * orbit_angle

    def ball_center(self, center, orbit_angle: float):
        return (center[0] + self.orbit_radius * math.cos(orbit_angle),
                center[1] + self.orbit_radius * math.sin(orbit_angle))

    # -- tooth polygons ----------------------------------------------
    def _half_angles(self, teeth: int, pitch_radius: float,
                     tip_radius: float, root_radius: float):
        """(tip, pitch, root) tooth half-angles, trapezoid flank.

        Linear tooth thickness shrinks toward the tip and widens
        toward the root; angular half-widths follow from the pitch
        half-thickness (backlash-scaled quarter circular pitch).
        """
        pitch_half_thick = (math.pi * self.module_px / 2.0) * self.backlash / 2.0
        # thickness factors: tip 0.55x, root 1.25x of pitch thickness
        return (
            pitch_half_thick * 0.55 / tip_radius,
            pitch_half_thick / pitch_radius,
            pitch_half_thick * 1.25 / root_radius,
        )

    def ring_tooth_polygon(self, center, index: int):
        """World-space trapezoid of ring tooth ``index`` (points inward)."""
        a = 2.0 * math.pi * index / self.ring_teeth
        tip_hw, _, root_hw = self._half_angles(
            self.ring_teeth, self.ring_pitch_radius,
            self.ring_tip_radius, self.ring_root_radius)
        pts = []
        for radius, da in ((self.ring_root_radius, -root_hw),
                           (self.ring_tip_radius, -tip_hw),
                           (self.ring_tip_radius, tip_hw),
                           (self.ring_root_radius, root_hw)):
            pts.append((center[0] + radius * math.cos(a + da),
                        center[1] + radius * math.sin(a + da)))
        return pts

    def ball_tooth_polygon_local(self, index: int):
        """Ball-local trapezoid of tooth ``index`` (points outward)."""
        a = 2.0 * math.pi * index / self.ball_teeth
        tip_hw, _, root_hw = self._half_angles(
            self.ball_teeth, self.ball_pitch_radius,
            self.ball_tip_radius, self.ball_root_radius)
        pts = []
        for radius, da in ((self.ball_root_radius, -root_hw),
                           (self.ball_tip_radius, -tip_hw),
                           (self.ball_tip_radius, tip_hw),
                           (self.ball_root_radius, root_hw)):
            pts.append((radius * math.cos(a + da),
                        radius * math.sin(a + da)))
        return pts

    def ball_tooth_polygon(self, center, orbit_angle: float, index: int):
        """World-space ball tooth polygon at a given orbit angle."""
        bx, by = self.ball_center(center, orbit_angle)
        phi = self.ball_phase(orbit_angle)
        cos_p, sin_p = math.cos(phi), math.sin(phi)
        return [(bx + x * cos_p - y * sin_p, by + x * sin_p + y * cos_p)
                for x, y in self.ball_tooth_polygon_local(index)]


def gear_from_spec(sim: dict) -> GearMesh | None:
    """Parse simulation.mover.gear; None when the mover is not a gear."""
    mover = sim.get("mover") or {}
    gear = mover.get("gear")
    if not isinstance(gear, dict):
        return None
    return GearMesh(
        ring_teeth=int(gear["ring_teeth"]),
        ball_teeth=int(gear["ball_teeth"]),
        module_px=float(gear["module_px"]),
        backlash=float(gear.get("backlash", DEFAULT_BACKLASH)),
    )
