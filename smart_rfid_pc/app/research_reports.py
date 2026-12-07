import csv
import io
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from flask import current_app

from .models import SortingEvent
from .analytics import get_physical_research_metrics


def physical_events():
    return SortingEvent.query.filter_by(data_source="physical").order_by(
        SortingEvent.created_at.asc()
    ).all()


def csv_export():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "event_uuid", "uid", "category", "destination", "outcome",
        "error_reason", "cycle_time_ms", "started_at", "completed_at",
        "created_at", "data_source",
        "scan_timestamp", "deployment_mode", "robot_operation_type", "box_id",
    ])
    for event in physical_events():
        writer.writerow([
            event.event_uuid,
            event.uid or "",
            event.category or "",
            event.destination or "",
            event.outcome,
            event.error_reason or "",
            event.cycle_time_ms or "",
            event.started_at.isoformat() if event.started_at else "",
            event.completed_at.isoformat() if event.completed_at else "",
            event.created_at.isoformat() if event.created_at else "",
            event.data_source,
            event.scan_timestamp.isoformat() if event.scan_timestamp else "",
            event.deployment_mode or "",
            event.robot_operation_type or "",
            event.box_id or "",
        ])
    return output.getvalue()


def summary_csv():
    metrics = get_physical_research_metrics()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["metric", "value"])
    for key, value in metrics.items():
        writer.writerow([key, value if value is not None else ""])
    return output.getvalue()


def create_charts():
    base_dir = Path(current_app.root_path).parent
    report_dir = base_dir / "research_reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    events = physical_events()
    metrics = get_physical_research_metrics()

    cycle_times = [
        event.cycle_time_ms for event in events
        if event.cycle_time_ms is not None
    ]
    outcome_counts = {
        "Success": sum(1 for event in events if event.outcome == "success"),
        "Fallback": sum(1 for event in events if event.outcome == "fallback"),
        "Failed": sum(1 for event in events if event.outcome == "failed"),
    }

    outcome_path = report_dir / "physical-outcomes-{}.png".format(stamp)
    plt.figure(figsize=(7, 4))
    plt.bar(outcome_counts.keys(), outcome_counts.values(), color=["#17865d", "#c69b2f", "#b53a4a"])
    plt.title("Physical Sorting Outcomes")
    plt.ylabel("Trial Count")
    plt.tight_layout()
    plt.savefig(outcome_path)
    plt.close()

    cycle_path = report_dir / "physical-cycle-times-{}.png".format(stamp)
    plt.figure(figsize=(8, 4))
    if cycle_times:
        plt.plot(range(1, len(cycle_times) + 1), cycle_times, marker="o")
        plt.axhline(metrics["average_cycle_ms"], color="#2f67b2", linestyle="--", label="Mean")
    else:
        plt.text(0.5, 0.5, "No physical cycle-time data", ha="center", va="center")
    plt.title("Physical Cycle Times")
    plt.xlabel("Trial")
    plt.ylabel("Milliseconds")
    plt.legend() if cycle_times else None
    plt.tight_layout()
    plt.savefig(cycle_path)
    plt.close()

    return {
        "outcomes": outcome_path,
        "cycle_times": cycle_path,
    }
