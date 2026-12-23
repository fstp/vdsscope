"""Signal measurements on captured traces (stdlib + numpy only)."""

from __future__ import annotations

import math

import numpy as np

__all__ = ["measure_channel", "measure_capture", "spectrum", "top_peaks"]


# --------------------------------------------------------------------- helpers


def _crossings(t: np.ndarray, y: np.ndarray, level: float, direction: str) -> np.ndarray:
    """Linearly interpolated times where y crosses ``level`` in ``direction``."""
    if direction == "rising":
        idx = np.nonzero((y[:-1] < level) & (y[1:] >= level))[0]
    else:
        idx = np.nonzero((y[:-1] > level) & (y[1:] <= level))[0]
    if idx.size == 0:
        return np.empty(0, dtype=np.float64)
    y0 = y[idx].astype(np.float64)
    y1 = y[idx + 1].astype(np.float64)
    dy = y1 - y0
    with np.errstate(divide="ignore", invalid="ignore"):
        frac = np.where(dy != 0, (level - y0) / dy, 0.0)
    return t[idx] + frac * (t[idx + 1] - t[idx])


def _mid_crossings(t: np.ndarray, y: np.ndarray, mid: float):
    up = np.nonzero((y[:-1] < mid) & (y[1:] >= mid))[0]
    dn = np.nonzero((y[:-1] > mid) & (y[1:] <= mid))[0]
    idx = np.concatenate([up, dn])
    dirs = np.concatenate([np.ones(up.size, dtype=int), -np.ones(dn.size, dtype=int)])
    order = np.argsort(idx, kind="stable")
    idx, dirs = idx[order], dirs[order]
    y0 = y[idx].astype(np.float64)
    y1 = y[idx + 1].astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        frac = np.where(y1 != y0, (mid - y0) / (y1 - y0), 0.0)
    times = t[idx] + frac * (t[idx + 1] - t[idx])
    return times, idx, dirs


def _schmitt_crossings(t: np.ndarray, y: np.ndarray, low_frac: float = 0.2, high_frac: float = 0.8):
    """Mid-level crossings that survive a Schmitt-trigger hysteresis test.

    A rising mid-level crossing only counts if the signal has been below
    ``low`` since the previous accepted edge, and symmetrically for falling.
    Returns ``(times, directions)`` sorted in time; directions are +1 / -1.
    """
    if len(y) < 2:
        return np.empty(0), np.empty(0, dtype=int)
    vmin, vmax = float(y.min()), float(y.max())
    amp = vmax - vmin
    if amp <= 0:
        return np.empty(0), np.empty(0, dtype=int)
    mid = vmin + 0.5 * amp
    low = vmin + low_frac * amp
    high = vmin + high_frac * amp

    times, idx, dirs = _mid_crossings(t, y, mid)
    keep_t: list[float] = []
    keep_d: list[int] = []
    state = 0
    last_i = 0
    for tm, i, d in zip(times, idx, dirs):
        if state == 0:
            state = int(d)
            keep_t.append(float(tm))
            keep_d.append(int(d))
            last_i = int(i)
            continue
        if d == state:
            continue
        segment = y[last_i : i + 1]
        if d > 0 and float(segment.min()) > low:
            continue  # never went low enough — noise, not a real edge
        if d < 0 and float(segment.max()) < high:
            continue
        state = int(d)
        keep_t.append(float(tm))
        keep_d.append(int(d))
        last_i = int(i)
    return np.asarray(keep_t, dtype=np.float64), np.asarray(keep_d, dtype=int)


def _timing(t: np.ndarray, y: np.ndarray, vmin: float, vmax: float) -> dict:
    """Frequency, duty and edge times from the Schmitt-filtered edges."""
    out = {
        "freq_hz": None,
        "period_s": None,
        "duty_pct": None,
        "rise_time_s": None,
        "fall_time_s": None,
    }
    amp = vmax - vmin
    if amp <= 0:
        return out
    times, dirs = _schmitt_crossings(t, y)
    rising = times[dirs > 0]
    falling = times[dirs < 0]

    period = None
    if len(rising) >= 2:
        period = float((rising[-1] - rising[0]) / (len(rising) - 1))
        if period > 0:
            out["period_s"] = period
            out["freq_hz"] = 1.0 / period

    if len(rising) >= 2 and len(falling) >= 1:
        t_start, t_end = float(rising[0]), float(rising[-1])
        high_time = 0.0
        for r in rising[:-1]:
            nxt = falling[falling > r]
            if nxt.size == 0:
                break
            high_time += min(float(nxt[0]), t_end) - float(r)
        if t_end > t_start:
            out["duty_pct"] = 100.0 * high_time / (t_end - t_start)

    # 10–90 % edge times, averaged over every edge that fits in one period
    v10 = vmin + 0.1 * amp
    v90 = vmin + 0.9 * amp
    rise_t = _crossings(t, y, v10, "rising")
    rise_t90 = _crossings(t, y, v90, "rising")
    fall_t90 = _crossings(t, y, v90, "falling")
    fall_t10 = _crossings(t, y, v10, "falling")
    limit = period if period else (t[-1] - t[0]) / 2.0

    def _avg_edge(starts: np.ndarray, ends: np.ndarray, mids: np.ndarray) -> float | None:
        vals: list[float] = []
        for m in mids:
            a = starts[starts <= m]
            b = ends[ends >= m]
            if a.size and b.size:
                dt_edge = float(b[0] - a[-1])
                if 0.0 <= dt_edge <= limit:
                    vals.append(dt_edge)
        return float(np.mean(vals)) if vals else None

    out["rise_time_s"] = _avg_edge(rise_t, rise_t90, rising)
    out["fall_time_s"] = _avg_edge(fall_t90, fall_t10, falling)
    return out


