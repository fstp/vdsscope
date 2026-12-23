import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pytest

from vdsscope import (
    Capture,
    ChannelData,
    plot_capture,
    plot_capture_mpl,
    plot_overlay,
    plot_spectrum,
    plot_spectrum_mpl,
    synthetic_capture,
)


@pytest.fixture
def cap():
    return synthetic_capture(
        waveform="square", freq=1000, duty=0.3, sample_rate=250_000, duration=0.02, label="test capture"
    )


def test_plotly_capture(cap):
    fig = plot_capture(cap)
    assert len(fig.data) == 1
    trace = fig.data[0]
    assert trace.name == "CH1"
    x = np.asarray(trace.x, dtype=float)
    assert x.max() == pytest.approx(10.0, abs=0.05)
    assert x.min() == pytest.approx(-10.0, abs=0.05)
    assert "Time (ms)" in fig.layout.xaxis.title.text
    assert "CH1 [V]" in fig.layout.yaxis.title.text
    assert "test capture" in fig.layout.title.text
    assert len(fig.layout.shapes) >= 1
    assert any("Vpp" in (a.text or "") for a in fig.layout.annotations)
    assert "plotly" in fig.to_html(include_plotlyjs=False).lower()


def test_plotly_capture_two_channels():
    t = np.arange(1000) / 100_000.0
    ch1 = ChannelData("CH1", np.sin(2 * np.pi * 1000 * t))
    ch2 = ChannelData("CH2", np.cos(2 * np.pi * 1000 * t))
    cap = Capture(t, {"CH1": ch1, "CH2": ch2}, {"label": "two channels"})
    fig = plot_capture(cap)
    assert len(fig.data) == 2
    assert [tr.name for tr in fig.data] == ["CH1", "CH2"]
    assert fig.layout.yaxis2.title.text == "CH2 [V]"
    assert "CH2" in fig.data[1].hovertemplate


def test_plotly_decimation():
    cap = synthetic_capture(waveform="sine", freq=1000, amplitude=1.0, sample_rate=1_000_000, duration=0.05)
    fig = plot_capture(cap, max_points=2000)
    assert 0 < len(fig.data[0].x) <= 2200


def test_matplotlib_capture(cap, tmp_path):
    fig = plot_capture_mpl(cap)
    assert len(fig.axes) == 1
    assert any(len(line.get_xdata()) == cap.n_samples for line in fig.axes[0].lines)
    assert fig.axes[0].get_xlabel() == "Time (ms)"
    out = tmp_path / "plot.png"
    fig.savefig(out)
    assert out.stat().st_size > 5000
    plt.close(fig)


def test_spectrum_plot(cap):
    fig = plot_spectrum(cap, "CH1")
    assert len(fig.data) == 1
    assert "dBV" in fig.layout.yaxis.title.text
    assert "kHz" in fig.layout.xaxis.title.text
    assert fig.layout.xaxis.type != "log"
    fig2 = plot_spectrum(cap, "CH1", log_x=True, db=False)
    assert fig2.layout.xaxis.type == "log"
    assert "Vrms" in fig2.layout.yaxis.title.text


def test_spectrum_mpl(cap):
    fig, ax = plot_spectrum_mpl(cap, "CH1")
    assert len(ax.lines) == 1
    assert "Frequency" in ax.get_xlabel()
    plt.close(fig)


def test_overlay(cap):
    cap2 = synthetic_capture(waveform="square", freq=1000, duty=0.5, duration=0.02, label="second")
    fig = plot_overlay([cap, cap2], labels=["30 %", "50 %"])
    assert len(fig.data) == 2
    assert [tr.name for tr in fig.data] == ["30 %", "50 %"]
    assert "CH1 overlay" in fig.layout.title.text
    with pytest.raises(ValueError):
        plot_overlay([cap], channel="CH2")
    with pytest.raises(ValueError):
        plot_overlay([])
