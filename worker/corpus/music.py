"""Background music: a CC0 track from Freesound, by the mood the script picked
(ported from TrendCaster's media/audio.py).

Only Creative Commons 0 sounds are searched, so a track needs no licence and no
attribution (it is credited anyway, as a courtesy). Each mood has a few curated,
multi-word instrumental searches — far better results than one adjective. A track
used in the owner's last RECENT reels is skipped. The preview MP3 (128 kbps) is
what the API serves to a token; it is plenty for a bed played under a voice.
Previews are checked by their magic number, because CDNs answer with error pages
labelled audio/mpeg.
"""

from __future__ import annotations

import array
import subprocess
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import net

SEARCH = "https://freesound.org/apiv2/search/text/"
RECENT = 20
# Its level where the picture is otherwise silent; under the narration or a shot's
# own sound it ducks itself (media/assemble.py DUCK).
GAIN = 0.30
TRACK_BYTES = 15_000_000

# Precise searches first, then broader ones: CC0 is a small part of Freesound and
# most multi-word searches find nothing (counted live, 2026-10-17 — all four of
# TrendCaster's "playful" searches returned 0 CC0 tracks, "cheerful music" 139).
MOODS: dict[str, list[str]] = {
    "breaking-tension": ["tense cinematic pulse", "dramatic percussion loop", "suspense music", "tension music"],
    "somber": ["sad piano ambient", "melancholic strings instrumental", "sad piano", "ambient pad"],
    "uplifting": ["uplifting piano background", "hopeful acoustic instrumental", "happy piano", "inspiring music",
                  "positive background music"],
    "energetic-hype": ["upbeat synthwave loop", "upbeat music", "electronic beat loop"],
    "neutral-corporate": ["corporate background music", "soft synth background loop", "lofi", "background music"],
    "playful": ["happy ukulele", "upbeat acoustic", "cheerful music", "fun music loop", "happy background music"],
    "cinematic": ["epic cinematic ambient", "orchestral ambient", "cinematic music", "cinematic background"],
    "curious": ["mysterious ambient", "curious documentary music", "ambient pad soft", "mystery music"],
}
# Songs first: full tracks with a tune (a hook or chorus to land on), not just an ambient pad.
# Tried before MOODS and only for tracks of SONG_MIN_SECONDS+, so a short loop never counts as one.
SONG_MIN_SECONDS = 40
SONGS: dict[str, list[str]] = {
    "breaking-tension": ["dark electronic song", "intense instrumental song"],
    "somber": ["sad piano song", "emotional instrumental song"],
    "uplifting": ["uplifting pop song", "happy instrumental song", "feel good song"],
    "energetic-hype": ["upbeat electronic song", "energetic dance song", "hip hop beat song"],
    "neutral-corporate": ["chill lofi song", "soft pop instrumental song"],
    "playful": ["happy fun song", "quirky pop song"],
    "cinematic": ["epic cinematic song", "orchestral song"],
    "curious": ["mysterious electronic song", "curious chill song"],
}
FALLBACK = "neutral-corporate"          # when a mood finds nothing usable


@dataclass
class Track:
    id: int
    name: str
    author: str
    page: str
    path: Path
    start: float = 0.0       # where the reel enters the track: its strongest stretch (best_start)

    @property
    def credit(self) -> str:
        return f"Music: “{self.name}” by {self.author} (Freesound, CC0)"


def is_audio(data: bytes) -> bool:
    if not data or len(data) < 2048:
        return False
    return (data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
            or data[:4] in (b"OggS", b"fLaC", b"RIFF") or data[4:8] == b"ftyp")


def find(client: httpx.Client, api_key: str, mood: str, exclude: set[int], dest: Path,
         min_seconds: int = 10, window: float = 30.0) -> Track | None:
    """A CC0 track for the mood (looped under the reel if short), else one from
    FALLBACK's searches; None only when nothing at all could be fetched."""
    queries = ([(q, SONG_MIN_SECONDS) for q in SONGS.get(mood, SONGS[FALLBACK])]
               + [(q, min_seconds) for q in MOODS.get(mood, []) + [q for q in MOODS[FALLBACK] if mood != FALLBACK]])
    for query, floor in queries:
        r = client.get(SEARCH, headers={"Authorization": f"Token {api_key}"}, timeout=20, params={
            "query": query, "filter": f'license:"Creative Commons 0" duration:[{floor} TO 300]',
            "sort": "rating_desc", "fields": "id,name,username,url,previews", "page_size": 15})
        if r.status_code in (401, 403):
            raise PermissionError("Freesound refused the API key — check it in Settings")
        if r.status_code != 200:
            continue
        for s in r.json().get("results") or []:
            url = (s.get("previews") or {}).get("preview-hq-mp3")
            if not url or s.get("id") in exclude:
                continue
            try:
                path = net.download(client, url, dest, max_bytes=TRACK_BYTES, accept=("audio/", "application/"))
            except Exception:  # noqa: BLE001 - next one
                continue
            if is_audio(path.read_bytes()):
                return Track(int(s["id"]), s.get("name") or "untitled", s.get("username") or "unknown",
                             s.get("url") or "", path, best_start(path, window))
    return None


def best_start(path: Path, window: float, skip: float = 0.08) -> float:
    """Second at which `window` seconds of the track are loudest on average (its chorus or drop),
    skipping the quiet intro; 0.0 when the track is no longer than the window or analysis fails.
    Energy per second from an 8 kHz mono decode: no extra dependency, a few ms for a 3-minute track."""
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000",
                              "-f", "s16le", "-"], capture_output=True, timeout=60, check=True).stdout
    except Exception:  # noqa: BLE001 - start at the top
        return 0.0
    pcm = array.array("h")
    pcm.frombytes(raw[: len(raw) // 2 * 2])
    secs = len(pcm) // 8000
    win = int(round(window))
    if win <= 0 or secs <= win + 2:
        return 0.0
    e = [sum(x * x for x in pcm[i * 8000:(i + 1) * 8000]) / 8000 for i in range(secs)]
    first, run = int(secs * skip), sum(e[int(secs * skip):int(secs * skip) + win])
    best, at = run, first
    for i in range(first + 1, secs - win + 1):
        run += e[i + win - 1] - e[i - 1]
        if run > best:
            best, at = run, i
    return float(at)
