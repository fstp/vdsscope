"""A simulated VDS1022 device (no USB) for tests and offline demos.

It mimics the attributes and methods :class:`vdsscope.device.Scope` uses and
returns real ``vds1022`` Frame/Frames objects built from a synthetic waveform,
so the whole capture path (configuration -> device state -> Capture -> HDF5)
can be tested without a scope on the desk.
"""

from __future__ import annotations

import bisect
import time as _time

import numpy as np

from .device import parse_quantity

__all__ = ["FakeDevice", "VOLT_RANGES", "SAMPLING_RATES", "SAMPLES", "ADC_MAX", "ADC_MIN"]

VOLT_RANGES = (50e-3, 100e-3, 200e-3, 500e-3, 1, 2, 5, 10, 20, 50)
SAMPLING_RATES = (
    2.5, 5, 12.5, 25, 50, 125, 250, 500,
    1.25e3, 2.5e3, 5e3, 12.5e3, 25e3, 50e3, 125e3, 250e3, 500e3,
    1.25e6, 2.5e6, 5e6, 12.5e6, 25e6, 50e6, 100e6,
)
SAMPLES = 5000
ADC_MAX = 125
ADC_MIN = -125
_ROLL_THRESHOLD = 2500


def _find_ge(values, x):
    i = bisect.bisect_left(values, x)
    return min(i, len(values) - 1)


