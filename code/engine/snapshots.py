"""Latest-visible snapshots; counts from different report versions never add."""
from datetime import date, timedelta

from contracts.models import Snapshot


def _snapshot(row, as_of, secondary=False):
    value = row["numerator" if secondary else "count"]
    reported = date.fromisoformat(row["reported_on"])
    settles = date.fromisoformat(row["settles_on"]) if row["settles_on"] else None
    status = "pending" if value is None or (settles is not None and settles > as_of) else "confirmed"
    if secondary and status == "confirmed":
        if not row["denominator"]:
            status = "unavailable"
        elif reported < date.fromisoformat(row["delivery_date"]) + timedelta(days=row["window_days"]):
            status = "partial_window"
    return Snapshot(
        row["report_id"], row["delivery_id"], row["metric" if secondary else "event"],
        value if status != "pending" else None, row["denominator"] if secondary else None,
        row["window_days"] if secondary else None, reported,
        settles, status,
        None if secondary else row["stage"], None if secondary else row["measurement_definition"],
    )


def latest_outcome(conn, delivery_id, event, as_of) -> Snapshot | None:
    row = conn.execute(
        "SELECT r.* FROM outcome_reports r JOIN delivery_report d USING(delivery_id) "
        "WHERE r.delivery_id=? AND r.event=? AND r.reported_on<=? AND d.delivery_date<=? "
        "ORDER BY r.reported_on DESC, r.report_id DESC LIMIT 1",
        (delivery_id, event, as_of.isoformat(), as_of.isoformat())).fetchone()
    return _snapshot(row, as_of) if row else None


def latest_secondary(conn, delivery_id, metric, as_of) -> Snapshot | None:
    row = conn.execute(
        "SELECT r.*, d.delivery_date FROM secondary_reports r JOIN delivery_report d USING(delivery_id) "
        "WHERE r.delivery_id=? AND r.metric=? AND r.reported_on<=? AND d.delivery_date<=? "
        "ORDER BY r.reported_on DESC, r.report_id DESC LIMIT 1",
        (delivery_id, metric, as_of.isoformat(), as_of.isoformat())).fetchone()
    return _snapshot(row, as_of, secondary=True) if row else None


def funnel(conn, delivery_id, as_of) -> list[Snapshot]:
    events = conn.execute("SELECT DISTINCT event FROM outcome_reports WHERE delivery_id=? "
                          "AND reported_on<=? ORDER BY event", (delivery_id, as_of.isoformat()))
    return [s for r in events if (s := latest_outcome(conn, delivery_id, r[0], as_of)) is not None]
