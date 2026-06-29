"""
Soundmark — hybrid audio recognition backend.

Local-first: a clip is matched against your on-device fingerprint library
(offline, instant). If it isn't found AND online mode is enabled with an API
token, Soundmark falls back to an online service (AudD) to identify arbitrary
songs you haven't indexed.

Endpoints:
  GET  /                -> web UI
  GET  /api/songs       -> list ingested songs
  POST /api/ingest      -> add a song (multipart: file [WAV], title, artist)
  POST /api/identify    -> identify a clip (multipart: file [WAV], allow_online)
  GET  /api/config      -> online settings (provider, enabled, has_token)
  POST /api/config      -> update online settings (JSON: audd_token, online_enabled)
"""

from __future__ import annotations

import json
import os
import sys

from flask import Flask, jsonify, request, send_from_directory

import audio_io
import fingerprint as fp
import online_recognize as online
from database import FingerprintDB

# ---- paths (source vs PyInstaller-frozen) ----------------------------------
FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))


def _data_dir() -> str:
    if not FROZEN:
        return HERE
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif os.name == "nt":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    else:
        base = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
    d = os.path.join(base, "Soundmark")
    os.makedirs(d, exist_ok=True)
    return d


DB_PATH = os.path.join(_data_dir(), "soundmark.db")
CONFIG_PATH = os.path.join(_data_dir(), "soundmark_config.json")

app = Flask(__name__, static_folder=None)
db = FingerprintDB(DB_PATH)

# Scoring thresholds for declaring a confident *local* match.
MIN_ALIGNED_MATCHES = 5
MIN_CONFIDENCE_RATIO = 1.6


# ---- config helpers --------------------------------------------------------
def load_config() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_config(cfg: dict) -> None:
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def audd_token() -> str:
    return os.environ.get("AUDD_API_TOKEN") or load_config().get("audd_token", "")


def acoustid_key() -> str:
    return os.environ.get("ACOUSTID_API_KEY") or load_config().get("acoustid_key", "")


def provider() -> str:
    return load_config().get("provider", "audd")


def provider_ready(p: str | None = None) -> bool:
    """True if the (selected) provider has everything it needs to run."""
    p = p or provider()
    if p == "acoustid":
        return bool(acoustid_key()) and online.fpcalc_available()
    return bool(audd_token())


def online_enabled() -> bool:
    # Online is opt-in-by-default but only actually used when a provider is ready.
    return bool(load_config().get("online_enabled", True))


