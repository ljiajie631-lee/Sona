"""Closed-form analytical spring physics engine for PySide6.

Ported from skevy/wobble (https://github.com/skevy/wobble, MIT License,
Copyright 2017 Adam Miskiewicz). Evaluates exact damped harmonic oscillator
equations matching Apple Core Animation (CASpringAnimation / SwiftUI springs)
at native display refresh rates (60-240 Hz) with zero idle CPU usage.
"""

import ctypes
import math
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication


class Spring:
    """Analytical damped harmonic oscillator spring (skevy/wobble MIT port)."""

    MAX_DELTA_TIME_MS = (1000.0 / 60.0) * 4.0

    def __init__(
        self,
        value=0.0,
        stiffness=360.0,
        damping=24.0,
        mass=1.0,
        overshoot_clamping=False,
        allows_overdamping=False,
        rest_velocity=0.0008,
        rest_displacement=0.0008,
    ):
        self.from_value = float(value)
        self.to_value = float(value)
        self.value = float(value)
        self.velocity = 0.0  # units / ms (matches skevy/wobble convention)
        self.initial_velocity = 0.0
        self.stiffness = float(stiffness)
        self.damping = float(damping)
        self.mass = float(mass)
        self.overshoot_clamping = bool(overshoot_clamping)
        self.allows_overdamping = bool(allows_overdamping)
        self.rest_velocity = float(rest_velocity)
        self.rest_displacement = float(rest_displacement)
        self._spring_time = 0.0
        self._last_ms = time.monotonic() * 1000.0
        self.animating = False

    def snap(self, value):
        v = float(value)
        self.from_value = v
        self.to_value = v
        self.value = v
        self.velocity = 0.0
        self.initial_velocity = 0.0
        self._spring_time = 0.0
        self.animating = False

    def retarget(
        self,
        to_value,
        stiffness=None,
        damping=None,
        mass=None,
        overshoot_clamping=None,
        add_velocity=0.0,
    ):
        """Smoothly redirect the spring to a new target, preserving current momentum."""
        target = float(to_value)
        if stiffness is not None:
            self.stiffness = float(stiffness)
        if damping is not None:
            self.damping = float(damping)
        if mass is not None:
            self.mass = float(mass)
        if overshoot_clamping is not None:
            self.overshoot_clamping = bool(overshoot_clamping)

        if (
            not self.animating
            and abs(target - self.value) <= self.rest_displacement
            and abs(self.velocity + add_velocity) <= self.rest_velocity
        ):
            self.snap(target)
            return False

        self.from_value = self.value
        self.to_value = target
        self.initial_velocity = self.velocity + float(add_velocity)
        self.velocity = self.initial_velocity
        self._spring_time = 0.0
        self._last_ms = time.monotonic() * 1000.0
        self.animating = True
        return True

    def impulse(self, delta_velocity):
        """Inject an instantaneous velocity kick (units / ms) into the oscillator."""
        self.retarget(self.to_value, add_velocity=delta_velocity)

    def advance(self, now_ms=None):
        """Advance analytical closed-form solution to now_ms. Returns True while moving."""
        if not self.animating:
            return False

        if now_ms is None:
            now_ms = time.monotonic() * 1000.0

        dt = now_ms - self._last_ms
        if dt < 0.0:
            dt = 0.0
        elif dt > self.MAX_DELTA_TIME_MS:
            dt = self.MAX_DELTA_TIME_MS
        self._last_ms = now_ms
        self._spring_time += dt

        c = self.damping
        m = self.mass
        k = self.stiffness
        to_val = self.to_value
        x0 = to_val - self.from_value
        v0 = -self.initial_velocity

        zeta = c / (2.0 * math.sqrt(k * m))
        omega0 = math.sqrt(k / m) / 1000.0  # rad / ms
        if zeta > 1.0 and not self.allows_overdamping:
            zeta = 1.0

        t = self._spring_time
        if zeta < 1.0:
            # Underdamped (elastic oscillation with smooth decay)
            omega1 = omega0 * math.sqrt(1.0 - zeta * zeta)
            env = math.exp(-zeta * omega0 * t)
            s = math.sin(omega1 * t)
            cs = math.cos(omega1 * t)
            b = (v0 + zeta * omega0 * x0) / omega1
            osc = to_val - env * (b * s + x0 * cs)
            vel = (
                zeta * omega0 * env * (b * s + x0 * cs)
                - env * (cs * (v0 + zeta * omega0 * x0) - omega1 * x0 * s)
            )
        elif zeta == 1.0:
            # Critically damped (snappy, zero overshoot)
            env = math.exp(-omega0 * t)
            osc = to_val - env * (x0 + (v0 + omega0 * x0) * t)
            vel = env * (v0 * (t * omega0 - 1.0) + t * x0 * (omega0 * omega0))
        else:
            # Overdamped
            omega2 = omega0 * math.sqrt(zeta * zeta - 1.0)
            env = math.exp(-zeta * omega0 * t)
            sh = math.sinh(omega2 * t)
            ch = math.cosh(omega2 * t)
            a = v0 + zeta * omega0 * x0
            osc = to_val - env * (a * sh + omega2 * x0 * ch) / omega2
            vel = (
                env * zeta * omega0 * (a * sh + omega2 * x0 * ch) / omega2
                - env * (omega2 * ch * a + omega2 * omega2 * x0 * sh) / omega2
            )

        self.value = osc
        self.velocity = vel

        overshooting = False
        if self.overshoot_clamping:
            if self.from_value < to_val:
                overshooting = self.value > to_val
            elif self.from_value > to_val:
                overshooting = self.value < to_val

        at_rest = (
            abs(self.velocity) <= self.rest_velocity
            and abs(to_val - self.value) <= self.rest_displacement
        )

        if overshooting or at_rest:
            self.value = to_val
            self.velocity = 0.0
            self.animating = False
            return False
        return True


