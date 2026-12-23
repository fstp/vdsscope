"""Command line interface: ``owon <command>``."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

__all__ = ["main", "build_parser"]


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "capture"


# -------------------------------------------------------------------- commands


def _cmd_capture(args) -> int:
    from .device import Scope

    ch1 = args.ch1 or "range=10v,probe=10,coupling=DC,offset=0.5"
    sampling = args.sampling if args.sampling else (None if args.timebase else "250k")

    try:
        scope = Scope(debug=args.debug)
    except Exception as exc:
        print(f"error: could not open the scope: {exc}", file=sys.stderr)
        print("hint: is the VDS1022I plugged in? `lsusb | grep 5345` should list 5345:1234.", file=sys.stderr)
        return 1

    try:
        scope.configure(
            ch1=ch1,
            ch2=args.ch2,
            timebase=args.timebase,
            sampling=sampling,
            trigger=args.trigger,
        )
        cap = scope.capture(
            label=args.label, notes=args.notes, duration=args.duration, timeout=args.timeout
        )
    except TimeoutError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        scope.close()

    stem = args.name or f"{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}_{_slug(args.label)}"
    if not stem.endswith(".h5"):
        stem += ".h5"
    path = cap.save(Path(args.outdir) / stem)

    print(f"saved {path}")
    print(
        f"{cap.n_samples} samples/channel · {cap.sampling_rate / 1e3:g} kSa/s · "
        f"{cap.duration_s * 1e3:g} ms · channels: {', '.join(cap.channel_names)}"
    )
    print(cap.measurements().to_string(float_format=lambda v: f"{v:.4g}"))
    return 0


def _cmd_list(args) -> int:
    import pandas as pd

    from .capture import load_capture

    files = sorted(Path(args.dir).glob("*.h5"))
    if not files:
        print(f"no captures (*.h5) in {args.dir}")
        return 0

    rows = []
    for p in files:
        try:
            cap = load_capture(p)
        except Exception as exc:  # keep listing the rest
            rows.append({"file": p.name, "label": f"<unreadable: {exc}>"})
            continue
        m = cap.measurements()
        row = {
            "file": p.name,
            "label": cap.label,
            "created_at": str(cap.meta.get("created_at", ""))[:16],
            "channels": ",".join(cap.channel_names),
            "rate_khz": round(cap.sampling_rate / 1e3, 3),
            "samples": cap.n_samples,
        }
        for ch in ("CH1", "CH2"):
            if ch in m.columns:
                row[f"{ch}_vpp"] = round(float(m.loc["vpp_v", ch]), 4)
                row[f"{ch}_vrms"] = round(float(m.loc["vrms_v", ch]), 4)
                f = m.loc["freq_hz", ch]
                row[f"{ch}_freq"] = None if pd.isna(f) else round(float(f), 3)
        rows.append(row)
    df = pd.DataFrame(rows).fillna("")
    print(df.to_string(index=False))
    if getattr(args, "csv", None):
        out = Path(args.csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out, index=False)
        print(f"wrote {out}")
    return 0


def _cmd_inspect(args) -> int:
    from .capture import load_capture

    cap = load_capture(args.file)
    print(json.dumps(cap.meta, indent=2, ensure_ascii=False, default=str))
    print()
    print(cap.measurements().to_string(float_format=lambda v: f"{v:.4g}"))
    return 0


def _cmd_export(args) -> int:
    from .capture import load_capture

    if not (args.csv or args.png or args.html):
        print("error: give at least one of --csv PATH, --png PATH, --html PATH", file=sys.stderr)
        return 2
    cap = load_capture(args.file)

    if args.csv:
        print(f"wrote {cap.to_csv(args.csv)}")
    if args.png:
        import matplotlib

        matplotlib.use("Agg", force=True)
        fig = cap.plot_mpl()
        out = Path(args.png)
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, dpi=args.dpi, bbox_inches="tight")
        print(f"wrote {out}")
    if args.html:
        fig = cap.plot()
        out = Path(args.html)
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.write_html(out, include_plotlyjs=True, full_html=True)
        print(f"wrote {out}")
    return 0


def _cmd_demo(args) -> int:
    from .synthetic import synthetic_capture

    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    demos = [
        ("demo_1khz_pwm_30.h5", dict(waveform="square", freq=1000.0, duty=0.30,
                                      v_low=0.0, v_high=3.3, noise=0.01,
                                      label="demo: 1 kHz PWM, 30 % duty")),
        ("demo_1khz_pwm_50.h5", dict(waveform="square", freq=1000.0, duty=0.50,
                                      v_low=0.0, v_high=3.3, noise=0.01,
                                      label="demo: 1 kHz PWM, 50 % duty")),
        ("demo_2khz_sine.h5", dict(waveform="sine", freq=2000.0, amplitude=2.0, offset=0.0,
                                   noise=0.005, label="demo: 2 kHz sine, 2 V peak")),
    ]
    for name, spec in demos:
        cap = synthetic_capture(sample_rate=250_000.0, duration=0.02, seed=1, **spec)
        print(f"wrote {cap.save(out / name)}")
    return 0


def _cmd_hwcheck(args) -> int:
    from .device import Scope

    try:
        scope = Scope(debug=args.debug)
    except Exception as exc:
        print(f"scope not available: {exc}", file=sys.stderr)
        return 1
    try:
        info = scope.info()
    finally:
        scope.close()
    print(json.dumps(info, indent=2, ensure_ascii=False, default=str))
    return 0


# ---------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="owon",
        description="Capture, store and plot Owon VDS1022(I) oscilloscope measurements.",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    c = sub.add_parser("capture", help="capture one frame from a connected scope into a .h5 file")
    c.add_argument("--label", default="", help="short description stored in the capture")
    c.add_argument("--notes", default="", help="free-form notes stored in the capture")
    c.add_argument("--timebase", help="frame duration, e.g. 20ms (5000 samples across this range)")
    c.add_argument("--sampling", help="sampling rate, e.g. 250k (default unless --timebase)")
    c.add_argument("--ch1", metavar="SPEC",
                   help="CH1 front-end: range=10v,probe=10,coupling=DC,offset=0.5")
    c.add_argument("--ch2", metavar="SPEC", help="CH2 front-end (same syntax as --ch1); omitted = off")
    c.add_argument("--trigger", metavar="SPEC",
                   help="trigger: source=CH1,mode=EDGE,condition=RISE,level=1.65v,position=0.5,sweep=ONCE")
    c.add_argument("--duration", help="continuous read for this long, e.g. 1s, instead of one frame")
    c.add_argument("--timeout", type=float, default=30.0, help="acquisition timeout in seconds (default 30)")
    c.add_argument("--outdir", default="captures", help="directory for the .h5 file (default captures)")
    c.add_argument("--name", help="file name/stem (default: timestamp + slug of the label)")
    c.add_argument("--debug", action="store_true", help="verbose vds1022 USB logging")
    c.set_defaults(func=_cmd_capture)

    ls = sub.add_parser("list", help="table of captures in a directory")
    ls.add_argument("dir", nargs="?", default="captures")
    ls.add_argument("--csv", metavar="PATH", help="also write the table to this CSV file")
    ls.set_defaults(func=_cmd_list)

    ins = sub.add_parser("inspect", help="print metadata and measurements of one capture")
    ins.add_argument("file")
    ins.set_defaults(func=_cmd_inspect)

    ex = sub.add_parser("export", help="export a capture to CSV / PNG / interactive HTML")
    ex.add_argument("file")
    ex.add_argument("--csv", metavar="PATH")
    ex.add_argument("--png", metavar="PATH")
    ex.add_argument("--html", metavar="PATH")
    ex.add_argument("--dpi", type=int, default=150)
    ex.set_defaults(func=_cmd_export)

    dm = sub.add_parser("demo", help="write synthetic demo captures (no hardware needed)")
    dm.add_argument("dir", nargs="?", default="captures")
    dm.set_defaults(func=_cmd_demo)

    hw = sub.add_parser("hw-check", help="connect to the scope and print device info and settings")
    hw.add_argument("--debug", action="store_true")
    hw.set_defaults(func=_cmd_hwcheck)

    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
