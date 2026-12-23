"""Plot traces and spectra: Plotly (interactive, notebook) and matplotlib (static)."""

from __future__ import annotations

import numpy as np

__all__ = [
    "CHANNEL_COLORS",
    "plot_capture",
    "plot_capture_mpl",
    "plot_spectrum",
    "plot_spectrum_mpl",
    "plot_overlay",
]

CHANNEL_COLORS = {"CH1": "#2563eb", "CH2": "#ea580c"}
_EXTRA_COLORS = ("#2563eb", "#ea580c", "#059669", "#7c3aed", "#db2777")
_MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
_FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
_GRID = "rgba(148,163,184,.25)"


def _color(name: str, idx: int) -> str:
    return CHANNEL_COLORS.get(name, _EXTRA_COLORS[idx % len(_EXTRA_COLORS)])


def _time_unit(span_s: float) -> tuple[float, str]:
    if span_s >= 1.0:
        return 1.0, "s"
    if span_s >= 1e-3:
        return 1e3, "ms"
    if span_s >= 1e-6:
        return 1e6, "µs"
    return 1e9, "ns"


def _freq_unit(fmax: float) -> tuple[float, str]:
    if fmax >= 1e6:
        return 1e-6, "MHz"
    if fmax >= 1e3:
        return 1e-3, "kHz"
    return 1.0, "Hz"


