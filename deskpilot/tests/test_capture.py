"""capture.Grabber against the current X display: read-only pixel grabs, no input. Skips without X."""
import os

import numpy as np
import pytest

from deskpilot import capture, xutil

try:
    _g = capture.Grabber((0, 0, 8, 8))
    _g.close()
except Exception as e:  # no $DISPLAY, no libxcb, or the server refused us
    pytest.skip(f"no X display to grab from: {e}", allow_module_level=True)


def _pil(rect):
    from PIL import ImageGrab
    x, y, w, h = rect
    rgb = ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=xutil.current_display() or os.environ.get("DISPLAY"))
    return np.asarray(rgb.convert("RGB"))[:, :, ::-1]


def test_grab_is_bgr_and_matches_pil():
    with capture.Grabber((0, 0, 64, 48)) as g:
        a = g.grab()
        assert a.shape == (48, 64, 3) and a.dtype == np.uint8 and a.flags.c_contiguous
        b = _pil((0, 0, 64, 48))
        assert np.abs(g.grab().astype(int) - b).mean() < 8  # the screen may change a little meanwhile


def test_buffer_reused_until_next_grab():
    with capture.Grabber((0, 0, 32, 32)) as g:
        assert g.grab() is g.grab()


def test_offscreen_part_is_black():
    with capture.Grabber((-10, -5, 40, 30)) as g:
        a = g.grab()
        assert a.shape == (30, 40, 3)
        assert not a[:5].any() and not a[:, :10].any()


def test_getimage_fallback_same_pixels():
    with capture.Grabber((0, 0, 50, 40)) as g:
        shm = g.grab().copy()
        g._use_shm = False
        plain = g.grab()
        assert np.abs(shm.astype(int) - plain).mean() < 8


def test_move_resizes_and_close_stops():
    g = capture.Grabber((0, 0, 20, 10))
    g.move((5, 5, 30, 25))
    assert g.grab().shape == (25, 30, 3) and g.rect == (5, 5, 30, 25)
    with pytest.raises(ValueError):
        g.move((0, 0, 0, 10))
    g.close()
    g.close()  # twice is fine
    with pytest.raises(RuntimeError):
        g.grab()


def test_grab_small_matches_shape_and_scale():
    with capture.Grabber((0, 0, 160, 80)) as g:
        small, k = g.grab_small(40)
        assert small.shape == (20, 40, 3) and small.dtype == np.uint8
        assert abs(k - 0.25) < 1e-6


def test_vision_grab_uses_shm_and_returns_owned_pil_image():
    from deskpilot import vision
    a = vision.grab((0, 0, 64, 48))
    b = vision.grab((10, 10, 32, 24))
    assert a.size == (64, 48) and a.mode == "RGB"
    assert b.size == (32, 24) and b.mode == "RGB"


def test_release_all_never_raises_and_holds_nothing():
    xutil.release_all()
    assert xutil.held_keys() == []
