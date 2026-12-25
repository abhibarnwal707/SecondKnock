"""Groups of wording found by scoring unseen conversations."""
from datetime import date

import pytest

from app.agent import address, dates, intents

WED = date(2026, 12, 23)


@pytest.mark.parametrize("text,offset,slot", [
    ("come back Friday before noon", 2, "morning"), ("tomorrow after lunch", 1, "afternoon"), ("kal office ke baad", 1, "evening"),
    ("I'm away till Friday, bring it Saturday afternoon", 3, "afternoon"), ("kal tak bahar hoon, parso subah aana", 2, "morning"),
    ("कल दिन में दो बजे आइएगा", 1, "afternoon"), ("நாளை காலை பத்து மணிக்கு", 1, "morning"), ("kal salary aayegi, parso dopahar mein aana", 2, "afternoon"),
    ("vellikizhamai kaalai", 2, "morning"),
])
def test_relative_times_and_dates_that_are_not_the_request(text, offset, slot):
    when = dates.parse_when(text, WED)
    assert when.date and (when.date - WED).days == offset and when.slot == slot


@pytest.mark.parametrize("text", ["Quit messaging me", "lose my number", "please cease all messages"])
def test_other_ways_to_say_stop(text):
    assert intents.is_opt_out(text)


@pytest.mark.parametrize("text", ["stop wasting my time", "Stop the delivery", "the courier did not stop at my house", "end of the lane near the temple"])
def test_stop_words_that_are_not_an_opt_out(text):
    assert not intents.is_opt_out(text)


def test_an_order_placed_by_mistake_was_not_received():
    sig = intents.scan("galti se order ho gaya tha, cancel kar dijiye")
    assert sig.refuse and not sig.received


def test_shopping_elsewhere_is_a_refusal_not_haggling():
    assert not intents.scan("Found it cheaper elsewhere, not taking this").bargain
    assert intents.scan("Can you make it cheaper for me?").bargain


def test_tamil_landmark_keeps_its_space():
    assert address.parse("45, அண்ணா நகர், பள்ளி எதிரில், 600020").landmark == "பள்ளி எதிரில்"
