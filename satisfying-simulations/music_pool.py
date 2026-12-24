"""Music pool for satisfying-simulations.

Keeps at most CAP (100) *stored* tracks downloaded at a time from
no-copyright sources (NCS primary, Pixabay fallback, manual
StreamBeats packs). Reuse is allowed (Adarsh, 2026-12-23): the same
track can be assigned to many videos, and assignment/rendering does
NOT consume it. Usage is accounted only on an upload receipt
(YouTube, Instagram later): ``mark_used`` increments ``upload_count``
once per uploaded video id (idempotent across platforms/retries).
Downloading beyond the cap replaces an already-uploaded track
(least recently uploaded first, then most used; never a
never-uploaded track, never one assigned to a pending video). If
all 100 stored tracks are never-uploaded, fetching stops and says
so. The dashboard Delete-used button (``delete_used()``) remains
Adarsh-only; there is deliberately no CLI subcommand for it.

Layout (relative to this file, i.e. the satisfying-simulations root)::

    music_pool.py          this module
    music_pool/ledger.json pool state (atomic writes)
    music_pool/<file>.mp3  downloaded audio
    music_pool/README.md

Override the pool directory with the ``MUSIC_POOL_DIR`` env var or the
``pool_dir`` argument everywhere (tests use a tmp dir).

Track record fields (exactly these):
    track_id, title, artist, source, source_url, credit_text, licence,
    file_path (relative to the satisfying-simulations root), sha256, bpm,
    beat_times, duration_s, status (available|assigned|used, derived:
    assigned = pending video(s), used = uploaded and none pending),
    assigned_video (legacy: first pending video or last uploaded),
    assigned_videos (pending video ids), upload_count,
    last_uploaded_at, uploaded_video_ids, downloaded_at, used_at
    (legacy alias of last_uploaded_at), genre, intensity_curve
    (per-second 0..1), onset_density_curve (peaks/sec),
    profile_version, analysis_method

NCS notes (verified 2026-12-23):
  * Track page https://ncs.io/<slug> carries schema.org JSON-LD
    (MusicRecording: name, byArtist, genre, audio.contentUrl) and a plain
    text credit block ``Song: ... / Music provided by NoCopyrightSounds /
    Free Download/Stream: https://ncs.io/<slug>``.
  * Downloads go through the site's own endpoint
    https://ncs.io/api/download/<slug> (redirects to the MP3). We do NOT
    fetch the raw audio.ncs.io contentUrl directly: the download endpoint
    enforces NCS's allowance (3 tracks/day signed out, 20/day signed in,
    per ncs.io/help), and bypassing it would break their terms. The endpoint 307s through ?guest_check=1 and sets a cookie, so
    the client keeps a cookie jar and sends the track page as Referer
    (verified working 2026-12-23). Consequence:
    a signed-out fetch of 10 will usually land ~3 and report the rest as
    partial failure; run fetch again the next day (or sign in in a browser
    profile and pass cookies -- not implemented) to top up. Pixabay fallback
    may fill some of the gap.
  * Genre listing pages https://ncs.io/free-music/<genre>/youtube exist for
    house, phonk, dubstep, trap, garage, trance (edm/electronic/dnb 404).
    Listing pages embed track JSON with slug/genre/bpm, which we also parse
    from https://ncs.io/free-music to catch Drum & Bass etc.
  * Credit is the condition of free use: credit_text must go in the video
    description (long videos) / tag @nocopyrightsounds + #ncs (Shorts/Reels).

Pixabay notes: no API key. Track pages are parsed for JSON-LD contentUrl when
reachable; pixabay.com often serves a bot wall to scripts, in which case the
fallback records an error and fetch stays partial. Licence stored is the
Pixabay Content License; credit is not required but we store one anyway.

Beat + intensity analysis: librosa if importable, else ffmpeg decode
+ onset-envelope autocorrelation implemented here (numpy if present,
pure python otherwise). The per-second intensity curve (RMS +
spectral flux + bass) drives calm->chaos segment selection in
``sse.music``; tracks downloaded before profiles existed are
re-analysed lazily on assignment/dashboard actions
(``ensure_profile``).
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import http.cookiejar
from datetime import datetime, timezone
from pathlib import Path

import file_locking

CAP = 100
DEFAULT_POOL_DIR = Path(__file__).resolve().parent / "music_pool"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 "
    "satisfying-simulations-music-pool/1.0 (personal use; credit preserved)"
)
HTTP_TIMEOUT_S = 60
RATE_LIMIT_S = 1.0  # polite: at most ~1 request/second to any source

# Wanted genre labels (lowercase substrings matched against a track's genre)
# and the NCS listing slugs that exist for them.
WANTED_GENRES = ("house", "drum & bass", "dnb", "phonk", "dubstep", "trap",
                 "garage", "trance", "edm", "electronic", "electro")
NCS_LISTING_SLUGS = ("house", "phonk", "dubstep", "trap", "garage", "trance")
NCS_RESERVED_SLUGS = {
    "about", "artists", "claims", "contact", "free-music", "get-paid",
    "help", "is-it-copyright-free", "licensing", "music-for", "playlists",
    "privacy", "submit", "usage-policy", "artist", "api", "library",
    "login", "search", "terms", "cookies", "sitemap", "robots",
}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
TRACK_FIELDS = (
    "track_id", "title", "artist", "source", "source_url", "credit_text",
    "licence", "file_path", "sha256", "bpm", "beat_times", "duration_s",
    "status", "assigned_video", "assigned_videos", "upload_count",
    "last_uploaded_at", "uploaded_video_ids", "downloaded_at",
    "used_at", "genre", "intensity_curve", "onset_density_curve",
    "profile_version", "analysis_method",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _resolve_pool_dir(pool_dir=None) -> Path:
    if pool_dir:
        return Path(pool_dir).expanduser()
    env = os.environ.get("MUSIC_POOL_DIR")
    return Path(env).expanduser() if env else DEFAULT_POOL_DIR


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._") or "track"


def _looks_like_audio(data: bytes, content_type: str = "") -> bool:
    if len(data) < 50_000:
        return False
    if content_type.startswith("audio/"):
        return True
    if data[:3] == b"ID3":  # MP3 with ID3 tag
        return True
    if len(data) > 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        return True  # MPEG frame sync
    if data[:4] in (b"RIFF", b"OggS", b"fLaC"):
        return True
    return False


# --------------------------------------------------------------------------
# HTTP (injectable for tests: http_get(url, headers, timeout)
#       -> (status:int, headers:dict lowercased keys, body:bytes))
# --------------------------------------------------------------------------

# Shared cookie jar: ncs.io/api/download/<slug> redirects through a
# ?guest_check=1 step that sets a cookie; without persisting it the download
# 403s. A browser-like session (visit track page, then download with a
# Referer) passes and still counts against the guest daily allowance.
_COOKIE_JAR = http.cookiejar.CookieJar()
_OPENER = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(_COOKIE_JAR))


def _default_http_get(url, headers, timeout):
    req = urllib.request.Request(url, headers=headers)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, exc.read()


# --------------------------------------------------------------------------
# Beat analysis
# --------------------------------------------------------------------------


PROFILE_VERSION = 2  # v2 adds bass_curve for drop detection


def _robust_norm(values):
    """Scale by the 95th percentile, clip 0..1 (zeros if degenerate)."""
    vals = [float(v) for v in values]
    if not vals:
        return []
    ordered = sorted(vals)
    p95 = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
    if p95 <= 0:
        return [0.0] * len(vals)
    return [min(1.0, max(0.0, v / p95)) for v in vals]


def _smooth3(values):
    if len(values) < 3:
        return list(values)
    out = []
    for i, v in enumerate(values):
        lo = values[i - 1] if i > 0 else v
        hi = values[i + 1] if i + 1 < len(values) else v
        out.append(0.25 * lo + 0.5 * v + 0.25 * hi)
    return out


def intensity_profile(samples, sr) -> dict:
    """Per-second intensity/onset curves from decoded mono samples.

    intensity = 0.45*RMS + 0.35*spectral-flux + 0.20*bass-energy,
    each robust-normalised (p95) per track, lightly smoothed (3 s).
    onset_density = spectral-flux peaks per second (raw count).
    Numpy path computes real flux/bass via STFT magnitudes; the
    pure-python fallback uses per-second RMS + energy increase.
    """
    try:
        n = len(samples)
    except Exception:
        return {"intensity_curve": [], "onset_density_curve": [], "bass_curve": []}
    if not n or not sr:
        return {"intensity_curve": [], "onset_density_curve": [], "bass_curve": []}
    duration = n / float(sr)
    seconds = max(1, int(math.ceil(duration)))
    try:
        import numpy as np
        x = np.asarray(samples, dtype="float64")
        frame, hop = 2048, 512
        if len(x) < frame:
            raise ValueError("too short for STFT")
        window = np.hanning(frame)
        n_frames = 1 + (len(x) - frame) // hop
        bass_bins = max(2, int(150.0 / (sr / frame)))
        flux = np.zeros(n_frames)
        bass = np.zeros(n_frames)
        rms = np.zeros(n_frames)
        prev = None
        for i in range(n_frames):
            seg = x[i * hop:i * hop + frame]
            rms[i] = float(np.sqrt(np.mean(seg * seg)))
            mag = np.abs(np.fft.rfft(seg * window))
            bass[i] = float(np.sqrt(np.mean(mag[1:bass_bins] ** 2)))
            if prev is not None:
                diff = mag - prev
                flux[i] = float(np.sum(diff[diff > 0]))
            prev = mag
        # Onset peaks: local flux maxima above the 70th percentile.
        threshold = float(np.percentile(flux, 70)) if n_frames else 0.0
        onset = [0.0] * seconds
        for i in range(1, n_frames - 1):
            if (flux[i] > threshold and flux[i] >= flux[i - 1]
                    and flux[i] >= flux[i + 1]):
                sec = int(i * hop / sr)
                if sec < seconds:
                    onset[sec] += 1.0
        def per_second(frame_values):
            totals = [0.0] * seconds
            counts = [0] * seconds
            for i, v in enumerate(frame_values):
                sec = int(i * hop / sr)
                if sec < seconds:
                    totals[sec] += float(v)
                    counts[sec] += 1
            return [totals[i] / counts[i] if counts[i] else 0.0
                    for i in range(seconds)]
        rms_s = _robust_norm(per_second(rms))
        flux_s = _robust_norm(per_second(flux))
        bass_s = _robust_norm(per_second(bass))
        intensity = [0.45 * rms_s[i] + 0.35 * flux_s[i] + 0.20 * bass_s[i]
                     for i in range(seconds)]
        intensity = _robust_norm(_smooth3(intensity))
        return {
            "intensity_curve": [round(float(v), 4) for v in intensity],
            "onset_density_curve": [round(float(v), 3) for v in onset],
            "bass_curve": [round(float(v), 4)
                           for v in _robust_norm(_smooth3(bass_s))],
        }
    except Exception:
        pass
    # Pure-python fallback: per-second RMS + energy increase.
    rms_s, prev = [], None
    flux_s = []
    for sec in range(seconds):
        seg = samples[int(sec * sr):int((sec + 1) * sr)]
        if seg:
            energy = sum(float(v) * float(v) for v in seg[::4]) / max(
                1, len(seg[::4]))
        else:
            energy = 0.0
        rms_s.append(math.sqrt(energy))
        flux_s.append(0.0 if prev is None else max(0.0, energy - prev))
        prev = energy
    rms_n, flux_n = _robust_norm(rms_s), _robust_norm(flux_s)
    intensity = _robust_norm(_smooth3(
        [0.65 * rms_n[i] + 0.35 * flux_n[i] for i in range(seconds)]))
    return {
        "intensity_curve": [round(float(v), 4) for v in intensity],
        "onset_density_curve": [0.0] * seconds,
        "bass_curve": [round(float(v), 4) for v in rms_n],
    }


def analyse_beats(path) -> dict:
    """Analyse an audio file: beats + per-second intensity profile.

    Returns {bpm, beat_times, duration_s, method, intensity_curve,
    onset_density_curve, profile_version}. bpm is a float or None;
    beat_times/intensity_curve are lists (empty on failure, method
    explains why). Never raises for a decodable file.
    """
    path = str(path)
    empty_profile = {"intensity_curve": [], "onset_density_curve": [],
                     "bass_curve": [],
                     "profile_version": PROFILE_VERSION}
    try:
        import librosa  # type: ignore
    except Exception:
        librosa = None
    if librosa is not None:
        try:
            y, sr = librosa.load(path, sr=22050, mono=True)
            duration = float(len(y) / sr) if sr else None
            tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
            bpm = float(tempo[0]) if hasattr(tempo, "__len__") else float(tempo)
            beats = [round(float(t), 3) for t in librosa.frames_to_time(beat_frames, sr=sr)]
            return {"bpm": round(bpm, 2) if bpm else None, "beat_times": beats,
                    "duration_s": round(duration, 3) if duration else None,
                    "method": "librosa",
                    **intensity_profile(y, sr),
                    "profile_version": PROFILE_VERSION}
        except Exception as exc:  # fall through to the ffmpeg path
            librosa_error = f"librosa failed: {exc}"
        else:
            librosa_error = ""
    else:
        librosa_error = "librosa not installed"

    samples, sr = _decode_mono(path)
    if samples is None:
        return {"bpm": None, "beat_times": [], "duration_s": None,
                "method": f"unavailable ({librosa_error}; ffmpeg decode failed)",
                **empty_profile}
    duration = len(samples) / sr
    envelope, hop_s = _onset_envelope(samples, sr)
    bpm, beats = _tempo_and_beats(envelope, hop_s)
    return {"bpm": bpm, "beat_times": beats,
            "duration_s": round(duration, 3),
            "method": f"ffmpeg+onset-autocorrelation ({librosa_error})",
            **intensity_profile(samples, sr),
            "profile_version": PROFILE_VERSION}

def _decode_mono(path, sr=22050):
    """Decode any audio file to mono float samples in [-1, 1] via ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None, sr
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-y", "-i", path, "-ac", "1",
             "-ar", str(sr), "-sample_fmt", "s16", tmp_path],
            capture_output=True, timeout=300)
        if proc.returncode != 0:
            return None, sr
        import wave
        with wave.open(tmp_path, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            sr = wf.getframerate()
        try:
            import numpy as np
            samples = np.frombuffer(frames, dtype="<i2").astype("float32") / 32768.0
            return samples, sr
        except Exception:
            import array
            ints = array.array("h")
            ints.frombytes(frames[: len(frames) - (len(frames) % 2)])
            if sys.byteorder == "big":
                ints.byteswap()
            return [v / 32768.0 for v in ints], sr
    except Exception:
        return None, sr
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _onset_envelope(samples, sr, frame=2048, hop=512):
    """Spectral-flux onset envelope; returns (envelope list, hop_seconds)."""
    hop_s = hop / sr
    try:
        import numpy as np
        x = np.asarray(samples, dtype="float64")
        if len(x) < frame:
            return [], hop_s
        window = np.hanning(frame)
        n_frames = 1 + (len(x) - frame) // hop
        prev = None
        env = np.zeros(n_frames)
        for i in range(n_frames):
            mag = np.abs(np.fft.rfft(x[i * hop:i * hop + frame] * window))
            if prev is not None:
                diff = mag - prev
                env[i] = float(np.sum(diff[diff > 0]))
            prev = mag
        return env.tolist(), hop_s
    except Exception:
        pass
    # Pure-python fallback: frame-energy increase (cruder, still usable).
    env, prev = [], None
    n = len(samples)
    for start in range(0, max(0, n - frame), hop):
        energy = 0.0
        for v in samples[start:start + frame:4]:  # stride for speed
            energy += v * v
        env.append(0.0 if prev is None else max(0.0, energy - prev))
        prev = energy
    return env, hop_s


def _tempo_and_beats(env, hop_s, min_bpm=50.0, max_bpm=200.0):
    """Autocorrelation tempo + phase-aligned beat grid, peak-snapped."""
    if len(env) < 64 or max(env) <= 0:
        return None, []
    mean = sum(env) / len(env)
    e = [v - mean for v in env]
    min_lag = max(1, int(60.0 / max_bpm / hop_s))
    max_lag = min(len(e) // 2, int(60.0 / min_bpm / hop_s))
    if max_lag <= min_lag:
        return None, []
    best_lag, best_score = None, -1e18
    for lag in range(min_lag, max_lag + 1):
        acc = 0.0
        for i in range(len(e) - lag):
            acc += e[i] * e[i + lag]
        acc /= (len(e) - lag)
        bpm = 60.0 / (lag * hop_s)
        # Mild prior favouring 90-160 BPM (halving/doubling guard).
        prior = math.exp(-0.5 * ((math.log2(bpm / 125.0)) / 0.9) ** 2)
        score = acc * (0.35 + 0.65 * prior)
        if score > best_score:
            best_lag, best_score = lag, score
    if best_lag is None:
        return None, []
    period_s = best_lag * hop_s
    bpm = round(60.0 / period_s, 2)
    # Phase: offset (in frames) whose impulse train captures most onset mass.
    best_off, best_mass = 0, -1.0
    for off in range(best_lag):
        mass = sum(env[i] for i in range(off, len(env), best_lag))
        if mass > best_mass:
            best_off, best_mass = off, mass
    beats = []
    idx = best_off
    search = max(1, best_lag // 4)
    while idx < len(env):
        lo, hi = max(0, idx - search), min(len(env), idx + search + 1)
        peak = max(range(lo, hi), key=lambda i: env[i])
        t = round(peak * hop_s, 3)
        if not beats or t - beats[-1] > 0.5 * period_s:
            beats.append(t)
        idx += best_lag
    return bpm, beats


# --------------------------------------------------------------------------
# Source page parsing (pure functions; unit-tested with fake HTML)
# --------------------------------------------------------------------------

def _json_ld_blocks(page_html: str):
    blocks = []
    for m in re.finditer(
            r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
            page_html, re.S | re.I):
        try:
            blocks.append(json.loads(html_lib.unescape(m.group(1))))
        except Exception:
            continue
    return blocks


def parse_ncs_track_page(page_html: str, slug: str) -> dict:
    """Extract title/artist/genre/credit/bpm_hint/download_url from ncs.io/<slug>."""
    info = {"slug": slug, "title": None, "artist": None, "genre": None,
            "credit_text": None, "bpm_hint": None, "content_url": None,
            "download_url": f"https://ncs.io/api/download/{slug}",
            "source_url": f"https://ncs.io/{slug}"}
    for block in _json_ld_blocks(page_html):
        graph = block.get("@graph", [block]) if isinstance(block, dict) else []
        for node in graph:
            if not isinstance(node, dict) or node.get("@type") != "MusicRecording":
                continue
            if node.get("url", "").rstrip("/").endswith("#instrumental"):
                continue
            info["title"] = node.get("name") or info["title"]
            artists = node.get("byArtist") or []
            names = [a.get("name") for a in artists if isinstance(a, dict) and a.get("name")]
            if names:
                info["artist"] = ", ".join(names)
            info["genre"] = node.get("genre") or info["genre"]
            audio = node.get("audio") or {}
            if isinstance(audio, dict):
                info["content_url"] = audio.get("contentUrl") or info["content_url"]
            desc = node.get("description") or ""
            m = re.search(r"(\d+(?:\.\d+)?)\s*BPM", desc)
            if m:
                info["bpm_hint"] = float(m.group(1))
    m = re.search(
        r"Song:\s*.+?\nMusic provided by NoCopyrightSounds\n"
        r"Free Download/Stream:\s*https://ncs\.io/[A-Za-z0-9_-]+", page_html)
    if m:
        info["credit_text"] = html_lib.unescape(m.group(0)).strip()
    if info["bpm_hint"] is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*BPM", page_html)
        if m:
            info["bpm_hint"] = float(m.group(1))
    if not info["credit_text"] and info["title"]:
        artist = info["artist"] or "Unknown artist"
        info["credit_text"] = (
            f"Song: {artist} - {info['title']} [NCS Release]\n"
            f"Music provided by NoCopyrightSounds\n"
            f"Free Download/Stream: https://ncs.io/{slug}")
    return info


def parse_ncs_listing(page_html: str):
    """Return [{slug, genre, bpm_hint, title, artist}] from a listing page.

    Primary: embedded track JSON objects (slug + g=genre + b=bpm).
    Fallback: plain href="/<slug>" links with unknown genre.
    """
    found, seen = [], set()
    text = page_html.replace('\\"', '"').replace("\\u0026", "&")
    # Track objects contain nested artistLinks, so scan a window after each
    # slug (up to the next slug) for the g=genre / b=bpm fields.
    slug_matches = list(re.finditer(r'"slug":"([A-Za-z0-9_-]+)"', text))
    for i, m in enumerate(slug_matches):
        slug = m.group(1)
        if slug in seen or slug.lower() in NCS_RESERVED_SLUGS:
            continue
        end = slug_matches[i + 1].start() if i + 1 < len(slug_matches) else len(text)
        window = text[m.end():min(end, m.end() + 1600)]
        # Genre listings use genre/bpm; the mixed free-music page uses g/b.
        g = re.search(r'"(?:genre|g)":"([^"]*)"', window)
        b = re.search(r'"(?:bpm|b)":(\d+)', window)
        if not g:
            continue
        title = re.search(r'"title":"([^"]*)"', window)
        artist = re.search(r'"artist":"([^"]*)"', window)
        seen.add(slug)
        found.append({"slug": slug, "genre": g.group(1),
                      "bpm_hint": float(b.group(1)) if b else None,
                      "title": title.group(1) if title else None,
                      "artist": artist.group(1) if artist else None})
    if found:
        return found
    for m in re.finditer(r'href="/([A-Za-z0-9_-]+)"', page_html):
        slug = m.group(1)
        if slug in seen or slug.lower() in NCS_RESERVED_SLUGS:
            continue
        seen.add(slug)
        found.append({"slug": slug, "genre": None, "bpm_hint": None,
                      "title": None, "artist": None})
    return found


def parse_pixabay_track_page(page_html: str, url: str) -> dict:
    """Extract title/artist/content_url from a Pixabay music track page."""
    info = {"title": None, "artist": None, "genre": None,
            "content_url": None, "source_url": url}
    for block in _json_ld_blocks(page_html):
        nodes = block.get("@graph", [block]) if isinstance(block, dict) else []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("@type") in ("MusicRecording", "AudioObject", "MusicComposition"):
                info["title"] = node.get("name") or info["title"]
                author = node.get("author") or node.get("byArtist") or {}
                if isinstance(author, dict):
                    info["artist"] = author.get("name") or info["artist"]
                audio = node.get("audio") or node
                if isinstance(audio, dict):
                    info["content_url"] = audio.get("contentUrl") or info["content_url"]
                info["genre"] = node.get("genre") or info["genre"]
    if not info["content_url"]:
        m = re.search(r'"contentUrl"\s*:\s*"(https://[^"]+\.(?:mp3|m4a|ogg)[^"]*)"',
                      page_html)
        if m:
            info["content_url"] = m.group(1).replace("\\/", "/")
    return info


def _genre_wanted(genre, wanted=WANTED_GENRES) -> bool:
    if not genre:
        return True  # unknown genre from a genre listing page: keep
    g = genre.lower()
    return any(w in g for w in wanted)


# --------------------------------------------------------------------------
# Pool
# --------------------------------------------------------------------------

def _ledger_locked(fn):
    """Serialize ledger read-modify-write across processes.

    Parallel renders/uploads assign/mark-used while a fetch runs;
    without this, two processes load the same ledger and the later
    save silently drops the other's track/status change.
    """
    import functools

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with file_locking.locked(self.ledger_path):
            return fn(self, *args, **kwargs)
    return wrapper


def _normalise_track(track: dict) -> dict:
    """Fill reuse/upload/profile fields; migrate legacy ledgers.

    Legacy status=assigned + assigned_video -> pending assignment,
    upload_count 0. Legacy status=used -> upload_count 1,
    uploaded_video_ids=[assigned_video], last_uploaded_at=used_at.
    Status is then re-derived; assigned_video mirrors the first
    pending video, else the last uploaded video, else None.
    """
    track.setdefault("assigned_videos", [])
    track.setdefault("uploaded_video_ids", [])
    track.setdefault("upload_count", None)
    track.setdefault("last_uploaded_at", None)
    track.setdefault("intensity_curve", [])
    track.setdefault("onset_density_curve", [])
    track.setdefault("bass_curve", [])
    track.setdefault("profile_version", None)
    track.setdefault("analysis_method", None)
    if not isinstance(track["assigned_videos"], list):
        track["assigned_videos"] = []
    if not isinstance(track["uploaded_video_ids"], list):
        track["uploaded_video_ids"] = []
    legacy_video = track.get("assigned_video")
    if track.get("status") == "assigned" and legacy_video \
            and legacy_video not in track["assigned_videos"] \
            and legacy_video not in track["uploaded_video_ids"]:
        track["assigned_videos"].append(legacy_video)
    if track["upload_count"] is None:
        if track.get("status") == "used":
            track["upload_count"] = 1
            if legacy_video and legacy_video not in track["uploaded_video_ids"]:
                track["uploaded_video_ids"].append(legacy_video)
            track["last_uploaded_at"] = track.get("used_at")
        else:
            track["upload_count"] = len(track["uploaded_video_ids"])
    track["upload_count"] = int(track["upload_count"])
    if track["last_uploaded_at"] is None and track.get("used_at"):
        track["last_uploaded_at"] = track["used_at"]
    track["used_at"] = track["last_uploaded_at"]
    _derive_status(track)
    return track


def _derive_status(track: dict) -> None:
    pending = track.get("assigned_videos") or []
    uploaded = track.get("uploaded_video_ids") or []
    if pending:
        track["status"] = "assigned"
        track["assigned_video"] = pending[0]
    elif int(track.get("upload_count") or 0) > 0:
        track["status"] = "used"
        track["assigned_video"] = uploaded[-1] if uploaded else None
    else:
        track["status"] = "available"
        track["assigned_video"] = None


def _replaceable(track: dict) -> bool:
    """Auto-replaceable beyond cap: uploaded before, not pending."""
    return (int(track.get("upload_count") or 0) > 0
            and not (track.get("assigned_videos") or []))


def _replacement_order(track: dict):
    """Least recently uploaded first, then most used first."""
    return (str(track.get("last_uploaded_at") or ""),
            -int(track.get("upload_count") or 0),
            str(track.get("track_id") or ""))


class MusicPool:
    """Cap-100 stored pool, reuse allowed. Mutations persist atomically."""

    def __init__(self, pool_dir=None, cap=CAP, http_get=None, analyse_fn=None,
                 sleep_fn=time.sleep, rate_limit_s=RATE_LIMIT_S):
        self.pool_dir = _resolve_pool_dir(pool_dir)
        self.ledger_path = self.pool_dir / "ledger.json"
        self.cap = int(cap)
        self.http_get = http_get or _default_http_get
        self.analyse_fn = analyse_fn or analyse_beats
        self.sleep_fn = sleep_fn
        self.rate_limit_s = rate_limit_s
        self._last_request_at = 0.0

    # -- ledger ------------------------------------------------------------
    def load(self) -> dict:
        if not self.ledger_path.exists():
            return {"version": 1, "cap": self.cap, "tracks": [],
                    "deleted_history": [], "fetch_log": []}
        with open(self.ledger_path, "r", encoding="utf-8") as fh:
            ledger = json.load(fh)
        ledger.setdefault("version", 1)
        ledger["cap"] = self.cap  # cap raised 10 -> 100 (2026-12-23)
        ledger.setdefault("tracks", [])
        ledger.setdefault("deleted_history", [])
        ledger.setdefault("fetch_log", [])
        for track in ledger["tracks"]:
            _normalise_track(track)
        return ledger

    def save(self, ledger: dict) -> None:
        with file_locking.locked(self.ledger_path):
            self._save_locked(ledger)

    def _save_locked(self, ledger: dict) -> None:
        self.pool_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.pool_dir), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(ledger, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp, self.ledger_path)  # atomic on same filesystem
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def stored_count(self, ledger=None) -> int:
        ledger = ledger if ledger is not None else self.load()
        return len(ledger["tracks"])

    def active_count(self, ledger=None) -> int:
        """Legacy name: tracks counting toward the storage cap.

        Since reuse (2026-12-23) every stored track counts toward
        the cap of 100, uploaded or not; assignment consumes nothing.
        """
        return self.stored_count(ledger)

    def replaceable_count(self, ledger=None) -> int:
        ledger = ledger if ledger is not None else self.load()
        return sum(1 for t in ledger["tracks"] if _replaceable(t))

    def slots_free(self, ledger=None) -> int:
        """Downloads possible now: free slots + replaceable used."""
        ledger = ledger if ledger is not None else self.load()
        return (max(0, self.cap - len(ledger["tracks"]))
                + self.replaceable_count(ledger))

    def pool_status(self) -> dict:
        ledger = self.load()
        counts = {"available": 0, "assigned": 0, "used": 0}
        for t in ledger["tracks"]:
            if t.get("status") in counts:
                counts[t["status"]] += 1
        stored = len(ledger["tracks"])
        used_on_upload = sum(
            1 for t in ledger["tracks"]
            if int(t.get("upload_count") or 0) > 0)
        return {
            "pool_dir": str(self.pool_dir), "cap": self.cap,
            "stored_count": stored,
            "active_count": stored,
            "slots_free": self.slots_free(ledger),
            "free_slots": max(0, self.cap - stored),
            "replaceable_count": self.replaceable_count(ledger),
            "counts": counts, "total_tracks": stored,
            "used_on_upload": used_on_upload,
            "never_uploaded": stored - used_on_upload,
            "total_uploads": sum(
                int(t.get("upload_count") or 0)
                for t in ledger["tracks"]),
            "tracks": ledger["tracks"],
        }

    # -- HTTP with polite rate limit ---------------------------------------
    def _get(self, url, referer=None):
        wait = self.rate_limit_s - (time.monotonic() - self._last_request_at)
        if wait > 0 and self._last_request_at:
            self.sleep_fn(wait)
        self._last_request_at = time.monotonic()
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if referer:
            headers["Referer"] = referer
        return self.http_get(url, headers, HTTP_TIMEOUT_S)

    # -- fetch --------------------------------------------------------------
    @_ledger_locked
    def fetch_tracks(self, n=10, seed=None, genres=None,
                     sources=("ncs", "pixabay")) -> dict:
        """Download up to n new tracks in one batch, cap 100 stored.

        Batches respect the source allowance (NCS 3/day signed out,
        20/day signed in): callers fetch ~10 at a time toward 100.
        Beyond the cap, an already-uploaded track is replaced (see
        module docstring); never-uploaded tracks are never replaced,
        so a full pool of never-uploaded tracks refuses cleanly.
        Partial success is normal. Returns {requested, seed,
        fetched, replaced:[track_id], errors, skipped, stored_count,
        active_count, slots_free, cap, refused}. The seed is recorded
        in the ledger fetch_log so a selection is reproducible.
        """
        ledger = self.load()
        slots = self.slots_free(ledger)
        if seed is None:
            seed = random.SystemRandom().randrange(2 ** 31)
        self._last_replaced = []
        result = {"requested": int(n), "seed": seed, "fetched": [],
                  "replaced": [], "errors": [], "skipped": 0,
                  "cap": self.cap, "stored_count": len(ledger["tracks"]),
                  "active_count": len(ledger["tracks"]),
                  "slots_free": slots, "refused": False}
        if slots <= 0:
            result["refused"] = True
            result["errors"].append(
                f"pool full: {len(ledger['tracks'])} stored of cap "
                f"{self.cap}, all never-uploaded (or assigned to a "
                "pending video), so nothing may be replaced; upload "
                "videos using these songs first (nothing downloaded)")
            self._log_fetch(ledger, result)
            return result
        want = min(int(n), slots)
        rng = random.Random(seed)
        known_ids = {t["track_id"] for t in ledger["tracks"]} | {
            d["track_id"] for d in ledger["deleted_history"]}
        known_sha = {t["sha256"] for t in ledger["tracks"] if t.get("sha256")} | {
            d["sha256"] for d in ledger["deleted_history"] if d.get("sha256")}

        if "ncs" in sources and len(result["fetched"]) < want:
            self._fetch_ncs(ledger, want, rng, genres, known_ids, known_sha, result)
        if "pixabay" in sources and len(result["fetched"]) < want:
            self._fetch_pixabay(ledger, want, rng, genres, known_ids, known_sha, result)

        result["stored_count"] = len(ledger["tracks"])
        result["active_count"] = len(ledger["tracks"])
        result["slots_free"] = self.slots_free(ledger)
        result["replaced"] = list(getattr(self, "_last_replaced", []))
        self._log_fetch(ledger, result)
        self.save(ledger)
        return result

    def _log_fetch(self, ledger, result):
        ledger["fetch_log"].append({
            "at": _now_iso(), "seed": result["seed"],
            "requested": result["requested"],
            "fetched_track_ids": [t["track_id"] for t in result["fetched"]],
            "replaced_track_ids": list(result.get("replaced") or []),
            "errors": result["errors"][:20],
        })
        ledger["fetch_log"] = ledger["fetch_log"][-100:]
        self.save(ledger)

    def _replace_one_used(self, ledger) -> dict | None:
        """Replace one uploaded, non-pending track to make room.

        Explicit Adarsh rule (2026-12-23): only beyond the cap, only
        upload_count > 0, least recently uploaded / most used first.
        The file is removed and a tombstone kept so the same song is
        never re-downloaded. Returns the replaced track or None.
        """
        victims = [t for t in ledger["tracks"] if _replaceable(t)]
        if not victims:
            return None
        victim = sorted(victims, key=_replacement_order)[0]
        if victim.get("file_path"):
            path = self.pool_dir.parent / victim["file_path"]
            if not path.exists():
                path = self.pool_dir / Path(victim["file_path"]).name
            if path.exists():
                path.unlink()
        ledger["tracks"] = [t for t in ledger["tracks"]
                            if t["track_id"] != victim["track_id"]]
        ledger["deleted_history"].append({
            "track_id": victim["track_id"], "sha256": victim.get("sha256"),
            "deleted_at": _now_iso(), "reason": "replaced_beyond_cap",
            "upload_count": int(victim.get("upload_count") or 0),
            "last_uploaded_at": victim.get("last_uploaded_at")})
        if not hasattr(self, "_last_replaced"):
            self._last_replaced = []
        self._last_replaced.append(victim["track_id"])
        return victim

    def _store_track(self, ledger, meta, data: bytes, ext=".mp3"):
        """Write audio, analyse, append track, save. Returns track.

        At the storage cap, one already-uploaded track is replaced
        after the new file is safely written and analysed; if no
        track may be replaced this raises before writing anything.
        """
        if len(ledger["tracks"]) >= self.cap and not any(
                _replaceable(t) for t in ledger["tracks"]):
            raise ValueError(
                f"pool full at cap {self.cap} with no uploaded track "
                "available to replace; nothing stored")
        self.pool_dir.mkdir(parents=True, exist_ok=True)
        filename = _safe_name(meta["track_id"].replace(":", "_")) + ext
        dest = self.pool_dir / filename
        if dest.exists():  # never overwrite an existing pool file
            stem, i = dest.stem, 2
            while dest.exists():
                dest = self.pool_dir / f"{stem}_{i}{ext}"
                i += 1
        dest.write_bytes(data)
        analysis = {}
        try:
            analysis = self.analyse_fn(str(dest)) or {}
        except Exception:
            analysis = {}
        bpm = analysis.get("bpm") or meta.get("bpm_hint")
        track = {
            "track_id": meta["track_id"],
            "title": meta.get("title") or meta["track_id"],
            "artist": meta.get("artist") or "Unknown artist",
            "source": meta["source"],
            "source_url": meta.get("source_url"),
            "credit_text": meta.get("credit_text") or "",
            "licence": meta["licence"],
            "file_path": f"{self.pool_dir.name}/{dest.name}",
            "sha256": _sha256_bytes(data),
            "bpm": round(float(bpm), 2) if bpm else None,
            "beat_times": [round(float(t), 3) for t in analysis.get("beat_times", [])],
            "duration_s": analysis.get("duration_s"),
            "status": "available",
            "assigned_video": None,
            "assigned_videos": [],
            "upload_count": 0,
            "last_uploaded_at": None,
            "uploaded_video_ids": [],
            "downloaded_at": _now_iso(),
            "used_at": None,
            "genre": meta.get("genre"),
            "intensity_curve": [round(float(v), 4) for v in
                                analysis.get("intensity_curve", [])],
            "onset_density_curve": [round(float(v), 3) for v in
                                    analysis.get("onset_density_curve", [])],
            "bass_curve": [round(float(v), 4) for v in
                           analysis.get("bass_curve", [])],
            "profile_version": analysis.get("profile_version"),
            "analysis_method": analysis.get("method"),
        }
        if len(ledger["tracks"]) >= self.cap:
            self._replace_one_used(ledger)
        ledger["tracks"].append(track)
        self.save(ledger)
        return track

    def _fetch_ncs(self, ledger, want, rng, genres, known_ids, known_sha, result):
        wanted = tuple(g.lower() for g in genres) if genres else WANTED_GENRES
        listings = [g for g in NCS_LISTING_SLUGS
                    if not genres or g in wanted] or list(NCS_LISTING_SLUGS)
        rng.shuffle(listings)
        candidates, seen = [], set()
        # Genre listings first, then the mixed free-music page (catches DnB).
        urls = [f"https://ncs.io/free-music/{g}/youtube" for g in listings]
        urls.append("https://ncs.io/free-music")
        for url in urls:
            if len(candidates) >= max(60, want * 8):
                break
            try:
                status, _h, body = self._get(url)
            except Exception as exc:
                result["errors"].append(f"ncs listing {url}: {exc}")
                continue
            if status != 200:
                result["errors"].append(f"ncs listing {url}: HTTP {status}")
                continue
            for cand in parse_ncs_listing(body.decode("utf-8", "replace")):
                if cand["slug"] in seen:
                    continue
                if not _genre_wanted(cand.get("genre"), wanted):
                    continue
                seen.add(cand["slug"])
                candidates.append(cand)
        rng.shuffle(candidates)

        attempts = 0
        max_attempts = want * 4 + 10
        for cand in candidates:
            if len(result["fetched"]) >= want or attempts >= max_attempts:
                break
            slug = cand["slug"]
            track_id = f"ncs:{slug}"
            if track_id in known_ids:
                result["skipped"] += 1
                continue
            attempts += 1
            try:
                status, _h, body = self._get(f"https://ncs.io/{slug}")
                if status != 200:
                    result["errors"].append(f"ncs track {slug}: HTTP {status}")
                    continue
                info = parse_ncs_track_page(body.decode("utf-8", "replace"), slug)
                if info["genre"] and not _genre_wanted(info["genre"], wanted):
                    result["skipped"] += 1
                    continue
                status, headers, data = self._get(info["download_url"],
                                                  referer=info["source_url"])
                # NCS serves the full file as 206 (Content-Range 0-end/total).
                if status not in (200, 206) or not _looks_like_audio(
                        data, headers.get("content-type", "")):
                    result["errors"].append(
                        f"ncs download {slug}: HTTP {status}, "
                        f"{len(data)} bytes, content-type "
                        f"{headers.get('content-type', '?')} "
                        "(daily allowance may be exhausted: 3/day signed out, "
                        "20/day signed in)")
                    continue
            except Exception as exc:
                result["errors"].append(f"ncs {slug}: {exc}")
                continue
            sha = _sha256_bytes(data)
            if sha in known_sha:
                result["skipped"] += 1
                continue
            meta = {
                "track_id": track_id, "title": info["title"],
                "artist": info["artist"], "source": "ncs",
                "source_url": info["source_url"],
                "credit_text": info["credit_text"],
                "licence": "NCS free use with credit (ncs.io/usage-policy)",
                "genre": info["genre"] or cand.get("genre"),
                "bpm_hint": info["bpm_hint"] or cand.get("bpm_hint"),
            }
            track = self._store_track(ledger, meta, data, ".mp3")
            known_ids.add(track_id)
            known_sha.add(sha)
            result["fetched"].append(track)

    def _fetch_pixabay(self, ledger, want, rng, genres, known_ids, known_sha, result):
        # Best-effort, no API key: search page -> track pages -> JSON-LD
        # contentUrl. Pixabay frequently bot-walls scripts; errors are
        # recorded and fetch remains partial rather than failing hard.
        query = (genres[0] if genres else "electronic").lower().replace(" ", "%20")
        search_url = f"https://pixabay.com/music/search/{query}/"
        try:
            status, _h, body = self._get(search_url)
        except Exception as exc:
            result["errors"].append(f"pixabay search: {exc}")
            return
        if status != 200:
            result["errors"].append(
                f"pixabay search: HTTP {status} (bot wall without API key; "
                "fallback unavailable this run)")
            return
        page = body.decode("utf-8", "replace")
        track_urls = []
        for m in re.finditer(r'href="(/music/[a-z0-9][^"]*?-\d+/)"', page):
            url = "https://pixabay.com" + m.group(1)
            if url not in track_urls:
                track_urls.append(url)
        rng.shuffle(track_urls)
        for url in track_urls:
            if len(result["fetched"]) >= want:
                break
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            track_id = f"pixabay:{slug}"
            if track_id in known_ids:
                result["skipped"] += 1
                continue
            try:
                status, _h, body = self._get(url)
                if status != 200:
                    result["errors"].append(f"pixabay track {slug}: HTTP {status}")
                    continue
                info = parse_pixabay_track_page(body.decode("utf-8", "replace"), url)
                if not info["content_url"]:
                    result["errors"].append(
                        f"pixabay track {slug}: no JSON-LD contentUrl")
                    continue
                status, headers, data = self._get(info["content_url"], referer=url)
                if status not in (200, 206) or not _looks_like_audio(
                        data, headers.get("content-type", "")):
                    result["errors"].append(
                        f"pixabay download {slug}: HTTP {status}, {len(data)} bytes")
                    continue
            except Exception as exc:
                result["errors"].append(f"pixabay {slug}: {exc}")
                continue
            sha = _sha256_bytes(data)
            if sha in known_sha:
                result["skipped"] += 1
                continue
            artist = info["artist"] or "Unknown artist"
            title = info["title"] or slug
            meta = {
                "track_id": track_id, "title": title, "artist": artist,
                "source": "pixabay", "source_url": url,
                "credit_text": f"Music by {artist} from Pixabay\n{url}",
                "licence": "Pixabay Content License (pixabay.com/service/license-summary)",
                "genre": info["genre"], "bpm_hint": None,
            }
            ext = ".mp3" if ".mp3" in info["content_url"] else ".m4a"
            track = self._store_track(ledger, meta, data, ext)
            known_ids.add(track_id)
            known_sha.add(sha)
            result["fetched"].append(track)

    # -- assignment lifecycle (reuse allowed; usage only on upload) -----
    def _find_assigned(self, ledger, video_id):
        for t in ledger["tracks"]:
            if video_id in (t.get("assigned_videos") or []):
                return t
        return None

    def _find_uploaded(self, ledger, video_id):
        for t in ledger["tracks"]:
            if video_id in (t.get("uploaded_video_ids") or []):
                return t
        return None

    def get_track(self, track_id):
        ledger = self.load()
        return next((t for t in ledger["tracks"]
                     if t["track_id"] == track_id), None)

    @staticmethod
    def _pick(candidates, rng):
        """Random among the least-uploaded, least-pending tier.

        Spreads reuse across the pool (and across one batch, since a
        just-assigned track gains a pending video) while still
        allowing the same track again when it is the only option.
        """
        if not candidates:
            return None
        def tier(t):
            return (int(t.get("upload_count") or 0),
                    len(t.get("assigned_videos") or []))
        best = min(tier(t) for t in candidates)
        return rng.choice([t for t in candidates if tier(t) == best])

    @_ledger_locked
    def assign_random(self, video_id, seed=None):
        """Assign a stored track to video_id. Reuse is allowed.

        Assignment does NOT consume the track or count as usage:
        upload_count only moves on an upload receipt (mark_used).
        The same track may serve many videos; selection prefers the
        least-uploaded / least-pending tier, random within it.
        Idempotent per video. None only when the pool is empty.
        """
        ledger = self.load()
        existing = self._find_assigned(ledger, video_id)
        if existing:
            return existing
        if not ledger["tracks"]:
            return None
        rng = random.Random(seed) if seed is not None else random.SystemRandom()
        track = self._pick(ledger["tracks"], rng)
        track["assigned_videos"].append(video_id)
        _derive_status(track)
        self.save(ledger)
        return track

    @_ledger_locked
    def release(self, video_id):
        """Drop video_id's pending assignment (reject/delete/off).

        Upload history is never touched: releasing an uploaded
        video does not un-count its upload. Returns track|None.
        """
        ledger = self.load()
        track = self._find_assigned(ledger, video_id)
        if not track:
            return None
        track["assigned_videos"] = [
            v for v in track["assigned_videos"] if v != video_id]
        _derive_status(track)
        self.save(ledger)
        return track

    @_ledger_locked
    def mark_used(self, video_id, track_id=None):
        """Record an upload receipt for video_id (usage accounting).

        Increments upload_count once per video id, however many
        platforms/retries report it; sets last_uploaded_at and
        clears the pending assignment. Creating/rendering a video
        never calls this. ``track_id`` (from the spec/registry)
        finds the track even if the pending assignment was released.
        Returns track|None.
        """
        ledger = self.load()
        track = self._find_uploaded(ledger, video_id)
        if track is not None:
            return track  # already counted: idempotent
        track = self._find_assigned(ledger, video_id)
        if track is None and track_id:
            track = next((t for t in ledger["tracks"]
                          if t["track_id"] == track_id), None)
        if track is None:
            return None
        track["uploaded_video_ids"].append(video_id)
        track["upload_count"] = int(track.get("upload_count") or 0) + 1
        track["last_uploaded_at"] = _now_iso()
        track["used_at"] = track["last_uploaded_at"]
        track["assigned_videos"] = [
            v for v in (track.get("assigned_videos") or [])
            if v != video_id]
        _derive_status(track)
        self.save(ledger)
        return track

    @_ledger_locked
    def reroll(self, video_id, seed=None):
        """Swap video_id's pending track for a different stored one.

        Uploaded tracks are eligible again (reuse). If no alternative
        exists the current track is kept. No pending assignment yet
        means this is just assign_random.
        """
        ledger = self.load()
        current = self._find_assigned(ledger, video_id)
        if current is None:
            return self.assign_random(video_id, seed=seed)
        alternatives = [t for t in ledger["tracks"]
                        if t["track_id"] != current["track_id"]]
        if not alternatives:
            return current
        rng = random.Random(seed) if seed is not None else random.SystemRandom()
        new = self._pick(alternatives, rng)
        current["assigned_videos"] = [
            v for v in current["assigned_videos"] if v != video_id]
        _derive_status(current)
        new["assigned_videos"].append(video_id)
        _derive_status(new)
        self.save(ledger)
        return new

    def ensure_profile(self, track_id, force=False):
        """Lazily (re-)analyse a track missing its intensity profile.

        Called on assignment/dashboard actions for tracks downloaded
        before profiles existed. Analysis runs outside the ledger
        lock; only the ledger update is locked. Existing bpm/beats
        are preserved (specs already carry them); missing ones are
        filled. Returns the track, or None for an unknown id. A
        failed analysis records profile_version + method with an
        empty curve so it is not retried on every call (force=True
        retries, e.g. re-roll segment).
        """
        ledger = self.load()
        track = next((t for t in ledger["tracks"]
                      if t["track_id"] == track_id), None)
        if track is None:
            return None
        if (track.get("intensity_curve") and track.get("bass_curve")
                and not force):
            return track
        if (not force and track.get("profile_version") is not None
                and int(track.get("profile_version") or 0) >= PROFILE_VERSION
                and not track.get("intensity_curve")):
            return track  # already attempted; do not loop
        filename = Path(str(track.get("file_path") or "")).name
        path = self.pool_dir / filename if filename else None
        if path is None or not path.is_file():
            return track
        try:
            analysis = self.analyse_fn(str(path)) or {}
        except Exception as exc:
            analysis = {"method": f"profile analysis failed: {exc}"}
        with file_locking.locked(self.ledger_path):
            ledger = self.load()
            track = next((t for t in ledger["tracks"]
                          if t["track_id"] == track_id), None)
            if track is None:
                return None
            if analysis.get("intensity_curve"):
                track["intensity_curve"] = [
                    round(float(v), 4)
                    for v in analysis["intensity_curve"]]
                track["onset_density_curve"] = [
                    round(float(v), 3)
                    for v in analysis.get("onset_density_curve", [])]
                track["bass_curve"] = [
                    round(float(v), 4)
                    for v in analysis.get("bass_curve", [])]
            track["profile_version"] = analysis.get(
                "profile_version", PROFILE_VERSION)
            track["analysis_method"] = analysis.get("method")
            if not track.get("beat_times") and analysis.get("beat_times"):
                track["beat_times"] = [
                    round(float(t), 3) for t in analysis["beat_times"]]
            if not track.get("bpm") and analysis.get("bpm"):
                track["bpm"] = round(float(analysis["bpm"]), 2)
            if not track.get("duration_s") and analysis.get("duration_s"):
                track["duration_s"] = analysis["duration_s"]
            _derive_status(track)
            self._save_locked(ledger)
            return track


    # -- manual pack + dashboard-only deletion ------------------------------
    @_ledger_locked
    def import_manual_pack(self, folder, genre=None) -> dict:
        """Import a local folder of audio (e.g. a StreamBeats pack).

        Copies (never moves/deletes the source), respects the cap
        (beyond it, an uploaded track is replaced, same policy as
        fetch), dedupes by sha256 against all history. Returns
        {imported, replaced, skipped, errors, stored_count, cap}.
        """
        folder = Path(folder).expanduser()
        ledger = self.load()
        self._last_replaced = []
        result = {"imported": [], "replaced": [], "skipped": 0,
                  "errors": [], "cap": self.cap,
                  "stored_count": len(ledger["tracks"]),
                  "active_count": len(ledger["tracks"])}
        if not folder.is_dir():
            result["errors"].append(f"not a folder: {folder}")
            return result
        known_sha = {t["sha256"] for t in ledger["tracks"] if t.get("sha256")} | {
            d["sha256"] for d in ledger["deleted_history"] if d.get("sha256")}
        known_ids = {t["track_id"] for t in ledger["tracks"]} | {
            d["track_id"] for d in ledger["deleted_history"]}
        for src in sorted(folder.iterdir()):
            if not src.is_file() or src.suffix.lower() not in AUDIO_EXTS:
                continue
            if self.slots_free(ledger) <= 0:
                result["errors"].append(
                    f"pool full at cap {self.cap} and no uploaded "
                    "track may be replaced; remaining files not imported")
                break
            data = src.read_bytes()
            sha = _sha256_bytes(data)
            track_id = f"manual:{_safe_name(src.stem).lower()}"
            if sha in known_sha or track_id in known_ids:
                result["skipped"] += 1
                continue
            title = src.stem.replace("_", " ").replace("-", " ").strip()
            meta = {
                "track_id": track_id, "title": title, "artist": "StreamBeats",
                "source": "streambeats", "source_url": "https://streambeats.com",
                "credit_text": f"Music: {title} by StreamBeats (Harris Heller)\n"
                               "https://streambeats.com",
                "licence": "StreamBeats free use with credit; verify current "
                           "terms at streambeats.com before publishing",
                "genre": genre, "bpm_hint": None,
            }
            track = self._store_track(ledger, meta, data, src.suffix.lower())
            known_sha.add(sha)
            known_ids.add(track_id)
            result["imported"].append(track)
        result["stored_count"] = len(ledger["tracks"])
        result["active_count"] = len(ledger["tracks"])
        result["replaced"] = list(getattr(self, "_last_replaced", []))
        return result

    @_ledger_locked
    def delete_used(self) -> dict:
        """DASHBOARD ONLY -- Adarsh's explicit "Delete used" button.

        Deletes uploaded tracks' audio files (upload_count > 0, no
        pending assignment) and removes their ledger entries, keeping
        tombstones so the same song is never re-downloaded. Never
        call this automatically (auto-replacement beyond the cap is
        the only automatic deletion, in _replace_one_used).
        Returns {deleted_files, removed_tracks, freed_bytes,
        skipped_assigned}.
        """
        ledger = self.load()
        kept, deleted_files, freed, skipped_assigned = [], 0, 0, 0
        for t in ledger["tracks"]:
            if int(t.get("upload_count") or 0) <= 0:
                kept.append(t)
                continue
            if t.get("assigned_videos"):
                kept.append(t)  # a pending video still needs the file
                skipped_assigned += 1
                continue
            if t.get("file_path"):
                path = self.pool_dir.parent / t["file_path"]
                if not path.exists():
                    path = self.pool_dir / Path(t["file_path"]).name
                if path.exists():
                    freed += path.stat().st_size
                    path.unlink()
                    deleted_files += 1
            ledger["deleted_history"].append({
                "track_id": t["track_id"], "sha256": t.get("sha256"),
                "deleted_at": _now_iso(), "reason": "dashboard_delete_used",
                "upload_count": int(t.get("upload_count") or 0),
                "last_uploaded_at": t.get("last_uploaded_at")})
        removed = len(ledger["tracks"]) - len(kept)
        ledger["tracks"] = kept
        self.save(ledger)
        return {"deleted_files": deleted_files, "removed_tracks": removed,
                "freed_bytes": freed, "skipped_assigned": skipped_assigned}


# --------------------------------------------------------------------------
# Module-level convenience API (what review_server / runner should import)
# --------------------------------------------------------------------------

def load_ledger(pool_dir=None) -> dict:
    return MusicPool(pool_dir).load()


def save_ledger(ledger, pool_dir=None) -> None:
    MusicPool(pool_dir).save(ledger)


def active_count(pool_dir=None) -> int:
    return MusicPool(pool_dir).active_count()


def fetch_tracks(n=10, seed=None, genres=None, sources=("ncs", "pixabay"),
                 pool_dir=None) -> dict:
    return MusicPool(pool_dir).fetch_tracks(n=n, seed=seed, genres=genres,
                                            sources=sources)


def assign_random(video_id, seed=None, pool_dir=None):
    return MusicPool(pool_dir).assign_random(video_id, seed=seed)


def release(video_id, pool_dir=None):
    return MusicPool(pool_dir).release(video_id)


def mark_used(video_id, pool_dir=None, track_id=None):
    return MusicPool(pool_dir).mark_used(video_id, track_id=track_id)


def ensure_profile(track_id, pool_dir=None, force=False):
    return MusicPool(pool_dir).ensure_profile(track_id, force=force)


def reroll(video_id, seed=None, pool_dir=None):
    return MusicPool(pool_dir).reroll(video_id, seed=seed)


def pool_status(pool_dir=None) -> dict:
    return MusicPool(pool_dir).pool_status()


def delete_used(pool_dir=None) -> dict:
    """Dashboard button only. See MusicPool.delete_used."""
    return MusicPool(pool_dir).delete_used()


def import_manual_pack(folder, genre=None, pool_dir=None) -> dict:
    return MusicPool(pool_dir).import_manual_pack(folder, genre=genre)


# --------------------------------------------------------------------------
# CLI (dashboard jobs). No delete-used subcommand on purpose.
# --------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="music_pool.py", description=__doc__)
    parser.add_argument("--pool-dir", default=None,
                        help="pool directory (default: ./music_pool or $MUSIC_POOL_DIR)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p_fetch = sub.add_parser("fetch")
    p_fetch.add_argument("--count", type=int, default=10)
    p_fetch.add_argument("--seed", type=int, default=None)
    p_fetch.add_argument("--genres", default=None,
                         help="comma-separated, e.g. house,phonk")
    for name in ("assign", "release", "used", "reroll"):
        p = sub.add_parser(name)
        p.add_argument("video_id")
        if name in ("assign", "reroll"):
            p.add_argument("--seed", type=int, default=None)
        if name == "used":
            p.add_argument("--track-id", default=None)
    p_profile = sub.add_parser("profile")
    p_profile.add_argument("track_id")
    p_profile.add_argument("--force", action="store_true")
    p_import = sub.add_parser("import-pack")
    p_import.add_argument("folder")
    p_import.add_argument("--genre", default=None)
    args = parser.parse_args(argv)

    pool = MusicPool(args.pool_dir)
    if args.cmd == "status":
        out = pool.pool_status()
    elif args.cmd == "fetch":
        genres = args.genres.split(",") if args.genres else None
        out = pool.fetch_tracks(n=args.count, seed=args.seed, genres=genres)
    elif args.cmd == "assign":
        out = {"track": pool.assign_random(args.video_id, seed=args.seed)}
    elif args.cmd == "release":
        out = {"track": pool.release(args.video_id)}
    elif args.cmd == "used":
        out = {"track": pool.mark_used(args.video_id,
                                       track_id=args.track_id)}
    elif args.cmd == "profile":
        out = {"track": pool.ensure_profile(args.track_id,
                                            force=args.force)}
    elif args.cmd == "reroll":
        out = {"track": pool.reroll(args.video_id, seed=args.seed)}
    elif args.cmd == "import-pack":
        out = pool.import_manual_pack(args.folder, genre=args.genre)
    else:  # pragma: no cover
        parser.error(f"unknown command {args.cmd}")
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
