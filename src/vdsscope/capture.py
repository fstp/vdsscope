"""Capture data model and HDF5 persistence.

A capture is one oscilloscope acquisition: a shared time axis (seconds, 0 at the
trigger point) plus one or more channels of calibrated samples in volts (and the
raw 8-bit ADC codes when they came from the scope). Everything needed to
interpret the samples — sampling rate, per-channel V/div, probe, coupling,
offset, trigger settings, device identity — travels with the file as HDF5
attributes.

Layout of a ``.h5`` file (format version 1)::

    /time                         float64 (N)   seconds, 0 at trigger
    /channels/CH1/volts           float32 (N)   calibrated volts
    /channels/CH1/adc             int8    (N)   raw ADC codes (optional)
    /channels/CH2/...
    attrs: format, format_version, created_at, label, sampling_rate_hz,
           meta_json  (the full metadata as JSON: device, trigger, channel
                       settings, notes, acquisition mode)
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

__all__ = [
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "ChannelData",
    "Capture",
    "save_capture",
    "load_capture",
]

FORMAT_NAME = "owon-vds1022-capture"
FORMAT_VERSION = 1


def _now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"not JSON serialisable: {type(obj).__name__}")


@dataclass
class ChannelData:
    """Samples of one scope channel plus the settings they were taken with."""

    name: str
    volts: np.ndarray
    adc: np.ndarray | None = None
    config: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.volts = np.asarray(self.volts, dtype=np.float32)
        if self.adc is not None:
            self.adc = np.asarray(self.adc, dtype=np.int8)
            if len(self.adc) != len(self.volts):
                raise ValueError(f"{self.name}: adc and volts lengths differ")

    def __len__(self) -> int:
        return len(self.volts)


@dataclass
class Capture:
    """One oscilloscope acquisition: shared time axis + calibrated channels."""

    time: np.ndarray
    channels: dict[str, ChannelData]
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.time = np.asarray(self.time, dtype=np.float64)
        if self.time.ndim != 1 or len(self.time) == 0:
            raise ValueError("time must be a non-empty 1D array")
        if not self.channels:
            raise ValueError("capture has no channels")
        for name, ch in self.channels.items():
            if len(ch) != len(self.time):
                raise ValueError(f"{name}: {len(ch)} samples for {len(self.time)} time points")
        if "sampling_rate_hz" not in self.meta and len(self.time) > 1:
            self.meta["sampling_rate_hz"] = float(1.0 / np.median(np.diff(self.time)))
        self.meta.setdefault("created_at", _now_iso())
        self.meta["channels"] = {name: dict(ch.config) for name, ch in self.channels.items()}

    # --- basic properties ------------------------------------------------
    @property
    def n_samples(self) -> int:
        return len(self.time)

    @property
    def sampling_rate(self) -> float:
        """Samples per second (Hz)."""
        fs = self.meta.get("sampling_rate_hz")
        if fs:
            return float(fs)
        if len(self.time) > 1:
            return float(1.0 / np.median(np.diff(self.time)))
        return float("nan")

    @property
    def dt(self) -> float:
        return 1.0 / self.sampling_rate

    @property
    def duration_s(self) -> float:
        """Acquired window length: n_samples / sampling_rate."""
        return self.n_samples / self.sampling_rate

    @property
    def t0_s(self) -> float:
        return float(self.time[0])

    @property
    def channel_names(self) -> list[str]:
        return list(self.channels)

    @property
    def label(self) -> str:
        return str(self.meta.get("label", ""))

    @property
    def ch1(self) -> ChannelData:
        return self.channels["CH1"]

    @property
    def ch2(self) -> ChannelData:
        return self.channels["CH2"]

    def has_channel(self, name: str) -> bool:
        return name in self.channels

    # --- conversions -----------------------------------------------------
    def to_dataframe(self):
        """pandas.DataFrame indexed by time (s), one column per channel (V)."""
        import pandas as pd

        return pd.DataFrame(
            {name: ch.volts for name, ch in self.channels.items()},
            index=pd.Index(self.time, name="time_s"),
        )

    def to_numpy(self) -> np.ndarray:
        """2D array: time column followed by one column per channel."""
        return np.column_stack([self.time] + [ch.volts for ch in self.channels.values()])

    def to_csv(self, path, *, float_format: str = "%.9g") -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        df = self.to_dataframe()
        df.columns = [f"{c.lower()}_v" for c in df.columns]
        df.to_csv(path, float_format=float_format)
        return path

    def slice(self, start_s: float | None = None, stop_s: float | None = None) -> "Capture":
        """Return a sub-capture covering time[start_s, stop_s] (seconds)."""
        mask = np.ones(len(self.time), dtype=bool)
        if start_s is not None:
            mask &= self.time >= start_s
        if stop_s is not None:
            mask &= self.time <= stop_s
        if not mask.any():
            raise ValueError("slice matches no samples")
        channels = {
            name: ChannelData(
                name,
                ch.volts[mask],
                ch.adc[mask] if ch.adc is not None else None,
                dict(ch.config),
            )
            for name, ch in self.channels.items()
        }
        meta = dict(self.meta)
        meta["slice"] = {"start_s": start_s, "stop_s": stop_s}
        return Capture(self.time[mask].copy(), channels, meta)

    # --- measurements / plotting ----------------------------------------
    def measurements(self, **kwargs):
        from .measure import measure_capture

        return measure_capture(self, **kwargs)

    def summary(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "created_at": self.meta.get("created_at"),
            "n_samples": self.n_samples,
            "sampling_rate_hz": self.sampling_rate,
            "duration_s": self.duration_s,
            "channels": self.channel_names,
            "acquisition": self.meta.get("acquisition"),
        }

    def plot(self, **kwargs):
        from .plotting import plot_capture

        return plot_capture(self, **kwargs)

    def plot_mpl(self, **kwargs):
        from .plotting import plot_capture_mpl

        return plot_capture_mpl(self, **kwargs)

    def spectrum(self, channel: str = "CH1", **kwargs):
        from .measure import spectrum

        return spectrum(self.time, self.channels[channel].volts, **kwargs)

    def plot_spectrum(self, channel: str = "CH1", **kwargs):
        from .plotting import plot_spectrum

        return plot_spectrum(self, channel=channel, **kwargs)

    # --- persistence -----------------------------------------------------
    def save(self, path) -> Path:
        return save_capture(self, path)


def save_capture(cap: Capture, path) -> Path:
    """Write a capture to a self-describing HDF5 file."""
    import h5py

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    meta = dict(cap.meta)
    meta["sampling_rate_hz"] = cap.sampling_rate
    meta["channels"] = {name: dict(ch.config) for name, ch in cap.channels.items()}
    meta.setdefault("created_at", _now_iso())
    meta["format"] = FORMAT_NAME
    meta["format_version"] = FORMAT_VERSION

    with h5py.File(path, "w") as f:
        f.attrs["format"] = FORMAT_NAME
        f.attrs["format_version"] = FORMAT_VERSION
        f.attrs["created_at"] = str(meta.get("created_at", ""))
        f.attrs["label"] = str(meta.get("label", ""))
        f.attrs["sampling_rate_hz"] = float(cap.sampling_rate)
        f.attrs["meta_json"] = json.dumps(meta, default=_json_default)

        f.create_dataset("time", data=cap.time.astype(np.float64))
        grp = f.create_group("channels")
        for name, ch in cap.channels.items():
            g = grp.create_group(name)
            g.create_dataset(
                "volts", data=ch.volts.astype(np.float32), compression="gzip", compression_opts=4
            )
            if ch.adc is not None:
                g.create_dataset(
                    "adc", data=ch.adc.astype(np.int8), compression="gzip", compression_opts=4
                )
            g.attrs["config_json"] = json.dumps(ch.config, default=_json_default)
    return path


def load_capture(path) -> Capture:
    """Read a capture written by :func:`save_capture`."""
    import h5py

    path = Path(path)
    with h5py.File(path, "r") as f:
        fmt = str(f.attrs.get("format", ""))
        if fmt != FORMAT_NAME:
            raise ValueError(f"{path}: not a {FORMAT_NAME} file (format={fmt!r})")
        version = int(f.attrs.get("format_version", 0))
        if version > FORMAT_VERSION:
            raise ValueError(
                f"{path}: format version {version} is newer than supported {FORMAT_VERSION}"
            )

        raw = f.attrs.get("meta_json")
        meta: dict[str, Any] = json.loads(raw) if raw is not None else {}
        meta["created_at"] = str(f.attrs.get("created_at", meta.get("created_at", "")))
        meta["label"] = str(f.attrs.get("label", meta.get("label", "")))
        meta["format"] = fmt
        meta["format_version"] = version
        meta["sampling_rate_hz"] = float(f.attrs.get("sampling_rate_hz", meta.get("sampling_rate_hz", 0)) or 0)

        time = np.asarray(f["time"][...], dtype=np.float64)
        channels: dict[str, ChannelData] = {}
        for name in f["channels"]:
            g = f["channels"][name]
            volts = np.asarray(g["volts"][...], dtype=np.float32)
            adc = np.asarray(g["adc"][...], dtype=np.int8) if "adc" in g else None
            cjson = g.attrs.get("config_json")
            config = json.loads(cjson) if cjson else dict(meta.get("channels", {}).get(name, {}))
            channels[name] = ChannelData(name, volts, adc, config)

    if not meta.get("sampling_rate_hz"):
        meta.pop("sampling_rate_hz", None)
    return Capture(time, channels, meta)
