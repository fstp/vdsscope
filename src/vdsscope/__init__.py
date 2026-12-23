"""vdsscope — capture, store and plot Owon VDS1022(I) oscilloscope measurements."""

from .capture import (
    FORMAT_NAME,
    FORMAT_VERSION,
    Capture,
    ChannelData,
    load_capture,
    save_capture,
)
from .device import (
    ChannelSpec,
    Scope,
    TriggerSpec,
    capture_from_frames,
    parse_channel_spec,
    parse_trigger_spec,
    parse_quantity,
)
from .measure import measure_capture, measure_channel, spectrum, top_peaks
from .plotting import (
    plot_capture,
    plot_capture_mpl,
    plot_overlay,
    plot_spectrum,
    plot_spectrum_mpl,
)
from .synthetic import sine_wave, square_wave, synthetic_capture

__version__ = "0.1.0"

__all__ = [
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "Capture",
    "ChannelData",
    "load_capture",
    "save_capture",
    "ChannelSpec",
    "TriggerSpec",
    "Scope",
    "capture_from_frames",
    "parse_channel_spec",
    "parse_trigger_spec",
    "parse_quantity",
    "measure_channel",
    "measure_capture",
    "spectrum",
    "top_peaks",
    "plot_capture",
    "plot_capture_mpl",
    "plot_spectrum",
    "plot_spectrum_mpl",
    "plot_overlay",
    "synthetic_capture",
    "sine_wave",
    "square_wave",
]
