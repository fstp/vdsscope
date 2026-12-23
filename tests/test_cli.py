from pathlib import Path

from vdsscope.cli import main


def test_demo_list_inspect_export(tmp_path, capsys):
    d = tmp_path / "captures"
    assert main(["demo", str(d)]) == 0
    files = sorted(d.glob("*.h5"))
    assert len(files) == 3
    assert {p.name for p in files} == {
        "demo_1khz_pwm_30.h5",
        "demo_1khz_pwm_50.h5",
        "demo_2khz_sine.h5",
    }

    assert main(["list", str(d)]) == 0
    out = capsys.readouterr().out
    assert "demo_1khz_pwm_30.h5" in out
    assert "CH1_vpp" in out
    idx = tmp_path / "index.csv"
    assert main(["list", str(d), "--csv", str(idx)]) == 0
    capsys.readouterr()
    lines = idx.read_text().splitlines()
    assert lines[0].startswith("file,label,created_at")
    assert len(lines) == 4

    assert main(["inspect", str(files[0])]) == 0
    out = capsys.readouterr().out
    assert '"label"' in out
    assert "vpp_v" in out
    assert "duty_pct" in out

    png = tmp_path / "p.png"
    html = tmp_path / "p.html"
    csv = tmp_path / "p.csv"
    assert main(["export", str(files[0]), "--csv", str(csv), "--png", str(png), "--html", str(html)]) == 0
    assert png.stat().st_size > 3000
    assert html.stat().st_size > 10_000
    lines = csv.read_text().splitlines()
    assert lines[0] == "time_s,ch1_v"
    assert len(lines) == 5001


def test_list_empty_dir(tmp_path, capsys):
    assert main(["list", str(tmp_path)]) == 0
    assert "no captures" in capsys.readouterr().out


def test_export_requires_a_format(tmp_path, capsys):
    d = tmp_path / "c"
    main(["demo", str(d)])
    f = sorted(d.glob("*.h5"))[0]
    assert main(["export", str(f)]) == 2
    assert "give at least one" in capsys.readouterr().err
