"""after= on sequence() and wait(): same modes as input(). Fakes as in test_input_feedback."""
import json

import pytest

from deskpilot import server, xutil
from tests.test_input_feedback import WIN, env, page, text_of  # noqa: F401


def test_sequence_after_change_reports_at_the_end(env):
    env["frames"] = [page(), page(button=True)]
    out = server.sequence([{"do": "key", "keys": "a"}], window="app", after="change")
    assert isinstance(out, list) and "screen: changed 121x41 at 500,350" in out[0]
    assert ("key", ("a", 1, xutil.HOLD_MS)) in env["typed"]


def test_sequence_after_none_grabs_nothing(env):
    env["frames"] = []
    out = server.sequence([{"do": "key", "keys": "a"}], window="app")
    assert "screen:" not in out[0]


def test_sequence_after_reported_after_a_failed_step(env):
    env["frames"] = [page(), page(button=True)]
    out = server.sequence([{"do": "bogus"}], window="app", after="change")
    assert "FAILED" in out[0] and out[0].index("FAILED") < out[0].index("screen: changed")


def test_sequence_after_shot_adds_an_image(env):
    env["frames"] = [page(), page(button=True)]
    out = server.sequence([{"do": "key", "keys": "a"}], window="app", after="shot")
    assert "screen: changed" in out[0] and isinstance(out[-1], server.Image)


def test_sequence_strip_and_after_shot_return_both_images(env):
    env["frames"] = [page(), page(), page(button=True)]  # before, the shot step, after
    out = server.sequence([{"do": "shot"}], window="app", after="shot")
    assert len([o for o in out if isinstance(o, server.Image)]) == 2


def test_sequence_after_needs_window_and_a_valid_mode(env):
    with pytest.raises(Exception, match="after= needs window="):
        server.sequence([{"do": "key", "keys": "a"}], after="change")
    with pytest.raises(Exception, match="after must be"):
        server.sequence([{"do": "key", "keys": "a"}], window="app", after="yes")
    assert env["typed"] == []


def test_wait_after_change_compares_to_the_start(env):
    env["frames"] = [page(), page(button=True)]
    out = server.wait("stable", window="app", after="change")
    assert isinstance(out, str) and "screen: changed 121x41 at 500,350" in out


def test_wait_after_shot_and_map(env):
    env["frames"] = [page(), page(button=True)]
    out = server.wait("title", text="x", window="app", after="shot")
    assert isinstance(out, list) and isinstance(out[1], server.Image) and "screen: changed" in out[0]


def test_wait_after_json_adds_screen_without_image(env):
    env["frames"] = [page(), page(button=True)]
    out = server.wait("stable", window="app", format="json", after="shot")
    out = json.loads(out)
    assert out["ok"] and out["screen"]["box"] == [500, 350, 121, 41] and "shot" not in out


def test_wait_after_needs_window_and_a_valid_mode(env):
    with pytest.raises(Exception, match="after= needs window="):
        server.wait("stable", after="change")
    with pytest.raises(Exception, match="after must be"):
        server.wait("stable", window="app", after="yes")
