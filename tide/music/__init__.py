"""Music: score clock, compilation, instruments, stem rendering, transport and scheduling."""

from tide.music.clock import tick_to_frame
from tide.music.compile import compile_score
from tide.music.playback import music_layers, state_at
from tide.music.render import render_stem
from tide.music.schedule import schedule
from tide.music.transport import MusicTransport
from tide.music.validate import validate_score

__all__ = [
    "MusicTransport",
    "compile_score",
    "music_layers",
    "render_stem",
    "schedule",
    "state_at",
    "tick_to_frame",
    "validate_score",
]