@app.after_request
def _no_store(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
def index():
    return send_from_directory(BUNDLE_DIR, "index.html")


@app.get("/api/config")
def get_config():
    return jsonify({
        "provider": provider(),
        "online_enabled": online_enabled(),
        "has_token": provider_ready(),
        "providers": {
            "audd": {
                "configured": bool(audd_token()),
                "from_env": bool(os.environ.get("AUDD_API_TOKEN")),
            },
            "acoustid": {
                "configured": bool(acoustid_key()),
                "from_env": bool(os.environ.get("ACOUSTID_API_KEY")),
                "fpcalc": online.fpcalc_available(),
            },
        },
    })


@app.post("/api/config")
def set_config():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    if "provider" in data and data["provider"] in ("audd", "acoustid"):
        cfg["provider"] = data["provider"]
    if "audd_token" in data:
        cfg["audd_token"] = (data["audd_token"] or "").strip()
    if "acoustid_key" in data:
        cfg["acoustid_key"] = (data["acoustid_key"] or "").strip()
    if "online_enabled" in data:
        cfg["online_enabled"] = bool(data["online_enabled"])
    save_config(cfg)
    return jsonify({"ok": True, "provider": provider(),
                    "has_token": provider_ready(),
                    "online_enabled": online_enabled()})


@app.get("/api/songs")
def songs():
    return jsonify(db.list_songs())


@app.post("/api/ingest")
def ingest():
    if "file" not in request.files:
        return jsonify({"error": "no file"}), 400
    f = request.files["file"]
    title = request.form.get("title") or os.path.splitext(f.filename)[0]
    artist = request.form.get("artist", "")
    try:
        samples, rate = audio_io.decode(f.read(), f.filename)
    except Exception as e:
        return jsonify({"error": f"decode failed: {e}"}), 400

    hashes = fp.fingerprint(samples, rate)
    if not hashes:
        return jsonify({"error": "no fingerprints extracted (clip too short?)"}), 400
    song_id = db.add_song(title, artist, hashes)
    return jsonify({"id": song_id, "title": title, "artist": artist,
                    "num_hashes": len(hashes)})


def _local_match(q_hashes):
    """Return (match_dict, candidates, confident) for the best local match."""
    lookup_table = db.lookup_many([h for h, _ in q_hashes])
    results = fp.match_offsets(q_hashes, lambda h: lookup_table.get(h, []))
    if not results:
        return None, [], False

    ranked = sorted(results.items(), key=lambda kv: kv[1]["aligned_matches"],
                    reverse=True)
    best_id, best = ranked[0]
    second = ranked[1][1]["aligned_matches"] if len(ranked) > 1 else 0
    confident = (
        best["aligned_matches"] >= MIN_ALIGNED_MATCHES
        and (second == 0 or best["aligned_matches"] >= second * MIN_CONFIDENCE_RATIO)
    )
    song = db.get_song(best_id)
    aligned = best["aligned_matches"]
    base = 100 * aligned / (aligned + 20)
    sep_bonus = 0 if second == 0 else min(10, (aligned / max(second, 1) - 1) * 5)
    confidence = int(min(99, round(base + sep_bonus)))

    match = {
        "id": best_id,
        "title": song["title"],
        "artist": song["artist"],
        "aligned_matches": aligned,
        "confidence": confidence,
        "confident": confident,
        "source": "local",
    }
    candidates = [
        {"title": db.get_song(sid)["title"], "aligned": r["aligned_matches"]}
        for sid, r in ranked[:5]
    ]
    return match, candidates, confident


@app.post("/api/identify")
def identify():
    if "file" not in request.files:
        return jsonify({"error": "no file"}), 400
    f = request.files["file"]
    raw = f.read()
    try:
        samples, rate = audio_io.decode(raw, f.filename)
    except Exception as e:
        return jsonify({"error": f"decode failed: {e}"}), 400

    q_hashes = fp.fingerprint(samples, rate)
    allow_online = request.form.get("allow_online") in ("1", "true", "True")
    online_info = {
        "enabled": online_enabled(),
        "provider": provider(),
        "has_token": provider_ready(),
        "attempted": False,
        "error": None,
    }

    local_match, candidates, confident = (None, [], False)
    if q_hashes:
        local_match, candidates, confident = _local_match(q_hashes)

    # 1) confident local hit wins immediately (offline path).
    if confident:
        return jsonify({"source": "local", "match": local_match,
                        "candidates": candidates,
                        "query_hashes": len(q_hashes), "online": online_info})

    # 2) fall back to the online provider if allowed & configured.
    can_online = allow_online and online_info["enabled"] and online_info["has_token"]
    if can_online:
        online_info["attempted"] = True
        try:
            res = online.recognize(
                provider(), raw,
                {"audd_token": audd_token(), "acoustid_key": acoustid_key()},
            )
        except Exception as e:
            res = None
            online_info["error"] = str(e)
        if res:
            match = {
                "title": res["title"], "artist": res["artist"],
                "album": res.get("album", ""), "link": res.get("link"),
                "provider": res.get("provider", "online"),
                "confident": True, "confidence": None, "source": "online",
            }
            return jsonify({"source": "online", "match": match, "candidates": [],
                            "query_hashes": len(q_hashes), "online": online_info})

    # 3) nothing confident. Return the best local guess (if any) for context.
    return jsonify({"source": "none", "match": local_match, "candidates": candidates,
                    "query_hashes": len(q_hashes), "online": online_info})


if __name__ == "__main__":
    print("Soundmark running at http://127.0.0.1:5001")
    app.run(host="127.0.0.1", port=5001, debug=True)