class FakeDevice:
    """Duck-typed stand-in for ``vds1022.VDS1022``."""

    def __init__(
        self,
        waveform: str = "square",
        *,
        freq: float = 1000.0,
        duty: float = 0.3,
        v_low: float = 0.0,
        v_high: float = 3.3,
        amplitude: float = 1.0,
        offset: float = 0.0,
        noise: float = 0.0,
        seed: int = 0,
    ) -> None:
        self.waveform = waveform
        self.freq = float(freq)
        self.duty = float(duty)
        self.v_low = float(v_low)
        self.v_high = float(v_high)
        self.amplitude = float(amplitude)
        self.offset = float(offset)
        self.noise = float(noise)
        self.rng = np.random.default_rng(seed)

        # device state, same attribute names and shapes as vds1022.VDS1022
        self.on = [False, False]
        self.probe = [10, 10]
        self.coupling = [1, 1]  # DC
        self.voltrange = [2, 2]
        self.voltoffset = [0.0, 0.0]
        self.sampling_rate = 250e3
        self.rollmode = False
        self.peakmode = False
        self.sweepmode = None
        self.trigger_position = 0.0

        self.version = "V2.5"
        self.serial = "FAKE0000001"
        self.oem = 0
        self.vfpga = 3

        self.trigger_log: list[dict] = []
        self.channel_log: list[dict] = []

    # -- helpers -----------------------------------------------------------
    def _signal(self, t: np.ndarray) -> np.ndarray:
        w = self.waveform
        if w in ("square", "pwm"):
            ph = (t * self.freq) % 1.0
            y = np.where(ph < self.duty, self.v_high, self.v_low)
            pp = self.v_high - self.v_low
        elif w == "sine":
            y = self.offset + self.amplitude * np.sin(2.0 * np.pi * self.freq * t)
            pp = 2.0 * self.amplitude
        elif w == "dc":
            y = np.full_like(t, self.offset)
            pp = 0.0
        else:
            raise ValueError(f"unknown waveform: {w!r}")
        if self.noise and pp:
            y = y + self.rng.uniform(-1.0, 1.0, size=t.shape) * self.noise * pp
        return np.asarray(y, dtype=np.float64)

    def _frame(self, chl: int, t: np.ndarray, offset_samples: int):
        from vds1022.vds1022 import Frame

        y = self._signal(t)
        vr = float(self.voltrange[chl] * self.probe[chl])
        sy = vr / 250.0
        ty = -vr * float(self.voltoffset[chl])
        adc = np.clip(np.round((y - ty) / sy), ADC_MIN, ADC_MAX).astype(np.int8)
        freq = self.freq if self.waveform in ("square", "pwm", "sine") else None
        return Frame(self, chl, adc, int(offset_samples), freq)

    # -- vds1022 device API ------------------------------------------------
    def set_channel(self, channel, range=20, offset=0.5, probe=10, coupling=1):
        chl = int(channel)
        if isinstance(range, str):
            range = parse_quantity(range, "v")
        if isinstance(probe, str):
            probe = float(probe.strip().strip("xX"))
        if isinstance(offset, str):
            offset = float(offset)
        if isinstance(coupling, str):
            coupling = {"AC": 0, "DC": 1, "GND": 2}[coupling.upper()]
        vr_ask = round(float(range) / float(probe), 3)
        vr_new = VOLT_RANGES[_find_ge(VOLT_RANGES, vr_ask)]
        self.on[chl] = True
        self.coupling[chl] = int(coupling)
        self.voltrange[chl] = vr_new
        self.voltoffset[chl] = float(offset) - 0.5
        self.probe[chl] = float(probe)
        self.channel_log.append({"channel": chl, "range": range, "offset": offset,
                                 "probe": probe, "coupling": coupling})

    def set_sampling(self, rate, roll=None, peak=False):
        r = parse_quantity(rate, "hz")
        prescaler = max(1, round(SAMPLING_RATES[-1] / max(3.0, r)))
        sr = SAMPLING_RATES[-1] / prescaler
        self.sampling_rate = float(sr)
        self.rollmode = bool(sr < _ROLL_THRESHOLD) if roll is None else bool(roll)
        if peak is not None:
            self.peakmode = bool(peak)
        if self.rollmode:
            self.trigger_position = 1.0

    def set_timerange(self, range, roll=None, peak=False):
        duration = parse_quantity(range, "s")
        self.set_sampling(SAMPLES / duration, roll=roll, peak=peak)

    def set_trigger(self, source, mode=0, condition=0, position=0.5, level=0,
                    width=30e-9, holdoff=100e-9, sweep=2):
        self.sweepmode = int(sweep)
        self.trigger_position = float(position)
        self.trigger_log.append({
            "source": source, "mode": mode, "condition": condition,
            "position": position, "level": level, "width": width,
            "holdoff": holdoff, "sweep": sweep,
        })

    def fetch(self, autorange=False):
        from vds1022.vds1022 import Frames

        n = SAMPLES
        dt = 1.0 / self.sampling_rate
        offset_samples = int(round(-n * self.trigger_position))
        t = (offset_samples + np.arange(n)) * dt
        frames = [None, None]
        for chl in range(2):
            if self.on[chl]:
                frames[chl] = self._frame(chl, t, offset_samples)
        return Frames(frames, _time.perf_counter())

    def read(self, duration, pre=None):
        from vds1022.vds1022 import Frames

        dur = parse_quantity(duration, "s")
        n = max(2, int(round(dur * self.sampling_rate)))
        dt = 1.0 / self.sampling_rate
        t = np.arange(n) * dt
        frames = [None, None]
        for chl in range(2):
            if self.on[chl]:
                frames[chl] = self._frame(chl, t, 0)
        return Frames(frames, _time.perf_counter())

    def ylim(self, channel=None):
        if channel is None:
            yy = [self.voltrange[chl] * self.probe[chl] * (r - self.voltoffset[chl])
                  for r in (-0.5, 0.5) for chl, on in enumerate(self.on) if on]
            return (min(yy), max(yy)) if yy else (0.0, 0.0)
        chl = int(channel)
        vr = self.voltrange[chl] * self.probe[chl]
        ty = vr * -self.voltoffset[chl]
        return ty - vr / 2.0, ty + vr / 2.0

    def stop(self):
        return True

    def force_trigger(self):
        return None

    def dispose(self):
        self.on = [False, False]
