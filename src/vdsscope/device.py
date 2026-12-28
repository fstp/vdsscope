"""Hardware capture through the ``vds1022`` Python API.

``Scope`` wraps :class:`vds1022.VDS1022`, remembers the settings that were
applied (the API does not keep the trigger settings on the device object) and
turns every acquisition into a :class:`~vdsscope.capture.Capture`.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import signal
import threading
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from .capture import Capture, ChannelData

__all__ = [
    "ChannelSpec",
    "TriggerSpec",
    "Scope",
    "parse_channel_spec",
    "parse_trigger_spec",
    "parse_quantity",
    "capture_from_frames",
]

COUPLINGS = ("DC", "AC", "GND")
# vds1022 coupling constants: AC = 0, DC = 1, GND = 2
_COUPLING_NAMES = ("AC", "DC", "GND")
SOURCES = ("CH1", "CH2", "EXT")
MODES = ("EDGE", "SLOPE", "PULSE")
EDGE_CONDITIONS = ("RISE", "FALL")
PULSE_CONDITIONS = ("RISE_SUP", "RISE_EQU", "RISE_INF", "FALL_SUP", "FALL_EQU", "FALL_INF")
SWEEPS = ("AUTO", "NORMAL", "ONCE")

_SCALE = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
    "G": 1e9,
}


def parse_quantity(value: Any, unit: str = "") -> float:
    """Parse ``'2.5v'``, ``'20ms'``, ``'250k'`` or a number into a float."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        raise ValueError("empty value")
    if unit:
        lowered = text.lower()
        for u in (unit, unit.upper(), unit.lower()):
            if len(text) > len(u) and lowered.endswith(u.lower()):
                text = text[: -len(u)]
                break
    suffix = text[-1] if text[-1] in _SCALE else ""
    number = text[:-1] if suffix else text
    try:
        return float(number) * _SCALE.get(suffix, 1.0)
    except ValueError:
        raise ValueError(f"cannot parse quantity: {value!r}") from None


def _parse_ratio(value: Any) -> float:
    if isinstance(value, str):
        v = value.strip()
        if v.endswith("%"):
            return float(v[:-1]) / 100.0
        if "/" in v:
            a, b = v.split("/", 1)
            return float(a) / float(b)
        return float(v)
    return float(value)


def _split_spec(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"expected key=value, got {part!r} in {text!r}")
        key, val = part.split("=", 1)
        out[key.strip().lower()] = val.strip()
    return out


@dataclass
class ChannelSpec:
    """One channel's front-end settings (same conventions as vds1022)."""

    range: str | float = "10v"  # full 10-division range at the probe
    probe: float = 10.0
    coupling: str = "DC"
    offset: float = 0.5  # 0..1, zero-volt line position (0.5 = centre)

    def __post_init__(self) -> None:
        if isinstance(self.probe, str):
            self.probe = float(self.probe.strip().strip("xX"))
        else:
            self.probe = float(self.probe)
        if self.probe < 1:
            raise ValueError(f"probe ratio must be >= 1, got {self.probe}")
        self.coupling = str(self.coupling).upper()
        if self.coupling not in COUPLINGS:
            raise ValueError(f"coupling must be one of {COUPLINGS}, got {self.coupling!r}")
        self.offset = _parse_ratio(self.offset)
        if not 0.0 <= self.offset <= 1.0:
            raise ValueError(f"offset must be between 0 and 1, got {self.offset}")

    def meta(self) -> dict:
        return {
            "range": str(self.range),
            "probe": self.probe,
            "coupling": self.coupling,
            "offset": self.offset,
        }


def parse_channel_spec(spec) -> ChannelSpec:
    """Build a ChannelSpec from ``ChannelSpec``, mapping, or ``'range=10v,...'``."""
    if isinstance(spec, ChannelSpec):
        return spec
    if isinstance(spec, str):
        spec = _split_spec(spec)
    if isinstance(spec, Mapping):
        spec = {
            str(k).strip().lower(): v.strip() if isinstance(v, str) else v
            for k, v in spec.items()
        }
        allowed = {"range", "probe", "coupling", "offset"}
        unknown = set(spec) - allowed
        if unknown:
            raise ValueError(f"unknown channel setting(s): {', '.join(sorted(unknown))}")
        return ChannelSpec(**spec)
    raise TypeError(f"cannot make a ChannelSpec from {type(spec).__name__}")