# ---------------------------------------------------------------- measurements


def measure_channel(time: np.ndarray, volts: np.ndarray, adc: np.ndarray | None = None) -> dict:
    """Scalar measurements for one channel.

    All times in seconds, voltages in volts, frequency in Hz. Metrics that do
    not apply (e.g. frequency of a DC level) are ``None``.
    """
    t = np.asarray(time, dtype=np.float64)
    y = np.asarray(volts, dtype=np.float64)
    n = len(y)
    if n == 0 or len(t) != n:
        raise ValueError("time and volts must be non-empty and the same length")

    vmin = float(y.min())
    vmax = float(y.max())
    vpp = vmax - vmin
    mean = float(y.mean())
    rms = float(np.sqrt(np.mean(y * y)))
    std = float(y.std())
    median = float(np.median(y))

    out: dict = {
        "n_samples": int(n),
        "duration_s": float(n / (1.0 / np.median(np.diff(t)))) if n > 1 else 0.0,
        "vmin_v": vmin,
        "vmax_v": vmax,
        "vpp_v": vpp,
        "vmean_v": mean,
        "vrms_v": rms,
        "vac_rms_v": std,
        "vmedian_v": median,
        "v_low_v": float(np.percentile(y, 5)),
        "v_high_v": float(np.percentile(y, 95)),
        "clipped": None,
        "clipped_pct": None,
    }
    if adc is not None:
        a = np.asarray(adc)
        clipped = np.abs(a.astype(np.int16)) >= 125
        out["clipped"] = bool(clipped.any())
        out["clipped_pct"] = float(100.0 * clipped.mean())
    out.update(_timing(t, y, vmin, vmax))
    return out


def measure_capture(cap, channels: list[str] | None = None):
    """pandas.DataFrame: one column per channel, one row per metric."""
    import pandas as pd

    names = list(channels) if channels else list(cap.channels)
    table = {}
    for name in names:
        ch = cap.channels[name]
        table[name] = measure_channel(cap.time, ch.volts, ch.adc)
    return pd.DataFrame(table)


# ------------------------------------------------------------------- spectrum


def spectrum(time: np.ndarray, volts: np.ndarray, *, window: str = "hann"):
    """One-sided amplitude spectrum of the AC component.

    Returns ``(freqs_hz, mag_vrms)`` where ``mag`` is the equivalent RMS
    amplitude of each bin (a pure sine of peak amplitude A gives A/sqrt(2) at
    its frequency). The DC bin is set to zero; DC is reported by
    :func:`measure_channel` as ``vmean_v``.
    """
    t = np.asarray(time, dtype=np.float64)
    y = np.asarray(volts, dtype=np.float64)
    n = len(y)
    if n < 2:
        raise ValueError("need at least two samples")
    dt = float(np.median(np.diff(t)))
    y = y - y.mean()

    w: np.ndarray
    if window in (None, "none", "rect", "rectangular"):
        w = np.ones(n)
    elif window in ("hann", "hanning"):
        w = np.hanning(n)
    elif window == "hamming":
        w = np.hamming(n)
    elif window == "blackman":
        w = np.blackman(n)
    else:
        raise ValueError(f"unknown window: {window!r}")

    spec = np.fft.rfft(y * w)
    scale = 2.0 / (n * float(w.mean()))
    mag = np.abs(spec) * scale / math.sqrt(2.0)
    mag[0] = 0.0
    freqs = np.fft.rfftfreq(n, dt)
    return freqs, mag


def top_peaks(freqs: np.ndarray, mags: np.ndarray, n: int = 5, min_sep_hz: float = 0.0):
    """Largest local maxima of a spectrum as ``[(freq_hz, mag), ...]``."""
    f = np.asarray(freqs, dtype=np.float64)
    m = np.asarray(mags, dtype=np.float64)
    if len(m) < 3:
        return []
    interior = (m[1:-1] > m[:-2]) & (m[1:-1] >= m[2:]) & (m[1:-1] > 0)
    cand = np.nonzero(interior)[0] + 1
    order = cand[np.argsort(m[cand])[::-1]]
    picked: list[tuple[float, float]] = []
    for i in order:
        fi = float(f[i])
        if min_sep_hz and any(abs(fi - pf) < min_sep_hz for pf, _ in picked):
            continue
        picked.append((fi, float(m[i])))
        if len(picked) >= n:
            break
    return picked
