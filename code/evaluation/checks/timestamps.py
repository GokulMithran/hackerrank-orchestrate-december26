import json
import re
import subprocess
from evaluation.data import objects, source_ids

STAMP = re.compile(r"(\d{1,2}):([0-5]\d)(?:\.(\d{1,3}))?")
COLON_NUMBER = re.compile(r"\b\d+(?::\d+)+(?:\.\d+)?\b")


def duration(data, ad):
    path = (data.directory / ad["media_path"]).resolve()
    if not path.is_relative_to(data.directory / "media"):
        raise ValueError("media path escapes dataset/media")
    if path not in data.duration_cache:
        try:
            result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "json", str(path)], capture_output=True, text=True,
                                    timeout=15, check=True)
            seconds = float(json.loads(result.stdout)["format"]["duration"])
            if not 0 < seconds < float("inf"):
                raise ValueError("invalid duration")
            data.duration_cache[path] = seconds * 1000
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
            data.duration_cache[path] = f"ffprobe unavailable/failed: {type(exc).__name__}"
    value = data.duration_cache[path]
    if isinstance(value, str):
        raise ValueError(value)
    return value


def check(case):
    errors = []
    for item in objects(case.row):
        reference = item.get("reference")
        if not isinstance(reference, str) or reference.lower().startswith("copy line:"):
            continue
        tokens = [STAMP.fullmatch(value) for value in COLON_NUMBER.findall(reference)]
        ad_id = item.get("ad_variant_id")
        if any(token is None for token in tokens):
            errors.append(f"{ad_id}: invalid video timestamp; expected mm:ss or mm:ss.mmm")
            continue
        ms = [(int(minute) * 60 + int(second)) * 1000 + int(fraction.ljust(3, "0"))
              for minute, second, fraction in (token.groups(default="") for token in tokens)]
        if not ms:
            continue
        ad = case.data.ads.get(ad_id)
        if not ad:
            errors.append(f"{ad_id}: timestamp has no known ad")
            continue
        if not ad["media_path"].lower().endswith((".mp4", ".mov", ".webm")):
            errors.append(f"{ad_id}: timestamp references a non-video creative")
            continue
        try:
            length = duration(case.data, ad)
        except ValueError as exc:
            errors.append(f"{ad_id}: cannot verify timestamp: {exc}")
            continue
        explicit = source_ids(item)
        segments = [r for source in (explicit or source_ids(case.row))
                    for table, r in case.data.sources.get(source, []) if table == "video_segment_metrics"
                    and (explicit or case.data.deliveries[r["delivery_id"]]["ad_id"] == ad_id)]
        start, end = ms[0], ms[-1]
        if len(ms) > 2 or start > end or end > length:
            errors.append(f"{ad_id}: {reference} outside video duration {length / 1000:.3f}s")
        overlaps = [case.data.deliveries[s["delivery_id"]]["ad_id"] == ad_id and
                    (s["segment_start_ms"] <= start < s["segment_end_ms"] if start == end else
                     s["segment_start_ms"] < end and start < s["segment_end_ms"]) for s in segments]
        if overlaps and not (all(overlaps) if explicit else any(overlaps)):
            errors.append(f"{ad_id}: timestamp does not overlap cited segment for this ad")
    return errors