def _decimate(x: np.ndarray, y: np.ndarray, max_points: int):
    """Min/max envelope decimation that keeps peaks visible."""
    n = len(y)
    if n <= max_points or max_points < 4:
        return x, y
    buckets = max(2, max_points // 2)
    edges = np.linspace(0, n, buckets + 1, dtype=int)
    xs: list[float] = []
    ys: list[float] = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        seg = y[a:b]
        for i in sorted({a + int(np.argmin(seg)), a + int(np.argmax(seg))}):
            xs.append(float(x[i]))
            ys.append(float(y[i]))
    return np.asarray(xs), np.asarray(ys)


def _stats_line(cap, name: str, ch) -> str:
    from .measure import measure_channel

    m = measure_channel(cap.time, ch.volts, ch.adc)
    parts = [f"Vpp {m['vpp_v']:.3g} V", f"Vrms {m['vrms_v']:.3g} V"]
    if m.get("freq_hz"):
        parts.append(f"f {m['freq_hz']:.4g} Hz")
    if m.get("duty_pct") is not None:
        parts.append(f"duty {m['duty_pct']:.3g} %")
    return f"{name}: " + "   ".join(parts)


def _subtitle(cap) -> str:
    stamp = str(cap.meta.get("created_at", ""))
    try:
        import datetime as _dt

        stamp = _dt.datetime.fromisoformat(stamp).strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass
    return (
        f"{cap.sampling_rate / 1e3:g} kSa/s · {cap.n_samples} samples · "
        f"{cap.duration_s * 1e3:g} ms · {stamp}"
    )


# --------------------------------------------------------------------- Plotly


def plot_capture(
    cap,
    *,
    channels: list[str] | None = None,
    max_points: int = 20_000,
    title: str | None = None,
    height: int | None = None,
    show_stats: bool = True,
    show_trigger: bool = True,
):
    """Interactive Plotly figure: one stacked row per channel, shared time axis."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    names = list(channels) if channels else cap.channel_names
    scale, unit = _time_unit(cap.duration_s)
    nrows = len(names)
    fig = make_subplots(rows=nrows, cols=1, shared_xaxes=True, vertical_spacing=0.09)

    for i, name in enumerate(names):
        ch = cap.channels[name]
        x, y = _decimate(cap.time * scale, ch.volts, max_points)
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines",
                name=name,
                line=dict(color=_color(name, i), width=1.6),
                hovertemplate=f"{name}<br>t = %{{x:.4g}} {unit}<br>%{{y:.4g}} V<extra></extra>",
            ),
            row=i + 1,
            col=1,
        )
        fig.update_yaxes(
            title_text=f"{name} [V]",
            gridcolor=_GRID,
            zerolinecolor="rgba(148,163,184,.55)",
            zerolinewidth=1,
            row=i + 1,
            col=1,
        )
        # Leave room above the trace on the first row for the stats box.
        lo, hi = float(np.min(ch.volts)), float(np.max(ch.volts))
        span = max(hi - lo, 1e-9)
        top = 0.30 * span if (show_stats and i == 0) else 0.06 * span
        fig.update_yaxes(range=[lo - 0.06 * span, hi + top], row=i + 1, col=1)
        if show_trigger:
            fig.add_vline(
                x=0,
                line_width=1,
                line_dash="dash",
                line_color="rgba(100,116,139,.65)",
                row=i + 1,
                col=1,
            )
        if i < nrows - 1:
            fig.update_xaxes(title_text=None, row=i + 1, col=1)

    fig.update_xaxes(
        title_text=f"Time ({unit})",
        gridcolor=_GRID,
        zeroline=False,
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor="#94a3b8",
        spikedash="dot",
    )

    label = title if title is not None else (cap.label or "Owon VDS1022(I) capture")
    fig.update_layout(
        template="plotly_white",
        title=dict(
            text=f"<b>{label}</b><br><span style='font-size:12px;color:#64748b'>{_subtitle(cap)}</span>",
            x=0.01,
            xanchor="left",
        ),
        font=dict(family=_FONT, size=12, color="#0f172a"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, xanchor="left"),
        showlegend=False,
        margin=dict(l=70, r=25, t=95, b=50),
        height=height or (140 + 250 * nrows),
        hovermode="x unified",
    )

    if show_stats:
        text = "<br>".join(_stats_line(cap, n, cap.channels[n]) for n in names)
        fig.add_annotation(
            text=text,
            xref="x domain",
            yref="y domain",
            x=0.01,
            y=0.98,
            xanchor="left",
            yanchor="top",
            showarrow=False,
            align="left",
            font=dict(size=11, family=_MONO, color="#0f172a"),
            bgcolor="rgba(255,255,255,.85)",
            bordercolor="rgba(148,163,184,.45)",
            borderwidth=1,
            borderpad=4,
        )
    return fig


def plot_spectrum(
    cap,
    channel: str = "CH1",
    *,
    db: bool = True,
    log_x: bool = False,
    max_freq: float | None = None,
    title: str | None = None,
):
    """Interactive Plotly spectrum of one channel."""
    import plotly.graph_objects as go

    from .measure import spectrum

    freqs, mag = spectrum(cap.time, cap.channels[channel].volts)
    mask = freqs > 0
    if max_freq is not None:
        mask &= freqs <= float(max_freq)
    f = freqs[mask]
    m = mag[mask]
    if db:
        y = 20.0 * np.log10(np.maximum(m, 1e-12))
        ylabel = "Magnitude [dBV]"
    else:
        y = m
        ylabel = "Magnitude [Vrms]"
    scale, unit = _freq_unit(float(f.max()) if f.size else 1.0)

    fig = go.Figure(
        go.Scatter(
            x=f * scale,
            y=y,
            mode="lines",
            name=channel,
            line=dict(color=_color(channel, 0), width=1.5),
            hovertemplate=f"f = %{{x:.4g}} {unit}<br>%{{y:.4g}}<extra></extra>",
        )
    )
    label = title if title is not None else f"{channel} spectrum — {cap.label or 'capture'}"
    fig.update_layout(
        template="plotly_white",
        title=dict(text=f"<b>{label}</b>", x=0.01, xanchor="left"),
        font=dict(family=_FONT, size=12, color="#0f172a"),
        margin=dict(l=70, r=25, t=70, b=50),
        height=360,
        xaxis_title=f"Frequency ({unit})",
        yaxis_title=ylabel,
        showlegend=False,
    )
    fig.update_xaxes(type="log" if log_x else "linear", gridcolor=_GRID)
    fig.update_yaxes(gridcolor=_GRID)
    return fig


def plot_spectrum_mpl(cap, channel: str = "CH1", *, db: bool = True, log_x: bool = False, title: str | None = None,
                      figsize=(10, 3.2), max_freq: float | None = None):
    """Static matplotlib spectrum (returns ``(fig, ax)``)."""
    import matplotlib.pyplot as plt

    from .measure import spectrum

    freqs, mag = spectrum(cap.time, cap.channels[channel].volts)
    mask = freqs > 0
    if max_freq is not None:
        mask &= freqs <= float(max_freq)
    f = freqs[mask]
    m = mag[mask]
    y = 20.0 * np.log10(np.maximum(m, 1e-12)) if db else m
    scale, unit = _freq_unit(float(f.max()) if f.size else 1.0)

    fig, ax = plt.subplots(figsize=figsize, constrained_layout=True)
    ax.plot(f * scale, y, color=_color(channel, 0), lw=1.2)
    ax.set_xscale("log" if log_x else "linear")
    ax.set_xlabel(f"Frequency ({unit})")
    ax.set_ylabel("Magnitude [dBV]" if db else "Magnitude [Vrms]")
    ax.grid(True, color="#cbd5e1", lw=0.6, alpha=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    label = title if title is not None else f"{channel} spectrum — {cap.label or 'capture'}"
    ax.set_title(label, loc="left", fontsize=11)
    return fig, ax


def plot_overlay(
    captures: list,
    channel: str = "CH1",
    *,
    labels: list[str] | None = None,
    max_points: int = 20_000,
    title: str | None = None,
    show_trigger: bool = True,
):
    """Overlay one channel from several captures on a single Plotly plot."""
    import plotly.graph_objects as go

    if not captures:
        raise ValueError("no captures to plot")
    for i, cap in enumerate(captures):
        if channel not in cap.channels:
            raise ValueError(f"capture {i + 1} has no {channel}")

    span = max(cap.duration_s for cap in captures)
    scale, unit = _time_unit(span)
    fig = go.Figure()
    for i, cap in enumerate(captures):
        name = labels[i] if labels else (cap.label or f"capture {i + 1}")
        x, y = _decimate(cap.time * scale, cap.channels[channel].volts, max_points)
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines",
                name=name,
                line=dict(color=_EXTRA_COLORS[i % len(_EXTRA_COLORS)], width=1.6),
                hovertemplate=f"{name}<br>t = %{{x:.4g}} {unit}<br>%{{y:.4g}} V<extra></extra>",
            )
        )
    if show_trigger:
        fig.add_vline(x=0, line_width=1, line_dash="dash", line_color="rgba(100,116,139,.65)")
    fig.update_layout(
        template="plotly_white",
        title=dict(text=f"<b>{title or f'{channel} overlay'}</b>", x=0.01, xanchor="left"),
        font=dict(family=_FONT, size=12, color="#0f172a"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, xanchor="left"),
        margin=dict(l=70, r=25, t=80, b=50),
        height=420,
        xaxis_title=f"Time ({unit})",
        yaxis_title=f"{channel} [V]",
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor=_GRID)
    fig.update_yaxes(gridcolor=_GRID, zerolinecolor="rgba(148,163,184,.55)")
    return fig


# ------------------------------------------------------------------ matplotlib


def plot_capture_mpl(
    cap,
    *,
    channels: list[str] | None = None,
    title: str | None = None,
    figsize: tuple[float, float] | None = None,
    show_stats: bool = True,
    max_points: int = 50_000,
):
    """Static matplotlib figure: one stacked axis per channel (returns ``fig``)."""
    import matplotlib.pyplot as plt

    names = list(channels) if channels else cap.channel_names
    scale, unit = _time_unit(cap.duration_s)
    nrows = len(names)
    fig, axes = plt.subplots(
        nrows,
        1,
        sharex=True,
        squeeze=False,
        figsize=figsize or (10, 1.9 + 2.4 * nrows),
        constrained_layout=True,
    )
    axes = axes[:, 0]
    for i, name in enumerate(names):
        ax = axes[i]
        ch = cap.channels[name]
        x, y = _decimate(cap.time * scale, ch.volts, max_points)
        ax.plot(x, y, color=_color(name, i), lw=1.2)
        ax.set_ylabel(f"{name} [V]")
        ax.grid(True, color="#cbd5e1", lw=0.6, alpha=0.8)
        ax.margins(x=0)
        lo, hi = float(ch.volts.min()), float(ch.volts.max())
        span = max(hi - lo, 1e-9)
        ax.set_ylim(lo - 0.06 * span, hi + (0.20 * span if show_stats else 0.06 * span))
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.axvline(0.0, color="#94a3b8", lw=0.8, ls="--")
        if show_stats:
            ax.text(
                0.008,
                0.96,
                _stats_line(cap, name, ch).split(": ", 1)[1],
                transform=ax.transAxes,
                va="top",
                ha="left",
                fontsize=8,
                family="DejaVu Sans Mono",
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#cbd5e1", alpha=0.85),
            )
    axes[-1].set_xlabel(f"Time ({unit})")
    label = title if title is not None else (cap.label or "Owon VDS1022(I) capture")
    fig.suptitle(f"{label}\n{_subtitle(cap)}", fontsize=11, x=0.01, ha="left")
    return fig
