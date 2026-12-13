import re

from evaluation.data import source_ids, visible


def _attributed_test_copy(recommendation, source):
    """A named comparator's quote can motivate a future edit to the target ad."""
    proposed_change = recommendation.get("proposed_change") or ""
    if not re.search(r"\btest(?:ing)?\b", proposed_change, re.I):
        return False
    reference = (recommendation.get("reference") or "").strip()
    if reference and not reference.casefold().startswith("copy line:"):
        return False

    def normalize(text):
        return " ".join(text.casefold().split())

    source_id = re.escape(source["ad_id"])
    attributed = re.compile(
        rf"\b{source_id}\b(?:['’]s)?\s+(?:copy|wording|caption)\s*[:(]?\s*"
        r'''(?:"([^"]+)"|'([^']+)'|“([^”]+)”|‘([^’]+)’)''', re.I)
    catalogue = normalize(source.get("ad_copy") or "")
    excerpt = normalize(reference.partition(":")[2].strip().strip("'\"“”‘’"))
    if reference and not excerpt:
        return False
    for field in (proposed_change, recommendation.get("reason") or ""):
        for match in attributed.finditer(field):
            quote = normalize(next(text for text in match.groups() if text is not None))
            if quote and re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", catalogue) and (not excerpt or excerpt in quote):
                return True
    return False


def check(case):
    errors = []
    for source in sorted(source_ids(case.row)):
        if source == case.case_id:
            continue
        records = case.data.sources.get(source, [])
        if not records:
            errors.append(f"{source}: unknown source ID")
        elif any(not case.belongs(table, record) for table, record in records):
            errors.append(f"{source}: outside this case's evidence universe")
        elif any(not visible(record, case.cutoff) for _, record in records):
            errors.append(f"{source}: not visible at cutoff")
    for recommendation in case.row.get("creative_recommendations_json", []):
        ad_id = recommendation.get("ad_variant_id")
        sid = recommendation.get("source_id")
        if ad_id is None or sid is None or sid == ad_id:
            continue
        for table, record in case.data.sources.get(sid, []):
            if (table == "ads" and record["ad_id"] != ad_id and record["ad_source"] != "peer"
                    and (ad_id not in case.ads or not _attributed_test_copy(recommendation, record))):
                errors.append(f"{sid}: creative recommendation is tied to a different ad")
            if table == "video_segment_metrics" and case.data.deliveries[record["delivery_id"]]["ad_id"] != ad_id:
                errors.append(f"{sid}: creative segment belongs to a different ad")
    return errors
