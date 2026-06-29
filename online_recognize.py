"""
Optional online recognition fallback.

When a clip isn't found in the local fingerprint library, Soundmark can ask an
online service to identify it (the only way to recognise an arbitrary song you
haven't indexed yourself). Two providers are supported:

  • AudD (https://audd.io) — free tier, simple, works on short mic clips.
    Configure an API token (or AUDD_API_TOKEN env var).

  • AcoustID + MusicBrainz (https://acoustid.org) — free & open. Needs the
    `fpcalc` tool from Chromaprint (`brew install chromaprint`) and a free
    application API key (or ACOUSTID_API_KEY env var). Works best on clean
    audio / files; less reliable than AudD for short, noisy microphone clips.

Implemented with the Python standard library only, so the base (offline) install
needs no extra packages. Nothing here runs unless online mode is enabled AND the
selected provider is configured.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid

AUDD_ENDPOINT = "https://api.audd.io/"
ACOUSTID_ENDPOINT = "https://api.acoustid.org/v2/lookup"


def _multipart(fields: dict, files: dict) -> tuple[str, bytes]:
    """Encode a multipart/form-data body. files = {name: (filename, bytes)}."""
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    for name, (filename, content) in files.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
        )
        parts.append(content)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(parts)


def recognize_audd(audio_bytes: bytes, token: str, timeout: float = 20.0) -> dict | None:
    """
    Identify a clip via AudD.

    Returns a dict {title, artist, album, link, provider} on success,
    None if the service ran but didn't recognise the clip.
    Raises RuntimeError on configuration/network/service errors.
    """
    if not token:
        raise RuntimeError("no AudD API token configured")

    boundary, body = _multipart(
        {"api_token": token, "return": "spotify,apple_music"},
        {"file": ("clip.wav", audio_bytes)},
    )
    req = urllib.request.Request(
        AUDD_ENDPOINT,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.URLError as e:
        raise RuntimeError(f"network error contacting AudD: {e.reason}")
    except (TimeoutError, OSError) as e:
        raise RuntimeError(f"could not reach AudD: {e}")
    except json.JSONDecodeError:
        raise RuntimeError("unexpected response from AudD")

    if payload.get("status") != "success":
        err = (payload.get("error") or {}).get("error_message", "online lookup failed")
        raise RuntimeError(err)

    result = payload.get("result")
    if not result:
        return None

    link = result.get("song_link")
    # Prefer a streaming link if AudD returned one.
    spotify = (result.get("spotify") or {}).get("external_urls", {}).get("spotify")
    apple = (result.get("apple_music") or {}).get("url")

    return {
        "title": result.get("title") or "Unknown title",
        "artist": result.get("artist") or "",
        "album": result.get("album") or "",
        "link": spotify or apple or link,
        "provider": "AudD",
    }


# ---- AcoustID + MusicBrainz (free & open) ----------------------------------
def fpcalc_available() -> bool:
    """True if the Chromaprint `fpcalc` binary is on PATH."""
    return shutil.which("fpcalc") is not None


def _chromaprint(audio_bytes: bytes) -> tuple[str, int]:
    """Return (fingerprint, duration_seconds) using fpcalc."""
    if not fpcalc_available():
        raise RuntimeError(
            "fpcalc (Chromaprint) is not installed. Install it with "
            "`brew install chromaprint` (macOS) or your package manager."
        )
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tf.write(audio_bytes)
            tmp_path = tf.name
        out = subprocess.run(
            ["fpcalc", "-json", tmp_path], capture_output=True, timeout=30
        )
        if out.returncode != 0:
            raise RuntimeError(
                "fpcalc failed: " + out.stderr.decode("utf-8", errors="ignore")
            )
        data = json.loads(out.stdout.decode("utf-8", errors="replace"))
        return data["fingerprint"], int(round(float(data["duration"])))
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def recognize_acoustid(audio_bytes: bytes, api_key: str, timeout: float = 20.0) -> dict | None:
    """
    Identify a clip via AcoustID, resolving metadata through MusicBrainz.

    Returns {title, artist, album, link, provider} on success, None if nothing
    matched. Raises RuntimeError on configuration/network/service errors.
    """
    if not api_key:
        raise RuntimeError("no AcoustID API key configured")

    fingerprint, duration = _chromaprint(audio_bytes)
    body = urllib.parse.urlencode({
        "client": api_key,
        "meta": "recordings+releasegroups",
        "duration": duration,
        "fingerprint": fingerprint,
    }).encode()

    req = urllib.request.Request(ACOUSTID_ENDPOINT, data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.URLError as e:
        raise RuntimeError(f"network error contacting AcoustID: {e.reason}")
    except (TimeoutError, OSError) as e:
        raise RuntimeError(f"could not reach AcoustID: {e}")
    except json.JSONDecodeError:
        raise RuntimeError("unexpected response from AcoustID")

    if payload.get("status") != "ok":
        err = (payload.get("error") or {}).get("message", "AcoustID lookup failed")
        raise RuntimeError(err)

    # results are sorted by score; pick the first with usable recording metadata.
    for result in payload.get("results", []):
        for rec in result.get("recordings", []) or []:
            title = rec.get("title")
            if not title:
                continue
            artists = rec.get("artists") or []
            artist = ", ".join(a.get("name", "") for a in artists).strip(", ")
            groups = rec.get("releasegroups") or []
            album = groups[0].get("title", "") if groups else ""
            rid = rec.get("id")
            return {
                "title": title,
                "artist": artist,
                "album": album,
                "link": f"https://musicbrainz.org/recording/{rid}" if rid else None,
                "provider": "AcoustID",
            }
    return None


# ---- dispatch --------------------------------------------------------------
def recognize(provider: str, audio_bytes: bytes, creds: dict) -> dict | None:
    """Route to the selected provider. creds = {audd_token, acoustid_key}."""
    if provider == "acoustid":
        return recognize_acoustid(audio_bytes, creds.get("acoustid_key", ""))
    return recognize_audd(audio_bytes, creds.get("audd_token", ""))
