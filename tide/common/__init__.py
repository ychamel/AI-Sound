"""Shared errors, constants, hashing and PCM WAV helpers (no other tide imports)."""

from tide.common.constants import CHANNELS, CODEC, PPQ, SAMPLE_RATE
from tide.common.errors import TideError
from tide.common.hashing import canonical_json, digest, sha256_file
from tide.common.wav import pcm16_bytes, read_wav, write_wav

__all__ = [
    "CHANNELS", "CODEC", "PPQ", "SAMPLE_RATE", "TideError",
    "canonical_json", "digest", "sha256_file", "pcm16_bytes", "read_wav", "write_wav",
]
