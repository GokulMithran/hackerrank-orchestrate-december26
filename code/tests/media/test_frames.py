from pathlib import Path

import pytest

import config
from media import frames


def _a_video() -> str:
    vids = sorted(p for p in config.MEDIA_DIR.rglob("*.mp4"))
    assert vids, "dataset must contain mp4 media"
    return vids[0].relative_to(config.DATA_DIR).as_posix()


def test_traversal_rejected():
    for bad in ["../dataset/ads.sqlite", "media/../../code/config.py", "C:/Windows/win.ini", "media/x/../../ads.sqlite"]:
        with pytest.raises(frames.MediaError):
            frames.safe_media_path(bad)


def test_bad_extension_rejected():
    with pytest.raises(frames.MediaError):
        frames.safe_media_path("media/starbucks/notes.txt")


def test_missing_media_is_unavailable():
    r = frames.describe_media("media/does-not-exist/clip.mp4")
    assert r.ok is False and r.error.startswith("media_unavailable")


def test_probe_real_video():
    info = frames.probe(frames.safe_media_path(_a_video()))
    assert info is not None and info.duration_ms > 0 and info.width > 0


def test_frames_timestamps_preserved(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    p = frames.safe_media_path(_a_video())
    out = frames.frames_at(p, [0, 1500, 10_000_000])
    # Timestamps beyond the video's duration are dropped, never invented.
    assert [f.ms for f in out] == [0, 1500]
    assert all(f.jpeg[:2] == b"\xff\xd8" for f in out)
    again = frames.frames_at(p, [1500])          # served from cache
    assert again[0].jpeg == out[1].jpeg


def test_image_for_model_downscales():
    imgs = sorted(config.MEDIA_DIR.rglob("*.jpg"))
    data = frames.image_for_model(frames.safe_media_path(imgs[0].relative_to(config.DATA_DIR).as_posix()))
    assert data[:2] == b"\xff\xd8" and len(data) < 400_000
