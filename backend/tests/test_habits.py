"""Habits on the sleep screen: bars and tracker."""

from datetime import date, timedelta

from app import sleep
from app.habits import DAYS, habits_block, tracker
from app.reading import habit_rows

TODAY = date(2026, 12, 25)


def hist(*values, target=8):
    """Values for the days up to today, oldest first."""
    n = len(values)
    return [{"date": (TODAY - timedelta(days=n - 1 - i)).isoformat(), "value": v, "done": v >= target} for i, v in enumerate(values) if v is not None]


def rows():
    reading = {"minutes": 18, "pages": 12, "goal": 30, "streak": 1, "done": False}
    days = {TODAY: (18 * 60, 12), TODAY - timedelta(days=1): (1800, 9), TODAY - timedelta(days=3): (900, 3)}
    return habit_rows(reading, [
        {"name": "Agua", "kind": "metric", "target": 8, "value": 4, "unit": "vasos", "history": hist(8, 2, None, 8, 4)},
        {"name": "Meditar", "kind": "boolean", "target": 1, "value": 1, "done": True},  # a MyLife that sends no history
    ], days)


def test_tracker_cells_and_percent():
    r = rows()
    cells, pct = tracker(r[1]["history"], TODAY)
    # A missed day after the first record counts; today doesn't until it is done.
    assert len(cells) == DAYS and cells[:-5] == [None] * 25 and cells[-5:] == [1.0, 0.25, 0.0, 1.0, 0.5] and pct == 50
    cells, pct = tracker(r[0]["history"], TODAY)
    assert cells[-4:] == [0.5, 0.0, 1.0, 0.6] and pct == 33
    assert "history" not in r[2]


def test_block_changes_with_the_day_and_draws_at_any_size():
    b = habits_block(rows(), TODAY)
    assert [(i["name"], i["value"], i["pct"]) for i in b["view"]["items"]] == [
        ("Leer 30 min", "18/30 min", 60), ("Agua", "4/8 vasos", 50), ("Meditar", "Hecho", 100)]
    assert sleep.content_key([b]) == sleep.content_key([habits_block(rows(), TODAY)])
    assert sleep.content_key([b]) != sleep.content_key([habits_block(rows(), TODAY + timedelta(days=1))])
    for n in range(4):
        assert sleep.render([b] + [{"title": "x", "lines": ["y"] * 30}] * n, "").size == (480, 800)