@dataclass
class TriggerSpec:
    """Trigger settings as written in the capture metadata."""

    source: str = "CH1"
    mode: str = "EDGE"
    condition: str = "RISE"
    level: str | float | tuple = "2v"
    position: float = 0.5
    sweep: str = "ONCE"
    width: str | float = "30ns"
    holdoff: str | float = "100ns"

    def __post_init__(self) -> None:
        self.source = str(self.source).upper()
        self.mode = str(self.mode).upper()
        self.condition = str(self.condition).upper()
        self.sweep = str(self.sweep).upper()
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, got {self.source!r}")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")
        if self.sweep not in SWEEPS:
            raise ValueError(f"sweep must be one of {SWEEPS}, got {self.sweep!r}")
        if self.mode == "EDGE" and self.condition not in EDGE_CONDITIONS:
            raise ValueError(f"condition must be one of {EDGE_CONDITIONS}, got {self.condition!r}")
        if self.mode in ("PULSE", "SLOPE") and self.condition not in PULSE_CONDITIONS:
            raise ValueError(f"condition must be one of {PULSE_CONDITIONS}, got {self.condition!r}")
        self.position = _parse_ratio(self.position)
        if isinstance(self.level, str) and "/" in self.level and self.mode == "SLOPE":
            a, b = self.level.split("/", 1)
            self.level = (a.strip(), b.strip())

    def meta(self) -> dict:
        lv = self.level
        if isinstance(lv, tuple):
            level_v: float | list[float] = [parse_quantity(x, "v") for x in lv]
        else:
            level_v = parse_quantity(lv, "v")
        return {
            "source": self.source,
            "mode": self.mode,
            "condition": self.condition,
            "level_v": level_v,
            "position": self.position,
            "sweep": self.sweep,
            "width_s": parse_quantity(self.width, "s"),
            "holdoff_s": parse_quantity(self.holdoff, "s"),
        }


def parse_trigger_spec(spec) -> TriggerSpec:
    """Build a TriggerSpec from ``TriggerSpec``, mapping, or ``'source=CH1,...'``."""
    if isinstance(spec, TriggerSpec):
        return spec
    if isinstance(spec, str):
        spec = _split_spec(spec)
    if isinstance(spec, Mapping):
        spec = {
            str(k).strip().lower(): v.strip() if isinstance(v, str) else v
            for k, v in spec.items()
        }
        allowed = {"source", "mode", "condition", "level", "position", "sweep", "width", "holdoff"}
        unknown = set(spec) - allowed
        if unknown:
            raise ValueError(f"unknown trigger setting(s): {', '.join(sorted(unknown))}")
        return TriggerSpec(**spec)
    raise TypeError(f"cannot make a TriggerSpec from {type(spec).__name__}")


# ---------------------------------------------------------------- acquisition


def _now_iso_from_epoch(epoch: float) -> str:
    return _dt.datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="milliseconds")


def capture_from_frames(
    frames,
    *,
    acquisition: str = "fetch",
    label: str = "",
    notes: str = "",
    trigger: dict | None = None,
    device: dict | None = None,
    channel_configs: dict[str, dict] | None = None,
) -> Capture:
    """Turn a ``vds1022.Frames`` object into a :class:`Capture`."""
    items = list(frames)  # Frames.__iter__ skips disabled channels
    if not items:
        raise ValueError("frames contain no enabled channels")

    first = items[0]
    dt = float(first.sx)
    t0 = float(first.tx)
    n = int(first.size)
    if n <= 0:
        raise ValueError("empty frame")
    time = t0 + np.arange(n, dtype=np.float64) * dt

    channels: dict[str, ChannelData] = {}
    for f in items:
        if int(f.size) != n:
            raise ValueError(f"{f.name}: {f.size} samples, expected {n}")
        if abs(float(f.sx) - dt) > 1e-12 * max(1.0, abs(dt)):
            raise ValueError(f"{f.name}: sample interval differs between channels")
        name = str(f.name)
        volts = np.asarray(f.y(), dtype=np.float32)
        adc = None
        try:
            adc = np.asarray(f._points, dtype=np.int8).copy()
        except Exception:
            pass
        cfg = dict((channel_configs or {}).get(name, {}))
        channels[name] = ChannelData(name, volts, adc, cfg)

    meta: dict[str, Any] = {
        "created_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "label": label,
        "notes": notes,
        "acquisition": acquisition,
        "sampling_rate_hz": 1.0 / dt,
        "trigger": trigger,
        "device": device or {},
    }
    try:
        meta["acquired_at"] = _now_iso_from_epoch(float(frames.time()))
    except Exception:
        pass
    return Capture(time, channels, meta)


def _device_meta(dev) -> dict:
    return {
        "model": "Owon VDS1022(I)",
        "api": "vds1022",
        "hardware_version": getattr(dev, "version", None),
        "serial": getattr(dev, "serial", None),
        "fpga_version": getattr(dev, "vfpga", None),
        "oem": getattr(dev, "oem", None),
    }


