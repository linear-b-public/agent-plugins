"""Cases for events that got no answer: kept, and sent again with a later report. Run with python3."""

import json
import os
import stat
import time

import mini_pytest as pytest  # first: it puts the hooks on sys.path
import events
import org_settings
import resend

CURL = """#!/usr/bin/env bash
while [ $# -gt 0 ]; do
  case "$1" in --data-binary) body="$(cat "${2#@}")"; shift ;; esac
  shift
done
cat >/dev/null
code=200
while read -r word answer; do case "$body" in *"$word"*) code=$answer ;; esac; done < "$STUB_DIR/answers"
printf '%s\\n' "$body" >> "$STUB_DIR/sent"
printf '{}\\n%s' "$code"
[ "$code" != 000 ] || exit 28
"""


@pytest.fixture
def box(tmp_path, monkeypatch):
    curl = tmp_path / "bin" / "curl"
    curl.parent.mkdir()
    curl.write_text(CURL)
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("STUB_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LINEARB_API_TOKEN", "test-token")
    monkeypatch.setattr(org_settings, "observability", lambda: True)
    (tmp_path / "answers").write_text("")
    return tmp_path


def event(name, metric="agentic_advisor.turn", age_s=0):
    return name, {"metric_name": metric, "timestamp": int((time.time() - age_s) * 1000), "tags": {"name": name}}


def report(box, *found, **answers):
    """The names sent by one report, in which LinearB gives these answers (200 to the others)."""
    (box / "answers").write_text("".join(f'"{name}" {code}\n' for name, code in answers.items()))
    (box / "sent").write_text("")
    events._post_all(list(found), "Stop")
    return sorted(json.loads(line)["tags"]["name"] for line in (box / "sent").read_text().splitlines())


@pytest.mark.parametrize("code", ["000", "408", "429", "500", "503"])
def test_an_event_without_an_answer_is_sent_again_once_and_unchanged(box, code):
    lost = event("lost")
    assert report(box, lost, event("ok"), lost=code) == ["lost", "ok"]
    assert report(box, event("next")) == ["lost", "next"]
    assert lost[1] in [json.loads(line) for line in (box / "sent").read_text().splitlines()]
    assert report(box, event("last")) == ["last"]


@pytest.mark.parametrize("code", ["400", "401", "403"])
def test_a_refused_event_is_not_sent_again(box, code):
    report(box, event("refused"), refused=code)
    assert report(box, event("next")) == ["next"]


def test_saved_events_wait_while_linearb_does_not_answer(box):
    report(box, event("one"), one="000")
    assert report(box, event("two"), two="000") == ["two"]
    assert report(box, event("three")) == ["one", "three", "two"]


def test_saved_events_wait_when_only_a_health_event_got_no_answer(box):
    report(box, event("lost"), lost="000")
    assert report(box, event("beat", metric=events.Metric.HEALTH), beat="000") == ["beat"]
    assert report(box, event("next")) == ["lost", "next"]


def test_an_event_that_fails_again_is_kept_again(box):
    report(box, event("lost"), lost="000")
    assert report(box, event("a"), lost="503") == ["a", "lost"]
    assert report(box, event("b")) == ["b", "lost"]


def test_each_report_sends_a_few_saved_ones_the_oldest_first(box):
    names = [f"e{i:02}" for i in range(resend.MAX_AGAIN + 2)]
    report(box, *map(event, names), **dict.fromkeys(names, "000"))
    assert report(box, event("x")) == [*names[: resend.MAX_AGAIN], "x"]
    assert report(box, event("y")) == [*names[resend.MAX_AGAIN :], "y"]


def test_only_the_newest_are_kept_and_none_older_than_a_day(box):
    resend.save([event("old", age_s=resend.MAX_AGE_S + 60)], events.API_URL)
    resend.save([event(f"n{i}") for i in range(resend.MAX_SAVED + 3)], events.API_URL)
    assert resend.take(events.API_URL)[0][0] == "n3"


def test_an_event_never_goes_to_another_key_or_server(box, monkeypatch):
    report(box, event("lost"), lost="000")
    assert resend.take("https://other.example") == []
    monkeypatch.setenv("LINEARB_API_TOKEN", "another-token")
    assert report(box, event("theirs")) == ["theirs"]
    monkeypatch.setenv("LINEARB_API_TOKEN", "test-token")
    assert report(box, event("mine")) == ["lost", "mine"]


def test_a_saved_event_is_dropped_when_its_setting_was_turned_off(box, monkeypatch):
    decision = event("decision", metric=events.Metric.DECISION)
    report(box, event("lost"), decision, lost="000", decision="000")
    monkeypatch.setattr(org_settings, "observability", lambda: False)
    assert report(box, event("beat", metric=events.Metric.HEALTH)) == ["beat", "decision"]
    monkeypatch.setattr(org_settings, "observability", lambda: True)
    assert report(box, event("next")) == ["next"]


def test_a_slow_report_leaves_the_saved_events_for_the_next(box, monkeypatch):
    report(box, event("lost"), lost="000")
    monkeypatch.setattr(events, "POST_S", 0.9)
    assert report(box, event("slow")) == ["slow"]
    monkeypatch.setattr(events, "POST_S", 5)
    assert report(box, event("next")) == ["lost", "next"]


def test_health_events_keep_their_own_queue(box):
    report(box, event("beat", metric=events.Metric.HEALTH), beat="000")
    assert resend.take(events.API_URL) == []


def test_the_file_is_private_and_holds_no_token_and_a_link_is_not_followed(box):
    report(box, event("lost"), lost="000")
    (path,) = (box / "cache" / "agentic-advisor").glob("resend.*")
    assert "test-token" not in path.read_text() + path.name
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    target = box / "target"
    target.write_text("keep")
    path.unlink()
    path.symlink_to(target)
    report(box, event("lost"), lost="000")
    assert target.read_text() == "keep"


def test_a_damaged_line_is_skipped(box):
    report(box, event("lost"), lost="000")
    (path,) = (box / "cache" / "agentic-advisor").glob("resend.*")
    path.write_bytes(b'{"cut\n[1]\n\xff\n' + path.read_bytes())
    assert report(box, event("next")) == ["lost", "next"]


if __name__ == "__main__":
    pytest.main(globals())
