import numpy as np
import pytest

from vdsscope import measure_capture, measure_channel, spectrum, synthetic_capture, top_peaks


def test_sine_measurements():
    cap = synthetic_capture(
        waveform="sine", freq=1000, amplitude=2.0, sample_rate=100_000, duration=0.02, noise=0.0
    )
    m = measure_channel(cap.time, cap.ch1.volts)
    assert m["vpp_v"] == pytest.approx(4.0, rel=0.01)
    assert m["vmax_v"] == pytest.approx(2.0, abs=0.02)
    assert m["vmin_v"] == pytest.approx(-2.0, abs=0.02)
    assert m["vrms_v"] == pytest.approx(2.0 / np.sqrt(2.0), rel=0.01)
    assert m["vmean_v"] == pytest.approx(0.0, abs=0.01)
    assert m["freq_hz"] == pytest.approx(1000.0, rel=0.005)
    assert m["period_s"] == pytest.approx(1e-3, rel=0.005)
    assert m["duty_pct"] == pytest.approx(50.0, abs=1.0)
    # 10-90 % rise of a 1 kHz sine (10 % to 90 % of the full min-to-max swing) is ~295 us
    assert m["rise_time_s"] == pytest.approx(295e-6, abs=15e-6)
    assert m["clipped"] is None


def test_square_pwm_measurements():
    cap = synthetic_capture(
        waveform="square", freq=1000, duty=0.25, v_low=0.0, v_high=3.3,
        sample_rate=250_000, duration=0.02, noise=0.0,
    )
    m = measure_channel(cap.time, cap.ch1.volts)
    assert m["freq_hz"] == pytest.approx(1000.0, rel=0.005)
    assert m["duty_pct"] == pytest.approx(25.0, abs=0.5)
    assert m["vpp_v"] == pytest.approx(3.3, abs=0.01)
    assert m["vmax_v"] == pytest.approx(3.3, abs=0.01)
    assert m["vmin_v"] == pytest.approx(0.0, abs=0.01)
    assert m["vrms_v"] == pytest.approx(3.3 * np.sqrt(0.25), rel=0.02)
    assert m["rise_time_s"] is not None and m["rise_time_s"] < 50e-6
    assert m["fall_time_s"] is not None and m["fall_time_s"] < 50e-6


def test_noisy_square_is_stable():
    cap = synthetic_capture(
        waveform="square", freq=1000, duty=0.3, v_low=0.0, v_high=3.3,
        sample_rate=100_000, duration=0.05, noise=0.03, seed=4,
    )
    m = measure_channel(cap.time, cap.ch1.volts)
    assert m["freq_hz"] == pytest.approx(1000.0, rel=0.01)
    assert m["duty_pct"] == pytest.approx(30.0, abs=1.5)


def test_dc_measurements():
    cap = synthetic_capture(waveform="dc", offset=1.5, sample_rate=10_000, duration=0.01)
    m = measure_channel(cap.time, cap.ch1.volts)
    assert m["vpp_v"] == pytest.approx(0.0, abs=1e-6)
    assert m["vmean_v"] == pytest.approx(1.5, abs=1e-4)
    assert m["vrms_v"] == pytest.approx(1.5, abs=1e-4)
    assert m["freq_hz"] is None
    assert m["duty_pct"] is None
    assert m["rise_time_s"] is None


def test_clipping_detection():
    cap = synthetic_capture(waveform="sine", freq=1000, amplitude=1.0, sample_rate=100_000, duration=0.01)
    adc = np.zeros(cap.n_samples, dtype=np.int8)
    adc[10:20] = 125
    m = measure_channel(cap.time, cap.ch1.volts, adc)
    assert m["clipped"] is True
    assert m["clipped_pct"] == pytest.approx(1.0)
    m2 = measure_channel(cap.time, cap.ch1.volts, np.zeros_like(adc))
    assert m2["clipped"] is False
    assert m2["clipped_pct"] == 0.0


def test_measure_capture_dataframe():
    cap = synthetic_capture(waveform="square", freq=1000, duty=0.3, duration=0.02)
    df = cap.measurements()
    assert list(df.columns) == ["CH1"]
    for key in ("vpp_v", "vrms_v", "freq_hz", "duty_pct", "vmin_v", "vmax_v"):
        assert key in df.index
    assert df.loc["freq_hz", "CH1"] == pytest.approx(1000.0, rel=0.005)


def test_spectrum_sine():
    cap = synthetic_capture(
        waveform="sine", freq=1000, amplitude=2.0, sample_rate=100_000, duration=0.1, noise=0.0
    )
    f, m = spectrum(cap.time, cap.ch1.volts)
    assert len(f) == len(m)
    k = int(np.argmax(m))
    assert f[k] == pytest.approx(1000.0, abs=12.0)
    assert m[k] == pytest.approx(2.0 / np.sqrt(2.0), rel=0.03)
    assert m[0] == 0.0
    peaks = top_peaks(f, m, n=3)
    assert peaks[0][0] == pytest.approx(1000.0, abs=12.0)


def test_spectrum_square_harmonics():
    cap = synthetic_capture(
        waveform="square", freq=1000, duty=0.5, v_low=0.0, v_high=1.0,
        sample_rate=200_000, duration=0.1, noise=0.0,
    )
    f, m = spectrum(cap.time, cap.ch1.volts)
    peaks = top_peaks(f, m, n=4, min_sep_hz=200)
    freqs = [p[0] for p in peaks]
    mags = [p[1] for p in peaks]
    for expected in (1000, 3000, 5000, 7000):
        assert any(abs(x - expected) < 25 for x in freqs)
    assert mags[0] > mags[1] > mags[2] > mags[3]
    assert mags[1] / mags[0] == pytest.approx(1 / 3, rel=0.25)


def test_spectrum_window_validation():
    t = np.arange(100) * 1e-5
    with pytest.raises(ValueError):
        spectrum(t, np.sin(t), window="nope")
