# vdsscope — Owon VDS1022(I) capture & notebook helpers

Small toolkit around the [OWON-VDS1022](https://github.com/florentbr/OWON-VDS1022) Python API
(local checkout: `~/github/OWON-VDS1022`):

- capture one acquisition into a self-describing HDF5 file (`.h5`)
- compute standard measurements (Vpp, Vrms, frequency, duty, edge times, clipping)
- plot in a notebook: interactive Plotly or static matplotlib
- list / inspect / export captures from the command line

## Run it yourself

Open a terminal on burken (or ssh in) and `cd ~/github/vdsscope`:

```bash
task --list          # every task below with a short description
task setup           # uv sync (once per checkout / dependency change)
task hw-check        # is the scope connected? prints identity and settings
task capture -- --label "1 kHz PWM 30 %" --timebase 20ms \
    --ch1 range=10v,probe=10,coupling=DC,offset=0.5 \
    --trigger source=CH1,condition=RISE,level=2.5v,position=0.5,sweep=ONCE
task list            # table of captures/ (writes captures/index.csv)
task inspect FILE=captures/<file>.h5
task export FILE=captures/<file>.h5      # sidecar .csv / .png / .html
task plot            # JupyterLab on notebooks/captures.ipynb
task test            # pytest, no hardware needed
task example         # end-to-end check without hardware
task demo            # write synthetic demo captures
task nb-exec         # execute the notebook headlessly
task clean           # drop Python caches (never touches captures/)
```

`task` is `~/bin/task` (go-task, https://taskfile.dev). In a non-login SSH shell where it is not
on PATH, call `~/bin/task ...`. The Taskfile itself puts `~/bin`, the asdf shims and
`~/.local/bin` in front of `uv`, so the tasks run the same from an interactive terminal and from
a bare SSH command. `task capture` forwards everything after `--` to `owon capture`.

### Raw uv commands (without Task)

```bash
cd ~/github/vdsscope
export PATH="$HOME/bin:$HOME/.asdf/shims:$HOME/.local/bin:$PATH"   # uv (asdf) in non-interactive shells
uv sync
uv run pytest
uv run owon hw-check
uv run owon demo captures
uv run owon list captures
uv run owon export captures/demo_1khz_pwm_30.h5 --png /tmp/demo.png --html /tmp/demo.html --csv /tmp/demo.csv
uv run owon capture --label "1 kHz PWM 30 %" --timebase 20ms \
    --ch1 range=10v,probe=10,coupling=DC,offset=0.5 \
    --trigger source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE
uv run jupyter lab notebooks/captures.ipynb
```

## Python API

```python
from vdsscope import Scope

with Scope() as scope:
    scope.configure(
        timebase="20ms",
        ch1="range=10v,probe=10,coupling=DC,offset=0.5",
        trigger="source=CH1,condition=RISE,level=1.65v,position=0.5,sweep=ONCE",
    )
    cap = scope.capture(label="1 kHz PWM 30 %")
    cap.save("captures/pwm30.h5")

from vdsscope import load_capture

cap = load_capture("captures/pwm30.h5")
cap.measurements()          # pandas DataFrame, one column per channel
cap.plot()                  # Plotly figure (interactive)
cap.plot_mpl()              # matplotlib figure (static)
freqs, mag = cap.spectrum("CH1")
```

`Scope.configure` takes spec strings (`"range=10v,probe=10,coupling=DC,offset=0.5"`), dicts or
`ChannelSpec`/`TriggerSpec` objects; the CLI `--ch1`/`--ch2`/`--trigger` flags use the same strings.
Without hardware, `vdsscope.synthetic_capture(...)` builds test captures and
`Scope(dev=FakeDevice(...))` (`vdsscope.fake`) drives the whole pipeline.

## Capture format

One acquisition = one `.h5` file (HDF5), format `owon-vds1022-capture` version 1:

- `/time` — `float64 (N)`, seconds, `0` at the trigger point
- `/channels/CH1/volts` — `float32 (N)`, calibrated volts
- `/channels/CH1/adc` — `int8 (N)`, raw 8-bit ADC codes when captured from the scope (optional)
- `/channels/CH2/...` — same, when channel 2 was on
- root attrs: `format`, `format_version`, `created_at`, `label`, `sampling_rate_hz`, and
  `meta_json` with the full metadata: device identity/versions, trigger settings (source, mode,
  condition, level, position, sweep, width, holdoff), per-channel front-end settings (V/div, probe
  ratio, coupling, offset, visible voltage window) and notes.

A capture is immutable once saved. CSV export (`cap.to_csv()` / `owon export --csv`) writes
`time_s,ch1_v[,ch2_v]`, readable by the stdlib-only tooling in `~/github/plantlight`.

## Commands

- `owon capture` — configure, acquire one frame (or `--duration 1s` for a continuous read), save the
  `.h5` file and print the measurement table
- `owon list [dir] [--csv PATH]` — summary table of all `.h5` files in a directory (optionally also
  written to a CSV index)
- `owon inspect FILE` — full metadata JSON plus measurement table
- `owon export FILE --csv PATH --png PATH --html PATH` — sidecar exports (HTML is self-contained)
- `owon demo [dir]` — write synthetic demo captures (no hardware needed)
- `owon hw-check` — connect to the scope and print device identity and current settings

## Hardware notes

- USB id `5345:1234`; udev rule `/etc/udev/rules.d/70-owon-vds-tiny.rules` (mode 0666) is installed
  on burken. If `owon hw-check` says the device is not found: `lsusb | grep 5345`, and make sure the
  Java app (`owon-vds-tiny`) is not holding the device.
- VDS1022**I** is the isolated variant: the USB side is galvanically isolated, but the two probe
  grounds are still common with each other.
- `vds1022.VDS1022` is a singleton that keeps the USB handle; use `with Scope()` / `scope.close()`.
- Environment: `uv sync`; add dependencies to `pyproject.toml`, never hand-install into `.venv`.

## Layout

```
Taskfile.yml               task runner shortcuts (go-task; see "Run it yourself")
src/vdsscope/capture.py    Capture / ChannelData, HDF5 save/load, CSV / DataFrame conversion
src/vdsscope/device.py     Scope wrapper, ChannelSpec / TriggerSpec parsing, metadata
src/vdsscope/measure.py    measurements and spectrum
src/vdsscope/plotting.py   Plotly and matplotlib plots
src/vdsscope/synthetic.py  synthetic captures for tests and demo
src/vdsscope/fake.py       simulated VDS1022 device for tests without hardware
src/vdsscope/cli.py        `owon` command line
notebooks/captures.ipynb   tour: capture → load → plot → measure → spectrum → compare
tests/                     pytest suite (runs without hardware)
```
