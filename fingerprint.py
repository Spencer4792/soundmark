"""
Shazam-style audio fingerprinting engine.

Pipeline:
  audio (mono, resampled) -> STFT spectrogram -> local peak picking
  -> constellation map -> combinatorial hashing of (anchor, target) pairs.

A "fingerprint" is a list of (hash, time_offset) tuples. Hashes from a query
clip are matched against a database of song hashes; the correct song shows a
sharp peak in the histogram of (db_time - query_time) offsets.

Pure numpy/scipy so it runs anywhere.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

import numpy as np
from scipy import signal
from scipy.ndimage import maximum_filter


# ---- Tunable parameters -----------------------------------------------------

SAMPLE_RATE = 11025          # downsample everything to this; plenty for music ID
WINDOW_SIZE = 1024           # STFT window (samples)
OVERLAP_RATIO = 0.5          # 50% overlap between windows
FAN_VALUE = 15               # how many forward neighbours each anchor pairs with
AMP_PERCENTILE = 75          # keep peaks louder than this percentile of the spec
PEAK_NEIGHBORHOOD = 10       # local-maxima neighbourhood size (bins)
MIN_HASH_TIME_DELTA = 0      # min time gap (frames) between paired peaks
MAX_HASH_TIME_DELTA = 200    # max time gap (frames) between paired peaks
FINGERPRINT_REDUCTION = 20   # bits of the SHA1 hash we keep (hex chars)


@dataclass
class Peak:
    freq: int   # frequency bin index
    time: int   # time frame index


def to_mono_resampled(samples: np.ndarray, src_rate: int) -> np.ndarray:
    """Convert to float mono and resample to SAMPLE_RATE."""
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim == 2:                       # (n, channels) -> mono
        samples = samples.mean(axis=1)
    if src_rate != SAMPLE_RATE and len(samples) > 0:
        n_out = int(round(len(samples) * SAMPLE_RATE / src_rate))
        samples = signal.resample(samples, n_out)
    # normalise to avoid amplitude-dependent thresholds
    peak = np.max(np.abs(samples)) if samples.size else 0.0
    if peak > 0:
        samples = samples / peak
    return samples


def spectrogram_db(samples: np.ndarray) -> np.ndarray:
    """Magnitude spectrogram in dB."""
    nperseg = WINDOW_SIZE
    noverlap = int(WINDOW_SIZE * OVERLAP_RATIO)
    f, t, Sxx = signal.spectrogram(
        samples,
        fs=SAMPLE_RATE,
        window="hann",
        nperseg=nperseg,
        noverlap=noverlap,
        mode="magnitude",
    )
    Sxx = np.abs(Sxx)
    # to dB; floor zeros to avoid -inf
    Sxx[Sxx == 0] = 1e-10
    return 10 * np.log10(Sxx)


def find_peaks(spec: np.ndarray) -> list[Peak]:
    """2D local-maxima peak picking on the spectrogram.

    A bin is a peak if it equals the local maximum in a PEAK_NEIGHBORHOOD box
    AND is louder than the AMP_PERCENTILE percentile of the whole spectrogram.
    The relative (percentile) threshold makes this robust to overall loudness,
    so it works on quiet clips and normalised audio alike.
    """
    neighborhood = np.ones((PEAK_NEIGHBORHOOD, PEAK_NEIGHBORHOOD))
    local_max = maximum_filter(spec, footprint=neighborhood) == spec
    threshold = np.percentile(spec, AMP_PERCENTILE)
    detected = local_max & (spec > threshold)

    freqs, times = np.where(detected)
    return [Peak(int(f), int(t)) for f, t in zip(freqs, times)]


def _hash_pair(f1: int, f2: int, dt: int) -> str:
    raw = struct.pack(">HHH", f1 & 0xFFFF, f2 & 0xFFFF, dt & 0xFFFF)
    return hashlib.sha1(raw).hexdigest()[:FINGERPRINT_REDUCTION]


def generate_hashes(peaks: list[Peak]) -> list[tuple[str, int]]:
    """Combinatorial hashing: pair each anchor with FAN_VALUE later peaks."""
    peaks = sorted(peaks, key=lambda p: (p.time, p.freq))
    hashes: list[tuple[str, int]] = []
    n = len(peaks)
    for i in range(n):
        anchor = peaks[i]
        for j in range(1, FAN_VALUE + 1):
            if i + j >= n:
                break
            target = peaks[i + j]
            dt = target.time - anchor.time
            if MIN_HASH_TIME_DELTA <= dt <= MAX_HASH_TIME_DELTA:
                h = _hash_pair(anchor.freq, target.freq, dt)
                hashes.append((h, anchor.time))
    return hashes


def fingerprint(samples: np.ndarray, src_rate: int) -> list[tuple[str, int]]:
    """Full pipeline: raw samples -> list of (hash, time_offset)."""
    mono = to_mono_resampled(samples, src_rate)
    if mono.size < WINDOW_SIZE:
        return []
    spec = spectrogram_db(mono)
    peaks = find_peaks(spec)
    return generate_hashes(peaks)


def match_offsets(query_hashes, db_lookup):
    """
    db_lookup(hash) -> list of (song_id, db_time_offset).
    Returns dict: song_id -> {best_count, total_votes, offset}.
    The correct song aligns at a single consistent offset -> tall histogram bin.
    """
    from collections import defaultdict, Counter

    per_song = defaultdict(Counter)   # song_id -> Counter over diff offsets
    totals = Counter()                # song_id -> total matched hashes
    for h, qtime in query_hashes:
        for song_id, dtime in db_lookup(h):
            per_song[song_id][dtime - qtime] += 1
            totals[song_id] += 1

    results = {}
    for song_id, counter in per_song.items():
        offset, count = counter.most_common(1)[0]
        results[song_id] = {
            "aligned_matches": count,
            "total_matches": totals[song_id],
            "offset": offset,
        }
    return results