def native_interval_ms(widget=None):
    """Match the monitor's native refresh rate (up to 240 Hz)."""
    scr = None
    if widget is not None:
        try:
            scr = widget.screen()
        except Exception:
            scr = None
    if scr is None:
        app = QApplication.instance()
        if app is not None:
            scr = app.primaryScreen()
    hz = scr.refreshRate() if scr else 120.0
    if not hz or hz < 60.0:
        hz = 120.0
    return max(4, int(1000.0 / min(240.0, hz)))


class SpringDriver:
    """Shared native-refresh-rate driver for Qt widgets; stops automatically at rest."""

    def __init__(self):
        self._tasks = []  # list of (owner_id, callback)
        self._timer = None
        self._hi_res = False

    def _set_hi_res(self, on):
        if on == self._hi_res:
            return
        self._hi_res = on
        try:
            winmm = ctypes.windll.winmm
            (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
        except Exception:
            pass

    def _ensure_timer(self):
        if self._timer is None:
            app = QApplication.instance()
            self._timer = QTimer(app)
            self._timer.setTimerType(Qt.PreciseTimer)
            self._timer.timeout.connect(self._tick)

    def register(self, owner, callback):
        self._ensure_timer()
        oid = id(owner)
        for existing_id, _ in self._tasks:
            if existing_id == oid:
                break
        else:
            self._tasks.append((oid, callback))
        if not self._timer.isActive():
            self._set_hi_res(True)
            self._timer.start(native_interval_ms(owner))

    def unregister(self, owner):
        oid = id(owner)
        self._tasks = [(i, cb) for i, cb in self._tasks if i != oid]
        if not self._tasks and self._timer is not None and self._timer.isActive():
            self._timer.stop()
            self._set_hi_res(False)

    def _tick(self):
        now_ms = time.monotonic() * 1000.0
        alive = []
        for oid, cb in list(self._tasks):
            try:
                if cb(now_ms):
                    alive.append((oid, cb))
            except RuntimeError:
                # Underlying C++ Qt widget was deleted
                pass
        self._tasks = alive
        if not self._tasks and self._timer is not None:
            self._timer.stop()
            self._set_hi_res(False)


DRIVER = SpringDriver()
