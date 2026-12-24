import datetime

import pytest

from app.services.drafts import gmail_thread_url, write_template
from app.services.nudges import ContactRef, Interview, Message, Situation, assess

UTC = datetime.timezone.utc
# A Thursday
NOW = datetime.datetime(2026, 12, 24, 9, tzinfo=UTC)
TODAY = NOW.date()
PRIYA = ContactRef("Priya Nair", "priya@northlight.example")


def ago(days: float) -> datetime.datetime:
    return NOW - datetime.timedelta(days=days)


def wrote(days: float, text: str = "Here is my note.") -> Message:
    return Message(at=ago(days), direction="outbound", counterpart=PRIYA.email, text=text, subject="AI Engineer", thread_id="t")


def got(days: float, text: str, intent: str | None = None, is_person: bool = True) -> Message:
    return Message(
        at=ago(days), direction="inbound", counterpart=f"Priya Nair <{PRIYA.email}>", text=text,
        intent=intent, is_person=is_person, subject="AI Engineer", thread_id="t",
    )


def run(*messages: Message, status: str = "screening", **kwargs):
    return assess(Situation(status=status, messages=list(messages), contacts=kwargs.pop("contacts", [PRIYA]), **kwargs), NOW, UTC)


def test_unanswered_question_needs_a_reply_now():
    nudge = run(wrote(9), got(2, "Could you share your availability?"))
    assert (nudge.kind, nudge.state) == ("reply", "now")
    assert nudge.contact.name == "Priya Nair"


def test_question_quoted_from_my_own_email_does_not_count():
    nudge = run(got(1, "Thanks, noted.\n\nOn Mon, 21 Dec 2026 Sam wrote:\n> Could you share an update?"))
    assert (nudge.kind, nudge.state) == ("follow_up", "later")


def test_answered_question_waits_five_working_days():
    nudge = run(got(3, "When are you free?"), wrote(2))
    assert (nudge.kind, nudge.state) == ("follow_up", "later")
    assert nudge.due_on == datetime.date(2026, 12, 29)


def test_cold_email_is_followed_up_twice_and_then_left_alone():
    assert run(wrote(3), status="lead").state == "later"
    assert run(wrote(8), status="lead").kind == "follow_up"
    second = run(wrote(18), wrote(10), status="lead")
    assert (second.kind, second.state) == ("last_follow_up", "now")
    assert run(wrote(30), wrote(20), wrote(10), status="lead").state == "quiet"
    assert run(wrote(60), status="lead") is None


def test_two_messages_on_one_day_are_one_attempt():
    assert run(wrote(8.0), wrote(8.1), status="lead").follow_ups_sent == 0


def test_upcoming_interview_pauses_follow_ups():
    nudge = run(got(20, "Good to meet you"), wrote(15), interviews=[Interview(ago(-4), "Round 2")])
    assert nudge.state == "later"
    assert nudge.due_on == datetime.date(2026, 12, 31)


def test_after_an_interview_thank_you_then_follow_up():
    booked = got(9, "You are booked")
    assert run(booked, interviews=[Interview(ago(1), "Round 1")]).kind == "thank_you"
    assert run(booked, interviews=[Interview(ago(8), "Round 1")]).kind == "follow_up"
    # A thank-you was already sent
    assert run(booked, wrote(0.5), interviews=[Interview(ago(1), "Round 1")]).state == "later"
    # An interview that did not take place needs no thank-you
    nudge = run(booked, interviews=[Interview(ago(1), "Round 1", happened=False)])
    assert nudge.kind == "follow_up"


def test_wrong_contact_asks_for_another_person():
    excluded = ContactRef(PRIYA.name, PRIYA.email, is_excluded=True)
    assert run(wrote(8), contacts=[excluded]).state == "needs_contact"
    other = ContactRef("Omar Haddad", "omar@northlight.example")
    nudge = run(wrote(8), contacts=[excluded, other])
    assert nudge.state == "now" and nudge.contact.name == "Omar Haddad"


def test_nothing_to_do():
    assert run(wrote(8), status="rejected") is None
    assert run(got(8, "We received your application. Any questions?", is_person=False), status="applied") is None
    assert run(got(1, "Please submit by Friday", "technical_assessment"), has_open_assignment=True) is None


def test_snooze_moves_the_date():
    until = TODAY + datetime.timedelta(days=4)
    nudge = run(wrote(8), snoozed_until=until)
    assert (nudge.state, nudge.due_on) == ("later", until)


@pytest.mark.parametrize("kind", ["reply", "thank_you", "follow_up", "last_follow_up"])
def test_templates_are_complete_and_name_the_person(kind):
    nudge = run(wrote(8))
    nudge.kind, nudge.company_name, nudge.role_title = kind, "Northlight", "AI Engineer"
    nudge.interview_at, nudge.interview_title = ago(1), "Round 1"
    subject, body = write_template(nudge, owner_name="Sam Rivera", tz=UTC)
    assert body.startswith("Hi Priya,") and body.rstrip().endswith("Sam Rivera")
    assert "None" not in body and "{" not in body
    assert "AI Engineer" in subject


def test_thread_link_opens_the_connected_account():
    assert "authuser=sam%40example.com" in gmail_thread_url("abc", "sam@example.com")
