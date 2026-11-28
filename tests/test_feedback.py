"""Reviews and problem reports."""

from __future__ import annotations

import pytest

from crashlens import feedback, feedback_config


@pytest.fixture
def form(monkeypatch):
    monkeypatch.setattr(
        feedback_config, "FORM_URL", "https://docs.google.com/forms/d/e/X/formResponse"
    )
    monkeypatch.setattr(
        feedback_config,
        "ENTRIES",
        {k: f"entry.{i}" for i, k in enumerate(feedback_config.ENTRIES)},
    )
    sent = []
    return sent, lambda url, fields: sent.append((url, fields))


def test_real_form_is_configured():
    assert feedback.is_configured()
    assert feedback_config.FORM_URL.startswith("https://docs.google.com/forms/d/e/")
    assert feedback_config.FORM_URL.endswith("/formResponse")
    assert all(v.startswith("entry.") for v in feedback_config.ENTRIES.values())


def test_not_configured_means_not_sent(monkeypatch):
    monkeypatch.setattr(feedback_config, "FORM_URL", "")
    assert not feedback.is_configured()
    with pytest.raises(feedback.FeedbackError):
        feedback.send(feedback.Feedback("problem", "Scan stops"), lambda u, f: None)


def test_problem_report_fields(form):
    sent, poster = form
    feedback.send(feedback.Feedback("problem", "  Scan stops at 40%  ", details="log"), poster)
    url, fields = sent[0]
    assert url.endswith("/formResponse")
    assert fields["entry.0"] == "Problem"
    assert fields["entry.2"] == "Scan stops at 40%"
    assert fields["entry.5"] == "log"
    assert "CrashLens" in fields["entry.4"] and "| id " in fields["entry.4"]
    assert "entry.1" not in fields or fields["entry.1"] == ""


@pytest.mark.parametrize(
    "fb",
    [
        feedback.Feedback("problem", ""),
        feedback.Feedback("review", "nice", rating=0),
        feedback.Feedback("review", "nice", rating=6),
        feedback.Feedback("problem", "broken", email="not an email"),
        feedback.Feedback("other", "x"),
    ],
)
def test_bad_feedback_is_refused(form, fb):
    with pytest.raises(feedback.FeedbackError):
        feedback.send(fb, form[1])


def test_review_with_stars_needs_no_text(form):
    sent, poster = form
    feedback.send(feedback.Feedback("review", "", rating=5), poster)
    assert sent[0][1]["entry.1"] == "5"


def test_only_google_forms_over_https():
    for url in ("http://docs.google.com/x", "https://evil.example/x"):
        with pytest.raises(feedback.FeedbackError):
            feedback._check_url(url)
    feedback._check_url("https://docs.google.com/forms/d/e/X/formResponse")


def test_tests_never_reach_the_real_form():
    with pytest.raises(feedback.FeedbackError):
        feedback.send(feedback.Feedback("problem", "should not be sent"))


def test_outbox_keeps_reports_until_online(form, tmp_path):
    sent, poster = form
    feedback.save_to_outbox(feedback.Feedback("problem", "first"), tmp_path)
    feedback.save_to_outbox(feedback.Feedback("problem", "second"), tmp_path)

    def offline(url, fields):
        raise feedback.FeedbackError("offline")

    assert feedback.send_pending(tmp_path, offline) == 0
    assert len(feedback.pending(tmp_path)) == 2
    assert feedback.send_pending(tmp_path, poster) == 2
    assert feedback.pending(tmp_path) == [] and len(sent) == 2


def test_damaged_outbox_file_is_dropped(form, tmp_path):
    (tmp_path / "bad.json").write_text("{not json")
    assert feedback.send_pending(tmp_path, form[1]) == 0
    assert feedback.pending(tmp_path) == []


CSV = (
    "Laiko žymė,Type,Rating,Message,Technical details,Email,App version\n"
    '2026-11-28 19:00:00,Problem,,"Scan stops, then nothing",log text,a@b.lt,CrashLens 0.3.0\n'
    "2026-11-28 20:00:00,Review,5,Great,,,CrashLens 0.3.0\n"
)


def test_reports_are_read_newest_first():
    reports = feedback.fetch_reports("https://docs.google.com/x", lambda url: CSV)
    assert [r.kind for r in reports] == ["Review", "Problem"]
    assert reports[1].message == "Scan stops, then nothing"
    assert reports[1].email == "a@b.lt" and reports[1].details == "log text"
    assert reports[0].rating == "5" and reports[1].when == "2026-11-28 19:00:00"
    assert feedback.parse_reports("") == []
