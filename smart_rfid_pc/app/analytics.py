from sqlalchemy import func
import statistics
from . import db
from .models import SortingEvent


def get_research_summary(data_source=None):
    query = SortingEvent.query
    if data_source:
        query = query.filter_by(data_source=data_source)

    total = query.count()
    successes = query.filter_by(outcome="success").count()
    failures = query.filter(SortingEvent.outcome.in_(("failed", "fallback"))).count()
    success_rate = (successes / total * 100) if total else 0.0
    failed_rate = (failures / total * 100) if total else 0.0

    times = db.session.query(func.avg(SortingEvent.cycle_time_ms)).filter(
        SortingEvent.cycle_time_ms.isnot(None)
    )
    if data_source:
        times = times.filter(SortingEvent.data_source == data_source)
    average_ms = times.scalar() or 0

    return {
        "total": total,
        "successes": successes,
        "failures": failures,
        "success_rate": round(success_rate, 2),
        "failed_rate": round(failed_rate, 2),
        "average_cycle_ms": round(average_ms, 2),
    }


def get_physical_research_metrics():
    events = SortingEvent.query.filter_by(data_source="physical").all()
    if not events:
        return {
            "trial_count": 0,
            "correct_count": 0,
            "incorrect_count": 0,
            "accuracy_percent": 0.0,
            "success_percent": 0.0,
            "failed_percent": 0.0,
            "average_cycle_ms": 0.0,
            "cycle_stddev_ms": 0.0,
            "cycle_min_ms": None,
            "cycle_max_ms": None,
        }

    correct = sum(
        1 for event in events
        if event.outcome == "success"
        and (
            (event.category == "VIP" and event.destination == "RIGHT")
            or (event.category == "STANDARD" and event.destination == "LEFT")
        )
    )
    success_count = sum(1 for event in events if event.outcome == "success")
    failed_count = sum(
        1 for event in events if event.outcome in ("failed", "fallback")
    )
    total = len(events)
    times = [
        event.cycle_time_ms for event in events
        if event.cycle_time_ms is not None
    ]

    stddev = statistics.stdev(times) if len(times) > 1 else 0.0
    return {
        "trial_count": total,
        "correct_count": correct,
        "incorrect_count": total - correct,
        "accuracy_percent": round(correct / total * 100, 2),
        "success_percent": round(success_count / total * 100, 2),
        "failed_percent": round(failed_count / total * 100, 2),
        "average_cycle_ms": round(statistics.mean(times), 2) if times else 0.0,
        "cycle_stddev_ms": round(stddev, 2),
        "cycle_min_ms": min(times) if times else None,
        "cycle_max_ms": max(times) if times else None,
    }


def calculate_percentage_difference(value_a, value_b):
    average = (value_a + value_b) / 2
    if average == 0:
        return 0.0
    return round(abs(value_a - value_b) / average * 100, 2)
