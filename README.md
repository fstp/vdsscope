# vdsscope

Capture, store, measure and plot waveforms from an **OWON VDS1022 / VDS1022I** USB
oscilloscope from Python or the command line.

`vdsscope` wraps the [OWON-VDS1022](https://github.com/florentbr/OWON-VDS1022) Python API
and adds:

- one self-describing HDF5 file (`.h5`) per acquisition, with calibrated volts, raw ADC
  samples, device identity, trigger settings and per-channel front-end settings
- standard measurements: Vpp, Vrms, mean, frequency, period, duty cycle, rise/fall times
  and clipping detection
- interactive Plotly plots and static matplotlib plots, plus amplitude spectra and
  multi-capture overlays
- a command line (`owon`) for capturing, listing, inspecting and exporting captures
- synthetic capture and simulated-device helpers so everything can be tried and tested
  without hardware

## Requirements

- Python **3.12+**
- [uv](https://docs.astral.sh/uv/) (recommended package/environment manager)
- An OWON VDS1022 or VDS1022I scope **only for real captures** — demos, tests, plotting
  and measurement work without hardware
- On Linux: the `libusb` shared library (for example `sudo apt install libusb-1.0-0`)
  and USB access to the scope (see [Hardware setup](#hardware-setup))

## Quick start (no hardware needed)

```bash
git clone https://github.com/fstp/vdsscope.git
cd vdsscope
uv sync

# Write three synthetic demo captures to captures/
uv run owon demo captures

# Print a summary table of all captures
uv run owon list captures

# Show metadata and measurements of one capture
uv run owon inspect captures/demo_1khz_pwm_30.h5

# Export CSV, a static PNG and a self-contained interactive HTML page
uv run owon export captures/demo_1khz_pwm_30.h5 \
    --csv /tmp/demo.csv --png /tmp/demo.png --html /tmp/demo.html
```

Synthetic captures are clearly marked (`"acquisition": "synthetic"` in the metadata) and
can never be mistaken for a real measurement.

Run the test suite with:

```bash
uv run pytest
```

## Hardware setup

1. Connect the scope over USB. The expected USB ID is `5345:1234`:

   ```bash
   lsusb | grep 5345
   ```

2. Make sure the OWON desktop application (`owon-vds-tiny` / the Java app) is **closed**;
   it holds the USB device while running.

3. On Linux, allow your user access to the device with a udev rule:

   ```bash
   echo 'SUBSYSTEMS=="usb", ATTRS{idVendor}=="5345", ATTRS{idProduct}=="1234", MODE="0666"' \
       | sudo tee /etc/udev/rules.d/70-owon-vds1022.rules
   sudo udevadm control --reload-rules
   sudo udevadm trigger
   ```

   Re-plug the scope after installing the rule.

4. Check the connection and print the scope identity and current settings:

   ```bash
   uv run owon hw-check
   ```

   On recent Linux kernels the scope can be claimed by the `usb_simple_serial` driver.
   The pinned `vds1022` API detaches that driver when the scope is opened and reattaches
   it when the capture is closed, so no manual unbind is normally needed.

> **VDS1022I note:** the isolated variant galvanically isolates the USB side, but the two
> probe grounds remain common with each other — do not use both grounds on different
> potentials.

## Capturing from the scope

Configure the channel and trigger, acquire one frame, save it and print the measurements:

```bash
uv run owon capture \
    --label "1 kHz PWM 30 %" \
    --timebase 20ms \
    --ch1 range=10v,probe=10,coupling=DC,offset=0.5 \
    --trigger source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE
```

The capture is written to `captures/<timestamp>_<label-slug>.h5`. Use `--name` to choose
the file stem yourself.

Useful variations:

```bash
# Two channels at once
uv run owon capture --timebase 20ms --name two-channel.h5 \
    --ch1 range=10v,probe=10,coupling=DC,offset=0.5 \
    --ch2 range=10v,probe=10,coupling=DC,offset=0.5 \
    --trigger source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE

# Continuous read for one second (the upstream read mode is limited to roughly 100 kSa/s)
uv run owon capture --duration 1s --sampling 50k --name slow.h5 \
    --ch1 range=10v,probe=10,coupling=DC,offset=0.5
```

### How acquisition settings work

- **`--timebase 20ms`** always captures 5000 samples spread across that duration, so
  `20ms` gives 250 kSa/s. The scope selects the nearest available sampling rate.
- **`--sampling 250k`** sets the sampling rate directly; one frame is still 5000 samples.
  If neither `--timebase` nor `--sampling` is given, the CLI defaults to `250k`.
- **`--duration 1s`** switches from a single triggered frame (`fetch`) to a continuous
  block (`read`). Combine it with `--sampling` and `--timeout`.
- **`--trigger ... sweep=ONCE`** waits for one trigger event. If the signal never triggers,
  the command fails with a timeout after `--timeout` seconds (default 30). Use
  `sweep=AUTO` if you want a frame even without a trigger event.

### Command reference

| Command | What it does |
| --- | --- |
| `owon capture [options]` | Configure the scope, acquire a frame or continuous block, save `.h5` and print measurements |
| `owon list [DIR] [--csv PATH]` | Table of all `.h5` captures in a directory; optionally write the table as CSV |
| `owon inspect FILE` | Print the full metadata JSON and measurement table of one capture |
| `owon export FILE --csv PATH --png PATH --html PATH` | Write sidecar exports (at least one format required; `--dpi` for PNG, default 150) |
| `owon demo [DIR]` | Write synthetic demo captures (no hardware needed) |
| `owon hw-check [--debug]` | Connect to the scope and print device identity and current settings |

`owon capture` options:

| Option | Default | Description |
| --- | --- | --- |
| `--label TEXT` | empty | Short description stored in the capture |
| `--notes TEXT` | empty | Free-form notes stored in the capture |
| `--timebase SPEC` | — | Frame duration for 5000 samples, e.g. `20ms`, `5ms`, `100us` |
| `--sampling SPEC` | `250k` | Sampling rate, e.g. `100k`, `1M` (ignored when `--timebase` is set) |
| `--ch1 SPEC` | `range=10v,probe=10,coupling=DC,offset=0.5` | CH1 front-end settings |
| `--ch2 SPEC` | off | CH2 front-end settings (same syntax as `--ch1`) |
| `--trigger SPEC` | — | Trigger settings |
| `--duration SPEC` | — | Continuous read for this duration, e.g. `1s`, instead of one frame |
| `--timeout SECONDS` | `30` | Acquisition timeout |
| `--outdir DIR` | `captures` | Output directory |
| `--name STEM` | timestamp + label slug | Output file name/stem (`.h5` is appended if missing) |
| `--debug` | off | Verbose `vds1022` USB logging |

## Channel and trigger specifications

The CLI flags and `Scope.configure(...)` accept comma-separated `key=value` strings.
The Python API also accepts dicts or `ChannelSpec` / `TriggerSpec` objects.

### Channel spec

Example: `range=10v,probe=10,coupling=DC,offset=0.5`

| Key | Values | Notes |
| --- | --- | --- |
| `range` | voltage, e.g. `10v`, `500mv` | Full 10-division range at the probe; the scope picks the nearest available range |
| `probe` | ratio `>= 1`, e.g. `10` or `x10` | Probe attenuation ratio |
| `coupling` | `DC`, `AC`, `GND` | Input coupling (default `DC`) |
| `offset` | `0` to `1`, or fraction/percent | Zero-volt position: `0.5` is centre; values toward `0` or `1` shift the zero level |

### Trigger spec

Example: `source=CH1,mode=EDGE,condition=RISE,level=1.65v,position=0.5,sweep=ONCE`

| Key | Values | Notes |
| --- | --- | --- |
| `source` | `CH1`, `CH2`, `EXT` | Trigger source (default `CH1`) |
| `mode` | `EDGE`, `SLOPE`, `PULSE` | Trigger mode (default `EDGE`) |
| `condition` | `EDGE`: `RISE`, `FALL` — `SLOPE`/`PULSE`: `RISE_SUP`, `RISE_EQU`, `RISE_INF`, `FALL_SUP`, `FALL_EQU`, `FALL_INF` | Trigger condition |
| `level` | voltage, e.g. `1.65v`; for `SLOPE` a pair, e.g. `1v/4v` | Trigger level |
| `position` | `0` to `1` | Horizontal trigger position: `0` left, `0.5` centre, `1` right |
| `sweep` | `AUTO`, `NORMAL`, `ONCE` | Sweep mode (default `ONCE`) |
| `width` | time, e.g. `2ms` | Pulse/slope width condition (default `30ns`) |
| `holdoff` | time, e.g. `100us` | Holdoff before the next trigger (default `100ns`) |

Supported trigger modes map directly to the upstream API constants; edge mode is the
usual choice for logic/PWM signals.

## Python API

### Capture from hardware

```python
from vdsscope import Scope

with Scope() as scope:
    scope.configure(
        timebase="20ms",
        ch1="range=10v,probe=10,coupling=DC,offset=0.5",
        trigger="source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE",
    )
    cap = scope.capture(label="1 kHz PWM 30 %", notes="bench test")
    print(cap.summary())
    cap.save("captures/pwm30.h5")
```

Other `Scope` options:

```python
with Scope(debug=True) as scope:   # verbose USB logging
    scope.configure(
        sampling="100k",           # or timebase="20ms"
        ch1={"range": "10v", "probe": 10, "coupling": "DC", "offset": 0.5},
        ch2="range=10v,probe=10,coupling=DC,offset=0.5",
        trigger={"source": "CH1", "condition": "RISE", "level": "1.65v", "sweep": "ONCE"},
    )
    print(scope.info())                       # device identity + current settings
    cap = scope.capture(label="capture", duration="1s", timeout=30)
```

`Scope` is a context manager; it calls `dispose()` on exit to release the USB device
(the underlying `vds1022.VDS1022` object is a singleton, so always close it).

### Load, inspect and measure a capture

```python
from vdsscope import load_capture

cap = load_capture("captures/pwm30.h5")

print(cap.channel_names)      # ['CH1'] or ['CH1', 'CH2']
print(cap.n_samples)          # number of samples per channel
print(cap.sampling_rate)      # Hz
print(cap.duration_s)         # seconds
print(cap.meta)               # device identity, trigger, front-end settings, notes

df = cap.measurements()       # pandas DataFrame: one column per channel
print(df)
print(df.loc["vpp_v", "CH1"])
```

Measurement rows include:

| Row | Meaning |
| --- | --- |
| `vmin_v`, `vmax_v`, `vpp_v` | Minimum, maximum and peak-to-peak voltage |
| `vmean_v`, `vmedian_v` | Mean and median voltage |
| `vrms_v`, `vac_rms_v` | Total RMS (DC + AC) and AC-only RMS (standard deviation) |
| `v_low_v`, `v_high_v` | 5th and 95th percentiles |
| `freq_hz`, `period_s`, `duty_pct` | Frequency, period and duty cycle from noise-filtered edges (`None` when not applicable) |
| `rise_time_s`, `fall_time_s` | Average 10–90 % / 90–10 % edge times (`None` when not measurable) |
| `clipped`, `clipped_pct` | Whether/how much the raw ADC hit the ±125 full-scale limit (`None` for synthetic captures) |
| `n_samples`, `duration_s` | Frame size and duration |

Frequency and duty measurements use Schmitt-style hysteresis, so noisy traces are
handled without producing spurious edges.

### Plotting and spectra

```python
import matplotlib

matplotlib.use("Agg")       # optional: headless export

# Interactive Plotly figure (also works in Jupyter)
fig = cap.plot()            # stats overlay + trigger marker at t = 0
fig.write_html("capture.html", include_plotlyjs=True)

# Static matplotlib figure
fig = cap.plot_mpl()
fig.savefig("capture.png")

# Amplitude spectrum (one-sided, AC component; returns frequencies, RMS magnitudes)
freqs, mag = cap.spectrum("CH1")
fig = cap.plot_spectrum("CH1", db=True, log_x=False)

from vdsscope import plot_spectrum_mpl
fig, ax = plot_spectrum_mpl(cap, "CH1")

# Overlay the same channel from several captures
from vdsscope import plot_overlay
fig = plot_overlay([cap1, cap2], channel="CH1", labels=["30 %", "50 %"])
```

### Data conversion and slicing

```python
df = cap.to_dataframe()                  # indexed by time_s, one column per channel
values = cap.to_numpy()                  # [time, CH1, CH2, ...]
cap.to_csv("capture.csv")                # time_s,ch1_v[,ch2_v]
sub = cap.slice(-5e-3, 5e-3)             # crop to a time window in seconds
```

### Without hardware

Synthetic captures and a simulated device let you exercise the full pipeline offline:

```python
from vdsscope import Scope, synthetic_capture
from vdsscope.fake import FakeDevice

# A synthetic Capture in the real file format (metadata marks it as synthetic)
cap = synthetic_capture(
    waveform="square", freq=1000, duty=0.3,
    v_low=0.0, v_high=3.3, noise=0.01,
    sample_rate=250_000, duration=0.02,
    label="synthetic PWM",
)

# Drive Scope -> configure -> capture -> save with a simulated scope
scope = Scope(dev=FakeDevice(waveform="square", freq=1000, duty=0.3))
scope.configure(
    timebase="20ms",
    ch1="range=10v,probe=10,coupling=DC,offset=0.5",
    trigger="source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE",
)
cap = scope.capture(label="fake capture", timeout=None)
scope.close()
```

## Jupyter notebook

`notebooks/captures.ipynb` walks through capture, load, plotting, measurements, spectrum
and comparing captures:

```bash
uv run jupyter lab notebooks/captures.ipynb
```

Execute it headlessly (useful as a smoke test):

```bash
uv run jupyter nbconvert --to notebook --execute notebooks/captures.ipynb \
    --output /tmp/captures-executed.ipynb
```

## Optional Task shortcuts

If [go-task](https://taskfile.dev) is installed, `Taskfile.yml` provides shortcuts around
the same `uv run ...` commands:

```bash
task --list
task setup           # uv sync
task test            # pytest
task demo            # write synthetic captures to captures/
task list            # table + captures/index.csv
task example         # end-to-end test without hardware
task hw-check        # connect to scope and print info
task capture -- --label "1 kHz PWM" --timebase 20ms
task inspect FILE=captures/demo_1khz_pwm_30.h5
task export FILE=captures/demo_1khz_pwm_30.h5
task plot            # JupyterLab
task nb-exec         # execute notebook headlessly
task clean           # remove Python caches (keeps captures/)
```

Nothing in the toolkit requires Task — every task is a thin wrapper over `uv run`.

## Capture format

One acquisition is one immutable `.h5` file (HDF5), format `owon-vds1022-capture` version 1:

- `/time` — `float64 (N)`, seconds, `0` at the trigger point
- `/channels/CH1/volts` — `float32 (N)`, calibrated volts
- `/channels/CH1/adc` — `int8 (N)`, raw 8-bit ADC codes when captured from the scope
  (optional; absent on synthetic captures)
- `/channels/CH2/...` — same layout when CH2 is enabled
- root attributes: `format`, `format_version`, `created_at`, `label`, `sampling_rate_hz`
- root attribute `meta_json` — full metadata as JSON: device identity and versions,
  acquisition mode, trigger settings, notes, and per-channel front-end settings
  (V/div, probe ratio, coupling, offset, visible voltage window)

Existing capture files remain readable across releases until the format version increases.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `owon hw-check` says the scope is not available | `lsusb \| grep 5345` should show `5345:1234`. Re-plug the scope, check the cable/USB port, and make sure the OWON desktop app is closed. On Linux verify the udev rule above and re-plug. |
| `acquisition timed out ... (no trigger?)` | With `sweep=ONCE` the scope waits for a trigger edge. Check the trigger source/condition/level or use `sweep=AUTO`. Increase `--timeout` if needed. |
| `ModuleNotFoundError: No module named 'usb'` or missing packages | Run `uv sync` from the repository root. |
| `libusb` library not found / USB backend error | Install the system `libusb` library (`libusb-1.0-0` on Debian/Ubuntu). |
| `... range not available, selecting ...` | The scope chose the nearest available volts/div range; this is informational. |
| Need verbose USB logs | Add `--debug` to `owon hw-check` / `owon capture`, or `Scope(debug=True)`. |

## Project layout

```
Taskfile.yml               optional go-task shortcuts
src/vdsscope/capture.py    Capture / ChannelData, HDF5 save/load, CSV / DataFrame conversion
src/vdsscope/device.py     Scope wrapper, ChannelSpec / TriggerSpec parsing, metadata
src/vdsscope/measure.py    measurements and spectrum
src/vdsscope/plotting.py   Plotly and matplotlib plots
src/vdsscope/synthetic.py  synthetic captures for tests and demo
src/vdsscope/fake.py       simulated VDS1022 device for tests without hardware
src/vdsscope/cli.py        `owon` command line
notebooks/captures.ipynb   guided tour: capture -> load -> plot -> measure -> spectrum -> compare
tests/                     pytest suite (runs without hardware)
```

The `vds1022` dependency in `pyproject.toml` is pinned to a specific upstream
[OWON-VDS1022](https://github.com/florentbr/OWON-VDS1022) commit and installed with
`uv sync`.
