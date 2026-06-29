"""
End-to-end test of the fingerprinting engine WITHOUT a microphone.

Builds several synthetic "songs" (distinct multi-tone melodies), ingests them,
then takes a short noisy snippet from the middle of one song and checks that
the engine identifies the correct track. This validates the whole pipeline:
spectrogram -> peaks -> hashes -> offset-histogram matching.
"""

import os
import numpy as np

import fingerprint as fp
from database import FingerprintDB

SR = 11025
rng = np.random.default_rng(42)


def note(freq, dur, sr=SR):
    """A single instrument-like note: harmonic stack + attack/decay envelope."""
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    s = sum((1.0 / k) * np.sin(2 * np.pi * freq * k * t) for k in range(1, 6))
    env = np.minimum(1, np.linspace(0, 1, len(t)) * 8) * np.exp(-1.5 * t)
    return s * env


def tone(freqs, dur, sr=SR):
    return sum(note(f, dur, sr) for f in freqs)


def make_song(seed, n_notes=24, note_dur=0.4):
    """Random but deterministic melody of stacked harmonic-rich chords.

    Uses harmonics + envelopes so the spectrogram has the strong, distinctive
    peaks real music has (pure sines are unrealistically fragile under noise).
    """
    r = np.random.default_rng(seed)
    scale = [220, 247, 262, 294, 330, 349, 392, 440, 494, 523, 587, 659]
    parts = []
    for _ in range(n_notes):
        chord = r.choice(scale, size=r.integers(1, 4), replace=False)
        parts.append(tone(chord.tolist(), note_dur))
    return np.concatenate(parts)


def add_noise(sig, snr_db=5):
    power = np.mean(sig ** 2)
    npow = power / (10 ** (snr_db / 10))
    return sig + rng.normal(0, np.sqrt(npow), size=sig.shape)


def main():
    db_path = "test.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    db = FingerprintDB(db_path)

    songs = {}
    for i in range(1, 6):
        sig = make_song(seed=i)
        songs[i] = sig
        h = fp.fingerprint(sig, SR)
        sid = db.add_song(f"Song {i}", f"Artist {i}", h)
        print(f"Ingested Song {i}: {len(h)} hashes, {len(sig)/SR:.1f}s")

    print("\n--- Identification tests ---")
    correct = 0
    trials = 0
    for true_id, sig in songs.items():
        # take a 5s snippet from the middle, add heavy noise
        mid = len(sig) // 2
        snip = sig[mid: mid + 5 * SR]
        snip = add_noise(snip, snr_db=0)   # 0 dB SNR = noise as loud as signal

        q = fp.fingerprint(snip, SR)
        table = db.lookup_many([h for h, _ in q])
        res = fp.match_offsets(q, lambda h: table.get(h, []))
        if not res:
            print(f"Song {true_id}: NO MATCH")
            trials += 1
            continue
        ranked = sorted(res.items(), key=lambda kv: kv[1]["aligned_matches"], reverse=True)
        best_id, best = ranked[0]
        ok = best_id == true_id
        correct += ok
        trials += 1
        print(f"Song {true_id}: predicted Song {best_id} "
              f"({best['aligned_matches']} aligned) {'OK' if ok else 'WRONG'}")

    print(f"\nAccuracy: {correct}/{trials}")

    # Negative control: random noise should NOT confidently match anything
    noise = rng.normal(0, 1, size=5 * SR)
    q = fp.fingerprint(noise, SR)
    table = db.lookup_many([h for h, _ in q])
    res = fp.match_offsets(q, lambda h: table.get(h, []))
    best = max((v["aligned_matches"] for v in res.values()), default=0)
    print(f"Negative control (pure noise): best aligned = {best} (want low, <5)")

    os.remove(db_path)
    assert correct == trials, "Not all songs identified correctly!"
    assert best < 5, "Noise produced a false positive!"
    print("\nALL TESTS PASSED ✅")


if __name__ == "__main__":
    main()
