import numpy as np
import pytest

from vdsscope import (
    FORMAT_NAME,
    FORMAT_VERSION,
    Capture,
    ChannelData,
    load_capture,
    save_capture,
    synthetic_capture,
)


def test_synthetic_capture_basics():
    cap = synthetic_capture(waveform="square", freq=1000, duty=0.3, sample_rate=250_000, duration=0.02)
    assert cap.channel_names == ["CH1"]
    assert cap.n_samples == 5000
    assert cap.sampling_rate == pytest.approx(250_000)
    assert cap.duration_s == pytest.approx(0.02)
    assert cap.time[0] == pytest.approx(-0.01)
    assert cap.meta["acquisition"] == "synthetic"
    assert "not a hardware measurement" in cap.meta["notes"]
    assert cap.ch1.config["v_per_div"] > 0


def test_hdf5_roundtrip(tmp_path):
    cap = synthetic_capture(
        waveform="sine", freq=2000, amplitude=2.0, noise=0.01, label="roundtrip", notes="hello"
    )
    path = cap.save(tmp_path / "cap.h5")
    loaded = load_capture(path)

    assert loaded.channel_names == ["CH1"]
    np.testing.assert_array_equal(loaded.time, cap.time)
    np.testing.assert_array_equal(loaded.ch1.volts, cap.ch1.volts)
    assert loaded.ch1.config == cap.ch1.config
    assert loaded.label == "roundtrip"
    assert loaded.meta["notes"] == cap.meta["notes"]
    assert "hello" in loaded.meta["notes"]
    assert loaded.meta["device"] == {"model": "synthetic"}
    assert loaded.meta["trigger"] == cap.meta["trigger"]
    assert loaded.meta["format"] == FORMAT_NAME
    assert loaded.meta["format_version"] == FORMAT_VERSION
    assert loaded.sampling_rate == pytest.approx(cap.sampling_rate)


def test_save_load_with_adc(tmp_path):
    t = np.arange(100, dtype=np.float64) * 1e-5
    volts = np.sin(2 * np.pi * 500 * t)
    adc = np.arange(100, dtype=np.int8)
    cap = Capture(t, {"CH1": ChannelData("CH1", volts, adc, {"v_per_div": 1.0})}, {"label": "adc"})
    loaded = load_capture(save_capture(cap, tmp_path / "adc.h5"))
    np.testing.assert_array_equal(loaded.ch1.adc, adc)
    np.testing.assert_array_equal(loaded.ch1.volts, cap.ch1.volts)
    assert loaded.ch1.adc.dtype == np.int8
    assert loaded.ch1.volts.dtype == np.float32


def test_slice_and_dataframe():
    cap = synthetic_capture(waveform="square", freq=1000, duration=0.02)
    sub = cap.slice(-0.002, 0.002)
    assert 0 < sub.n_samples < cap.n_samples
    assert sub.time.min() >= -0.002
    assert sub.time.max() <= 0.002
    assert sub.sampling_rate == pytest.approx(cap.sampling_rate)
    assert sub.meta["slice"] == {"start_s": -0.002, "stop_s": 0.002}

    df = cap.to_dataframe()
    assert list(df.columns) == ["CH1"]
    assert df.index.name == "time_s"
    assert len(df) == cap.n_samples
    with pytest.raises(ValueError):
        cap.slice(1.0, 2.0)


def test_to_csv(tmp_path):
    cap = synthetic_capture(waveform="square", duration=0.004, sample_rate=100_000)
    out = cap.to_csv(tmp_path / "cap.csv")
    lines = out.read_text().splitlines()
    assert lines[0] == "time_s,ch1_v"
    assert len(lines) == 401
    assert cap.to_numpy().shape == (400, 2)


def test_validation():
    ch = ChannelData("CH1", np.zeros(4))
    with pytest.raises(ValueError):
        Capture(np.zeros(5), {"CH1": ch})
    with pytest.raises(ValueError):
        Capture(np.zeros(4), {})
    with pytest.raises(ValueError):
        Capture(np.zeros(0), {"CH1": ch})
    with pytest.raises(ValueError):
        ChannelData("CH1", np.zeros(4), np.zeros(3, dtype=np.int8))


def test_load_rejects_other_hdf5(tmp_path):
    import h5py

    p = tmp_path / "other.h5"
    with h5py.File(p, "w") as f:
        f.attrs["format"] = "something-else"
    with pytest.raises(ValueError):
        load_capture(p)
