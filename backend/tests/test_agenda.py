"""The moving agenda of the sleep screen."""

from datetime import date, datetime, timedelta

from app import sleep
from app.agenda import agenda_block, agenda_items, next_change
from tests.test_presets import BOG, TENANTS, iso

DAY = date(2026, 12, 4)  # a Friday
EVENTS = [
    {"title": "Standup", "tenantId": "ru", "start": iso(2026, 11, 2, 9, 30), "end": iso(2026, 11, 2, 9, 45), "allDay": False,
     "recurrence": {"freq": "weekly", "interval": 1, "byWeekday": [1, 2, 3, 4, 5]}},
    {"title": "Revisión 🎾 CUBE", "tenantId": "cg", "start": iso(2026, 12, 4, 10), "end": iso(2026, 12, 4, 11), "allDay": False},
    {"title": "Uno a uno", "tenantId": "ru", "start": iso(2026, 12, 4, 11), "end": iso(2026, 12, 4, 11, 30), "allDay": False},
    {"title": "Ventana", "tenantId": "ru", "start": iso(2026, 12, 4, 22), "end": iso(2026, 12, 5, 1), "allDay": False},
    {"title": "Feriado", "tenantId": "ru", "start": iso(2026, 12, 4), "end": iso(2026, 12, 4), "allDay": True},
]


def at(h, m=0, day=4):
    return datetime(2026, 12, day, h, m, tzinfo=BOG)


def block(now, days=1, events=EVENTS):
    items = agenda_items(events, TENANTS, now.date(), BOG)
    return agenda_block({"type": "negentropix.agenda", "title": "Agenda", "agenda": {"days": days, "items": items}}, now)


def cards(now, **kw):
    return [f"{c['label']} | {c['title']}" for c in block(now, **kw)["view"]["cards"]]


def test_now_and_next_move_with_the_clock():
    assert cards(at(9)) == ["SIGUE · 09:30–09:45 | Standup [RU]"]
    assert cards(at(10)) == ["AHORA · hasta 11:00 | Revisión CUBE [CG]", "SIGUE · 11:00–11:30 | Uno a uno [RU]"]
    assert cards(at(11)) == ["AHORA · hasta 11:30 | Uno a uno [RU]", "SIGUE · 22:00–01:00 | Ventana [RU]"]
    # Finished ones are gone; the rest of the day stays below.
    assert block(at(9, 50))["view"]["rows"] == ["11:00 · Uno a uno [RU]", "22:00 · Ventana [RU]", "todo el día · Feriado [RU]"]
    # After midnight it is still on, and what's next is on Monday.
    assert cards(at(0, 30, day=5)) == ["AHORA · hasta 01:00 | Ventana [RU]", "SIGUE · lun 7 dic 09:30–09:45 | Standup [RU]"]
    assert block(at(9), events=[])["lines"] == ["Nada en los próximos días."]


def test_redraws_only_when_something_moves():
    key = lambda now: sleep.content_key([block(now)])  # noqa: E731
    assert key(at(10, 1)) == key(at(10, 14)) != key(at(10, 15))  # the strip, every 15 min
    assert key(at(12)) == key(at(15, 50)) != key(at(16, 15))  # nothing on the strip: still


def test_wakes_when_the_next_meeting_changes():
    items = agenda_items(EVENTS, TENANTS, DAY, BOG)
    assert next_change(items, at(10, 57)) == at(11)
    dev = {"settings": {"sleep": {"enabled": True, "refreshMinutes": 15}}}
    assert sleep.refresh_seconds(dev, at(11), at(10, 57)) == 200
    assert sleep.refresh_seconds(dev, at(11), at(10, 59) + timedelta(seconds=50)) == 60
    assert sleep.refresh_seconds(dev, at(11), at(10)) == 900 == sleep.refresh_seconds(dev)


def test_agenda_takes_the_room_short_blocks_leave():
    a, short = block(at(10, 20)), {"title": "Nota", "lines": ["x"]}
    f = sleep.font(17)
    assert sleep._share([short, short], 200, 39, f, 24) == [200, 200]
    s = sleep._share([a, short, {"title": "L", "lines": ["x"] * 20}], 200, 39, f, 24)
    assert s[0] > 200 and s[1] < 200 and s[2] == 200 and sum(s) == 600
    for n in range(4):  # every size draws
        assert sleep.render([a] + [short] * n, "").size == (480, 800)


def test_reader_footer_covers_only_the_band():
    img = sleep.render([block(at(10, 20))], "actualizado 10:20")
    shown = sleep.reader_footer(sleep.from_bits(sleep.to_bits(img)), "bluetooth", 80)
    a, b = sleep.to_bits(img), sleep.to_bits(shown)
    assert a[:767 * 60] == b[:767 * 60] and a != b
