import numpy as np
import pytest

from vdsscope import (
    ChannelSpec,
    Scope,
    TriggerSpec,
    load_capture,
    parse_channel_spec,
    parse_trigger_spec,
    parse_quantity,
)
from vdsscope.fake import FakeDevice


def test_parse_quantity():
    assert parse_quantity("2.5v", "v") == pytest.approx(2.5)
    assert parse_quantity("500mv", "v") == pytest.approx(0.5)
    assert parse_quantity("20ms", "s") == pytest.approx(0.02)
    assert parse_quantity("250k") == pytest.approx(250e3)
    assert parse_quantity("1.25MHz", "hz") == pytest.approx(1.25e6)
    assert parse_quantity(3) == pytest.approx(3.0)
    with pytest.raises(ValueError):
        parse_quantity("abc")


def test_channel_spec_parsing():
    s = parse_channel_spec("range=10v,probe=10,coupling=DC,offset=1/2")
    assert isinstance(s, ChannelSpec)
    assert s.range == "10v"
    assert s.probe == 10.0
    assert s.coupling == "DC"
    assert s.offset == 0.5
    s2 = parse_channel_spec({"range": "20v", "probe": "x10", "coupling": "ac", "offset": "20%"})
    assert s2.coupling == "AC"
    assert s2.offset == pytest.approx(0.2)
    s3 = parse_channel_spec({" Range ": " 5v ", "COUPLING": " ac "})
    assert s3.range == "5v"
    assert s3.coupling == "AC"
    assert parse_channel_spec(s) is s
    with pytest.raises(ValueError):
        parse_channel_spec("range=10v,bogus=1")
    with pytest.raises(ValueError):
        parse_channel_spec("range=10v,coupling=XX")
    with pytest.raises(ValueError):
        parse_channel_spec("range=10v,offset=2")


def test_trigger_spec_parsing():
    t = parse_trigger_spec("source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE")
    assert isinstance(t, TriggerSpec)
    assert t.mode == "EDGE" and t.level == "1.65v"
    meta = t.meta()
    assert meta["level_v"] == pytest.approx(1.65)
    assert meta["width_s"] == pytest.approx(30e-9)
    assert meta["position"] == pytest.approx(0.5)
    with pytest.raises(ValueError):
        parse_trigger_spec("source=CH1,condition=NOPE")
    with pytest.raises(ValueError):
        parse_trigger_spec("source=CH9")
    slope = parse_trigger_spec("mode=SLOPE,condition=RISE_SUP,level=1v/2v")
    assert slope.level == ("1v", "2v")
    assert slope.meta()["level_v"] == [1.0, 2.0]
    mapped = parse_trigger_spec({" SOURCE ": " ch2 ", "Condition": "fall"})
    assert mapped.source == "CH2"
    assert mapped.condition == "FALL"


def test_scope_fetch_with_fake_device(tmp_path):
    dev = FakeDevice(waveform="square", freq=1000, duty=0.3, v_low=0.0, v_high=3.3)
    scope = Scope(dev=dev)
    scope.configure(
        timebase="20ms",
        ch1="range=10v,probe=10,coupling=DC,offset=0.5",
        trigger="source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE",
    )
    cap = scope.capture(label="fake fetch", notes="n", timeout=None)

    assert cap.channel_names == ["CH1"]
    assert cap.n_samples == 5000
    assert cap.sampling_rate == pytest.approx(250e3)
    assert cap.ch1.adc is not None
    assert cap.meta["acquisition"] == "fetch"
    assert cap.meta["label"] == "fake fetch"
    assert cap.meta["notes"] == "n"
    assert cap.meta["device"]["serial"] == "FAKE0000001"
    assert cap.meta["trigger"]["level_v"] == pytest.approx(1.65)
    assert cap.ch1.config["v_per_div"] == pytest.approx(1.0)
    assert cap.ch1.config["probe"] == 10.0
    assert cap.ch1.config["coupling"] == "DC"
    assert cap.time[0] == pytest.approx(-0.01, abs=1e-3)

    m = cap.measurements()
    assert m.loc["freq_hz", "CH1"] == pytest.approx(1000.0, rel=0.01)
    assert m.loc["duty_pct", "CH1"] == pytest.approx(30.0, abs=1.0)
    assert m.loc["vpp_v", "CH1"] == pytest.approx(3.3, rel=0.03)

    loaded = load_capture(cap.save(tmp_path / "fake.h5"))
    np.testing.assert_array_equal(loaded.ch1.adc, cap.ch1.adc)
    np.testing.assert_array_equal(loaded.ch1.volts, cap.ch1.volts)
    assert loaded.ch1.config["v_per_div"] == pytest.approx(1.0)
    assert loaded.meta["device"]["serial"] == "FAKE0000001"
    scope.close()


def test_scope_two_channels_read():
    dev = FakeDevice(waveform="sine", freq=2000, amplitude=1.0)
    scope = Scope(dev=dev)
    scope.configure(
        sampling="100k",
        ch1="range=10v,probe=10,coupling=DC,offset=0.5",
        ch2="range=10v,probe=10,coupling=DC,offset=0.5",
        trigger="source=CH1,condition=RISE,level=0v,position=0.5,sweep=ONCE",
    )
    cap = scope.capture(label="read", duration="2ms", timeout=None)
    assert cap.channel_names == ["CH1", "CH2"]
    assert cap.meta["acquisition"] == "read"
    assert cap.n_samples == 200
    assert cap.sampling_rate == pytest.approx(100e3)
    assert cap.ch2.config["v_per_div"] == pytest.approx(1.0)
    m = cap.measurements()
    assert m.loc["freq_hz", "CH1"] == pytest.approx(2000.0, rel=0.02)
    assert m.loc["freq_hz", "CH2"] == pytest.approx(2000.0, rel=0.02)
    scope.close()


def test_scope_info():
    dev = FakeDevice()
    scope = Scope(dev=dev)
    scope.configure(sampling="250k", ch1="range=10v,probe=10,coupling=DC,offset=0.5")
    info = scope.info()
    assert info["device"]["serial"] == "FAKE0000001"
    assert info["sampling_rate_hz"] == pytest.approx(250e3)
    assert info["channels"]["CH1"]["v_per_div"] == pytest.approx(1.0)
    assert info["trigger"] is None
    scope.close()
