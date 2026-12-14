"""Acceptance criteria from the claim-status backlog, as executable checks."""

from claims_notify import ConsentStore, notify, review_template

ADDRESS = "555-0100"
EVENT = "2026-12-10T15:00:00+00:00"
PLAIN = "Your claim is now at {stage}. Next: {next_step}."


def test_nothing_is_preselected_and_three_channels_are_offered():
    """story-consent criterion 1: text, email, and no updates, and nothing is pre-selected."""
    store = ConsentStore()
    assert store.current is None
    for channel in ("text", "email", "none"):
        choice = store.capture(channel, EVENT, "phone")
        assert choice.channel == channel


def test_no_updates_sends_nothing_and_records_the_decision():
    """story-consent criterion 2: no updates sends nothing and records the decision."""
    store = ConsentStore()
    store.capture("none", EVENT, "web")
    template = review_template("stage", PLAIN)
    message, decision = notify(
        store,
        stage="adjuster assigned",
        next_step="They will review the claim.",
        event_at=EVENT,
        now="2026-12-10T15:10:00+00:00",
        template=template,
        address=ADDRESS,
    )
    assert message is None
    assert decision.outcome == "suppress"
    assert ADDRESS not in repr(decision)


def test_a_new_choice_applies_next_and_keeps_the_previous_one():
    """story-consent criterion 3: a later choice applies next and the previous choice is kept."""
    store = ConsentStore()
    store.capture("email", "2026-12-10T14:00:00+00:00", "web")
    store.capture("text", EVENT, "phone")
    assert store.history[0].channel == "email"
    assert store.history[0].captured_at == "2026-12-10T14:00:00+00:00"
    assert store.current is not None and store.current.channel == "text"
    template = review_template("stage", PLAIN)
    message, decision = notify(
        store,
        stage="adjuster assigned",
        next_step="They will review the claim.",
        event_at=EVENT,
        now="2026-12-10T15:05:00+00:00",
        template=template,
        address=ADDRESS,
    )
    assert decision.channel == "text"
    assert decision.outcome == "send"
    assert message is not None and "adjuster assigned" in message
    assert "They will review the claim." in message


def test_opted_in_text_names_the_stage_and_the_next_step_within_15_minutes():
    """story-send-alert criterion 1: a text within 15 minutes names the stage and the next step."""
    store = ConsentStore()
    store.capture("text", "2026-12-10T14:00:00+00:00", "web")
    template = review_template("stage", PLAIN)
    message, decision = notify(
        store,
        stage="adjuster assigned",
        next_step="They will call you.",
        event_at=EVENT,
        now="2026-12-10T15:15:00+00:00",
        template=template,
        address=ADDRESS,
    )
    assert decision.outcome == "send"
    assert message is not None
    assert "adjuster assigned" in message and "They will call you." in message
    assert ADDRESS not in repr(decision)


def test_a_message_after_15_minutes_is_not_sent():
    store = ConsentStore()
    store.capture("text", EVENT, "web")
    template = review_template("stage", PLAIN)
    message, decision = notify(
        store,
        stage="adjuster assigned",
        next_step="They will call you.",
        event_at=EVENT,
        now="2026-12-10T15:16:00+00:00",
        template=template,
        address=ADDRESS,
    )
    assert message is None
    assert decision.outcome == "late"


def test_jargon_is_not_an_approved_template():
    """story-send-alert criterion 2: wording is checked for readability before it can be sent."""
    template = review_template("bad", "Contact subrogation about indemnification.")
    assert template.approved is False
    store = ConsentStore()
    store.capture("text", EVENT, "web")
    message, decision = notify(
        store,
        stage="adjuster assigned",
        next_step="next",
        event_at=EVENT,
        now="2026-12-10T15:05:00+00:00",
        template=template,
        address=ADDRESS,
    )
    assert message is None
    assert decision.outcome == "blocked"


def test_no_send_without_a_stored_choice():
    template = review_template("stage", PLAIN)
    message, decision = notify(
        ConsentStore(),
        stage="adjuster assigned",
        next_step="next",
        event_at=EVENT,
        now="2026-12-10T15:05:00+00:00",
        template=template,
        address=ADDRESS,
    )
    assert message is None
    assert decision.outcome == "blocked"
