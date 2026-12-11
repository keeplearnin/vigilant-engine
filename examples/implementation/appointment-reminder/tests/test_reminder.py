"""Acceptance criteria for the appointment reminder."""

from reminder import Book, remind

ADDRESS = "555-0100"
EVENT = "2026-12-10T15:00:00+00:00"
SOON = "2026-12-10T15:10:00+00:00"


def test_nothing_is_preselected_and_three_channels_are_offered():
    """story-reminder criterion 1: text, email, or no reminder, and nothing is pre-selected."""
    book = Book()
    assert book.current is None
    message, decision = remind(
        book, when_label="3:00 PM", place="Room 2", event_at=EVENT, now=SOON, address=ADDRESS
    )
    assert message is None
    assert decision.outcome == "blocked"
    for channel in ("text", "email", "none"):
        choice = book.capture(channel, EVENT)
        assert choice.channel == channel


def test_the_reminder_follows_the_chosen_channel():
    """story-reminder criterion 2: send within 15 minutes, or send nothing."""
    book = Book()
    book.capture("none", EVENT)
    message, decision = remind(
        book, when_label="3:00 PM", place="Room 2", event_at=EVENT, now=SOON, address=ADDRESS
    )
    assert message is None
    assert decision.outcome == "suppress"
    assert ADDRESS not in repr(decision)

    book.capture("text", EVENT)
    message, decision = remind(
        book, when_label="3:00 PM", place="Room 2", event_at=EVENT, now=SOON, address=ADDRESS
    )
    assert decision.outcome == "send"
    assert decision.channel == "text"
    assert message is not None
    assert "3:00 PM" in message and "Room 2" in message
    assert ADDRESS not in repr(decision)


def test_a_reminder_after_15_minutes_is_not_sent():
    book = Book()
    book.capture("text", EVENT)
    message, decision = remind(
        book,
        when_label="3:00 PM",
        place="Room 2",
        event_at=EVENT,
        now="2026-12-10T15:16:00+00:00",
        address=ADDRESS,
    )
    assert message is None
    assert decision.outcome == "late"
