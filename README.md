# Soundmark

![build](https://github.com/USER/soundmark/actions/workflows/build.yml/badge.svg)
![python](https://img.shields.io/badge/python-3.9%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![offline](https://img.shields.io/badge/local--first-offline%20by%20default-success)

**Hybrid audio recognition — local-first.** Soundmark identifies songs from a
short microphone clip using real acoustic fingerprinting (the same constellation
/ combinatorial-hashing technique behind commercial recognisers). It matches
against your own on-device library completely offline, and can *optionally* fall
back to an online service to identify songs you haven't indexed.

> A *soundmark* is the auditory equivalent of a landmark. Soundmark turns each
> track into a set of acoustic landmarks and recognises them again later.

## How recognition is scoped (read this first)

Audio recognition compares a clip's fingerprint against a database of known
fingerprints. That means:

- **Offline = your own library.** Soundmark can only recognise songs *you've
  added* to its local library. Upload the tracks you care about, and it
  identifies them instantly with no internet. This is the default and it's
  genuinely 100% local.
- **"Any song" needs the internet.** To recognise an arbitrary song you've never
  indexed (like the real Shazam), there's no way around querying an online
  database — the worldwide fingerprint catalog is far too large to ship locally.
  Soundmark supports this as an **opt-in** fallback via a choice of free online
  providers (**AudD** or **AcoustID + MusicBrainz**).

So Soundmark runs in two complementary modes:

| Mode | Internet | Recognises |
|------|----------|-----------|
| **Local library** (default) | No | Songs you've ingested |
| **Online fallback** (opt-in) | Yes, per lookup | Almost any commercial song |

With the fallback enabled, each clip is checked **locally first** (instant,
offline); only if it's not found *and* you're online does it query the provider.

## What stays local

- **The fingerprint engine + your library** never touch the network. The server
  binds to `127.0.0.1` and the page loads zero external scripts, fonts, or CDNs.
- **No ffmpeg / no codecs to install.** Audio decoding happens *in the browser*
  via the Web Audio API; only WAV reaches Python, so the base install is just
  Flask + numpy + scipy.
- **Online lookup is the only thing that uses the internet**, only when you've
  added an API key and turned it on, and only for clips not found locally. It
  sends just the short clip to your chosen provider. Leave it unconfigured to
  stay fully offline.

## Download & run (no Python needed)

Grab the standalone executable for your OS from the
[**Releases**](../../releases) page and run it — it bundles everything, starts
the local server, and opens Soundmark in your browser.

| OS | File | How to run |
|----|------|-----------|
| macOS   | `Soundmark-macos`       | `chmod +x Soundmark-macos && ./Soundmark-macos` (first launch: right-click → Open to bypass Gatekeeper) |
| Windows | `Soundmark-windows.exe` | Double-click (SmartScreen → *More info* → *Run anyway*) |
| Linux   | `Soundmark-linux`       | `chmod +x Soundmark-linux && ./Soundmark-linux` |

> These are unsigned binaries, so the OS may warn on first launch — that's
> expected for indie open-source apps. The fingerprint database is stored in
> your per-user app-data folder (e.g. `~/Library/Application Support/Soundmark`).

## Run from source (one command)

```bash
cd soundmark
pip install -r requirements.txt
python run.py
```

`run.py` starts the local server and opens the app automatically.

```bash
python run.py            # open in your default browser (recommended)
python run.py --window   # native desktop window (needs: pip install pywebview)
python run.py --no-open  # just run the server; open http://127.0.0.1:5001 yourself
```

> The microphone needs a *secure context*. `127.0.0.1` qualifies, so local use
> works with no HTTPS setup. The native `--window` mode uses your OS webview; if
> mic permission is awkward there, the browser mode is the most reliable.

## Using it

**Recognise your own library (offline):**

1. Open **Library & reference songs** and upload a few full tracks
   (mp3/wav/m4a/ogg). Each is fingerprinted locally and indexed.
2. Play one of those tracks out loud on another device.
3. Tap **Listen** — Soundmark records ~6 seconds, matches it locally, and shows
   the song with a confidence score and runner-up candidates.

**Identify any song (optional, online):**

Open **Online lookup** in the app, pick a provider, add its free key, and tick
**“Search online if not in my library.”** When a clip isn't found locally,
Soundmark queries the provider and shows the result with a link.

Two free providers are supported:

| Provider | Cost | Setup | Best for |
|----------|------|-------|----------|
| **AudD** | Free tier (rate-limited) | Free token at [audd.io](https://audd.io) | Microphone clips — recommended |
| **AcoustID + MusicBrainz** | Free & open, unlimited | Free key at [acoustid.org/new-application](https://acoustid.org/new-application) **plus** `fpcalc` (`brew install chromaprint`) | Clean audio / identifying files |

> **Why two?** AudD is the easiest and handles short, noisy mic recordings well.
> AcoustID is fully free and open-source, but it fingerprints with Chromaprint —
> which is tuned to match complete recordings, so it's great for identifying
> audio *files* and less reliable for a few seconds of noisy mic audio. Pick
> AudD for the classic "what's playing?" use; pick AcoustID if you want a 100%
> free/open stack and mostly identify files.
>
> You can also set keys via the `AUDD_API_TOKEN` or `ACOUSTID_API_KEY`
> environment variables. With nothing configured, the online toggle stays off
> and Soundmark is fully offline. The local library is always checked first, so
> known songs are recognised instantly and privately even with online mode on.

## How recognition works

```
audio → spectrogram → peak constellation → (f1,f2,Δt) hashes → offset-histogram vote
```

1. **Spectrogram** — audio is downsampled to 11025 Hz and turned into a
   time/frequency magnitude map.
2. **Peak picking** — the loudest local maxima form a sparse, noise-robust
   constellation of `(frequency, time)` landmarks.
3. **Combinatorial hashing** — each anchor peak pairs with later peaks;
   `(freq1, freq2, Δtime)` is hashed and stored with its time offset.
4. **Matching** — a clip's hashes are looked up; the correct song produces many
   matches sharing one consistent time offset, spiking a histogram. That spike's
   height drives the confidence score.

## Files

| File | Purpose |
|------|---------|
| `run.py`         | One-command launcher (browser or native window) |
| `app.py`         | Flask backend: `/api/ingest`, `/api/identify`, `/api/songs` |
| `fingerprint.py` | The engine: spectrogram, peak picking, hashing, matching |
| `database.py`    | Local SQLite fingerprint store |
| `audio_io.py`    | WAV decode (stdlib only; optional ffmpeg fallback for direct API uploads) |
| `online_recognize.py` | Optional online fallback (AudD or AcoustID), stdlib-only |
| `index.html`     | Soundmark UI: mic capture, in-browser decode/WAV encode, results |
| `test_engine.py` | End-to-end test on synthetic songs (no mic needed) |
| `build.py` / `soundmark.spec` | Build a standalone executable with PyInstaller |
| `.github/workflows/build.yml` | CI: builds macOS/Windows/Linux binaries on each tag |

## Build the executable yourself

```bash
pip install -r requirements.txt pyinstaller
python build.py          # -> dist/Soundmark (or dist/Soundmark.exe on Windows)
```

An executable only runs on the OS it was built on. To publish binaries for all
three platforms automatically, push a version tag and let CI do it:

```bash
git tag v1.0.0
git push origin v1.0.0
```

The **Build executables** workflow then compiles Soundmark on macOS, Windows,
and Linux runners and attaches each binary to the GitHub Release for that tag.

## Test without a microphone

```bash
python test_engine.py
```

Builds five synthetic instrument-like songs, indexes them, then identifies
5-second snippets with noise added as loud as the music (0 dB SNR). Ends with
`ALL TESTS PASSED ✅`, plus a pure-noise control that correctly matches nothing.

## Notes & limits

- Like any fingerprinter, it recognises the *specific recording* you indexed,
  not arbitrary covers or live versions.
- Accuracy improves with a bigger local library and clips of 4+ seconds.
- The fingerprint database (`soundmark.db`) is created next to `app.py` when run
  from source, or in your per-user app-data folder when run as a packaged
  executable. Delete it to reset your library.
- Tuning knobs live at the top of `fingerprint.py` (`FAN_VALUE`,
  `AMP_PERCENTILE`, `PEAK_NEIGHBORHOOD`, `MAX_HASH_TIME_DELTA`).
