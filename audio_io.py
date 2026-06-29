"""Audio decoding helpers.

In Soundmark the browser decodes all audio to WAV before upload, so this module
only needs the built-in WAV path and has NO external dependency. The ffmpeg
fallback is optional — used only if you POST a non-WAV file directly to the API.
"""

from __future__ import annotations

import io
import subprocess
import wave

import numpy as np


def _decode_wav_bytes(data: bytes):
    with wave.open(io.BytesIO(data), "rb") as w:
        rate = w.getframerate()
        n = w.getnframes()
        ch = w.getnchannels()
        width = w.getsampwidth()
        raw = w.readframes(n)
    dtype = {1: np.uint8, 2: np.int16, 4: np.int32}.get(width)
    if dtype is None:
        raise ValueError(f"Unsupported sample width: {width}")
    samples = np.frombuffer(raw, dtype=dtype).astype(np.float64)
    if width == 1:                       # 8-bit PCM is unsigned, centre it
        samples = samples - 128
    if ch > 1:
        samples = samples.reshape(-1, ch)
    return samples, rate


def _decode_via_ffmpeg(data: bytes):
    """Decode arbitrary audio (mp3, m4a, webm, ogg...) to float mono 11025 Hz."""
    cmd = [
        "ffmpeg", "-i", "pipe:0",
        "-f", "f32le", "-ac", "1", "-ar", "11025",
        "-loglevel", "error", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True)
    except FileNotFoundError:
        raise RuntimeError(
            "Non-WAV file received but ffmpeg is not installed. Soundmark's UI "
            "sends WAV, so this only happens on direct non-WAV API uploads."
        )
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg decode failed: " + proc.stderr.decode(errors="ignore"))
    samples = np.frombuffer(proc.stdout, dtype=np.float32).astype(np.float64)
    return samples, 11025


def decode(data: bytes, filename: str = ""):
    """Return (samples, sample_rate). Tries wav, falls back to ffmpeg."""
    name = filename.lower()
    if name.endswith(".wav") or data[:4] == b"RIFF":
        try:
            return _decode_wav_bytes(data)
        except Exception:
            pass
    return _decode_via_ffmpeg(data)