def _channel_configs(dev) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for chl, name in enumerate(("CH1", "CH2")):
        if not dev.on[chl]:
            continue
        full_range = float(dev.voltrange[chl] * dev.probe[chl])
        lo, hi = dev.ylim(chl)
        out[name] = {
            "range_v": full_range,
            "v_per_div": full_range / 10.0,
            "probe": float(dev.probe[chl]),
            "coupling": _COUPLING_NAMES[int(dev.coupling[chl])],
            "offset": float(dev.voltoffset[chl]) + 0.5,
            "v_lim": [float(lo), float(hi)],
        }
    return out


@contextlib.contextmanager
def _time_limit(seconds: float | None):
    """Raise TimeoutError if the block runs longer than ``seconds``."""
    if not seconds or seconds <= 0 or threading.current_thread() is not threading.main_thread():
        yield
        return

    def _raise(signum, frame):
        raise TimeoutError(f"acquisition timed out after {seconds:g} s (no trigger?)")

    old = signal.signal(signal.SIGALRM, _raise)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


class Scope:
    """A connected Owon VDS1022(I).

    Example::

        with Scope() as scope:
            scope.configure(
                timebase="20ms",
                ch1="range=10v,probe=10,coupling=DC,offset=0.5",
                trigger="source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE",
            )
            cap = scope.capture(label="1 kHz PWM 30 %")
            cap.save("captures/pwm30.h5")
    """

    def __init__(self, debug: bool = False, dev=None) -> None:
        import vds1022

        self._vds = vds1022
        self.dev = dev if dev is not None else vds1022.VDS1022(debug=debug)
        self._trigger: TriggerSpec | None = None
        self._channel_specs: dict[int, ChannelSpec] = {}

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        try:
            self.dev.dispose()
        except Exception:
            pass

    def __enter__(self) -> "Scope":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- configuration -----------------------------------------------------
    def configure(
        self,
        *,
        ch1=None,
        ch2=None,
        timebase=None,
        sampling=None,
        trigger=None,
        roll: bool | None = None,
        peak: bool = False,
    ) -> "Scope":
        """Apply timebase/sampling, channel and trigger settings.

        ``ch1``/``ch2`` accept a ChannelSpec, a mapping or a ``'range=10v,...'``
        string; ``trigger`` accepts a TriggerSpec, a mapping or a
        ``'source=CH1,...'`` string.  Channels are applied before the trigger
        because the trigger level is relative to the channel's range.
        """
        v = self._vds
        if timebase is not None:
            self.dev.set_timerange(timebase, roll=roll, peak=peak)
        elif sampling is not None:
            self.dev.set_sampling(sampling, roll=roll, peak=peak)

        for chl, raw in ((v.CH1, ch1), (v.CH2, ch2)):
            if raw is None:
                continue
            spec = parse_channel_spec(raw)
            self.dev.set_channel(
                chl,
                range=spec.range,
                offset=spec.offset,
                probe=spec.probe,
                coupling=getattr(v, spec.coupling),
            )
            self._channel_specs[int(chl)] = spec

        if trigger is not None:
            spec = parse_trigger_spec(trigger)
            self.dev.set_trigger(
                getattr(v, spec.source),
                getattr(v, spec.mode),
                getattr(v, spec.condition),
                position=spec.position,
                level=spec.level,
                width=spec.width,
                holdoff=spec.holdoff,
                sweep=getattr(v, spec.sweep),
            )
            self._trigger = spec
        return self

    # -- acquisition -------------------------------------------------------
    def capture(
        self,
        *,
        label: str = "",
        notes: str = "",
        duration=None,
        timeout: float | None = 30.0,
    ) -> Capture:
        """Acquire one frame (``fetch``) or a continuous block (``duration``)."""
        if duration is not None:
            with _time_limit(timeout):
                frames = self.dev.read(duration)
            acquisition = "read"
        else:
            with _time_limit(timeout):
                frames = self.dev.fetch()
            acquisition = "fetch"
        return capture_from_frames(
            frames,
            acquisition=acquisition,
            label=label,
            notes=notes,
            trigger=self._trigger.meta() if self._trigger else None,
            device=_device_meta(self.dev),
            channel_configs=_channel_configs(self.dev),
        )

    def info(self) -> dict:
        """Device identity plus its current settings."""
        return {
            "device": _device_meta(self.dev),
            "sampling_rate_hz": float(self.dev.sampling_rate) if self.dev.sampling_rate else None,
            "trigger": self._trigger.meta() if self._trigger else None,
            "channels": _channel_configs(self.dev),
        }
