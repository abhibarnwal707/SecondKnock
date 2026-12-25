from datetime import date, datetime

import pytest

from app.agent.dates import alternatives, open_slots, parse_when, problem, valid_days
from app.clock import IST

FRI, SAT = date(2026, 12, 25), date(2026, 12, 26)


@pytest.mark.parametrize("today,text,expected", [
    (FRI, "parso", date(2026, 12, 27)), (SAT, "kal", date(2026, 12, 27)), (FRI, "நாளை மறுநாள்", date(2026, 12, 27)), (FRI, "நாளை", SAT),
    (date(2026, 12, 31), "tomorrow", date(2027, 1, 1)), (date(2026, 12, 30), "1st", date(2027, 1, 1)), (date(2027, 2, 27), "1 march", date(2027, 3, 1)),
    (date(2028, 2, 28), "kal", date(2028, 2, 29)), (FRI, "28/12", date(2026, 12, 28)), (FRI, "मंगलवार", date(2026, 12, 29)),
])
def test_dates(today, text, expected):
    assert parse_when(text, today).date == expected


def test_sunday_offers_the_days_around_it():
    now = datetime(2026, 12, 25, 10, tzinfo=IST)
    sunday = date(2026, 12, 27)
    assert problem(sunday, FRI) == "sunday"
    assert alternatives(sunday, now) == [SAT, date(2026, 12, 28)]


def test_started_slots_are_closed():
    assert open_slots(FRI, datetime(2026, 12, 25, 12, 1, tzinfo=IST)) == ["evening"]
    late = datetime(2026, 12, 25, 23, 50, tzinfo=IST)
    assert open_slots(FRI, late) == [] and valid_days(late) == [SAT, date(2026, 12, 28)]


@pytest.mark.parametrize("text,slot", [("5 baje", "evening"), ("11 am", "morning"), ("2pm", "afternoon"), ("12 baje", "afternoon"), ("மாலை", "evening"), ("சாயங்காலம்", "evening"), ("सुबह", "morning")])
def test_slots(text, slot):
    assert parse_when(text, FRI).slot == slot


def test_ordinary_words_are_not_days():
    assert not parse_when("I sat at home all afternoon and the sun was out", FRI).dates
    assert parse_when("sat evening", FRI).date == SAT
