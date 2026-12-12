"""Minimum viable multimodal support: path-guarded media access, ffprobe metadata,
timestamp-preserving frame extraction, downscaled images for the vision model, and a
content-addressed cache. Never fabricates observations: failures are explicit results.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import config
from contracts.models import ToolResult

ALLOWED_EXT = {".mp4", ".jpg", ".jpeg", ".png"}
FRAME_MAX_W = 512
IMAGE_MAX_W = 768


class MediaError(ValueError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    duration_ms: Optional[int]   # None for still images
    width: int
    height: int
    kind: str                    # 'video' | 'image'


@dataclass(frozen=True)
class Frame:
    ms: int
    jpeg: bytes


def safe_media_path(rel: str) -> Path:
    """Resolve a catalog media path strictly inside DATA_DIR/media (no traversal, no symlink escape)."""
    if not rel or "\x00" in rel:
        raise MediaError("empty media path")
    root = config.MEDIA_DIR.resolve()
    p = (config.DATA_DIR / rel).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        raise MediaError(f"media path escapes media root: {rel!r}") from None
    if p.suffix.lower() not in ALLOWED_EXT:
        raise MediaError(f"unsupported media extension: {p.suffix!r}")
    return p


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(p: Path) -> Optional[MediaInfo]:
    if not p.exists():
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_type",
             "-of", "json", str(p)], capture_output=True, timeout=30, check=True).stdout
        j = json.loads(out)
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError):
        return None
    vs = [s for s in j.get("streams", []) if s.get("codec_type") == "video"]
    if not vs:
        return None
    is_video = p.suffix.lower() == ".mp4"
    dur = j.get("format", {}).get("duration")
    return MediaInfo(duration_ms=int(float(dur) * 1000) if is_video and dur else None,
                     width=int(vs[0].get("width", 0)), height=int(vs[0].get("height", 0)),
                     kind="video" if is_video else "image")


def _ffmpeg_jpeg(args: list[str]) -> Optional[bytes]:
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", *args, "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "5", "-"],
                           capture_output=True, timeout=60, check=True)
    except (subprocess.SubprocessError, OSError):
        return None
    return r.stdout if r.stdout[:2] == b"\xff\xd8" else None


def frames_at(p: Path, ms_list: list[int]) -> list[Frame]:
    """Extract one frame at each requested timestamp (ms from the start of the original video).
    Timestamps outside [0, duration) are dropped. Results are cached by (file hash, ms, width)."""
    info = probe(p)
    if info is None or info.kind != "video" or not info.duration_ms:
        return []
    digest = _sha(p)
    cache = Path(config.CACHE_DIR) / "frames"
    cache.mkdir(parents=True, exist_ok=True)
    out: list[Frame] = []
    for ms in sorted({int(m) for m in ms_list}):
        if ms < 0 or ms >= info.duration_ms:
            continue
        cp = cache / f"{digest[:24]}_{ms}_{FRAME_MAX_W}.jpg"
        if cp.exists():
            out.append(Frame(ms, cp.read_bytes()))
            continue
        data = _ffmpeg_jpeg(["-ss", f"{ms / 1000:.3f}", "-i", str(p), "-frames:v", "1",
                             "-vf", f"scale='min({FRAME_MAX_W},iw)':-2"])
        if data:
            cp.write_bytes(data)
            out.append(Frame(ms, data))
    return out


def image_for_model(p: Path) -> bytes:
    data = _ffmpeg_jpeg(["-i", str(p), "-frames:v", "1", "-vf", f"scale='min({IMAGE_MAX_W},iw)':-2"])
    if not data:
        raise MediaError(f"could not decode image {p.name}")
    return data


def describe_media(rel: str) -> ToolResult:
    """Metadata only (no model call). Unavailable media is reported, never guessed."""
    try:
        p = safe_media_path(rel)
    except MediaError as e:
        return ToolResult(ok=False, error=f"media_unavailable: {e}")
    info = probe(p)
    if info is None:
        return ToolResult(ok=False, error=f"media_unavailable: cannot read {rel}")
    return ToolResult(ok=True, data={"path": rel, "kind": info.kind, "duration_ms": info.duration_ms,
                                     "width": info.width, "height": info.height})
