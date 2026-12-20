"""vision.match() / locate(): exact text first; fuzzy hits only for OCR look-alikes. No display needed."""
from deskpilot import vision


def lines(*texts):
    return [(10, 10 + 20 * i, t) for i, t in enumerate(texts)]


def test_exact_substring_first():
    got = vision.match(lines("5ave as", "Save"), "Save")
    assert [t[2] for t in got] == ["Save"]


def test_different_digit_never_matches():
    assert vision.match(lines("Result for quokka1x"), "Result for quokka2x") == []
    assert vision.match(lines("Result for quokka1x"), "quokka7x") == []


def test_different_letter_never_matches():
    assert vision.match(lines("Delta settings"), "Delete settings") == []
    assert vision.match(lines("git status"), "get status") == []


def test_ocr_lookalikes_match():
    for shown, find in [("Result for quokkalx", "quokka1x"), ("C0nfig", "Config"), ("rnodule loaded", "module"),
                        ("c1ose tab", "Close"), ("5ettings", "Settings"), ("B0OK 8", "book b"),
                        ("|nbox (3)", "Inbox"), ("Fi1e saved.", "file saved"), ("Ioad", "load"),
                        ("vvorld", "world"), ("clone", "done")]:
        assert vision.match(lines(shown), find), (shown, find)


def test_t_l_lookalike_but_not_other_digits():
    assert [t[2] for t in vision.match(lines("$ gil status --short"), "git status")] == ["$ gil status --short"]
    assert vision.match(lines("Result for quokka1x"), "Result for quokka2x") == []
    assert vision.match(lines("Result for quokkatx"), "Result for quokka2x") == []


def test_short_finds_are_exact_only():
    assert vision.match(lines("o"), "0") == []
    assert vision.match(lines("I1l"), "lil") == []


def test_misread_rule():
    assert vision._misread("settings", "5ettings")
    assert vision._misread("git status", "g1t status")
    assert not vision._misread("quokka2x", "quokka1x")
    assert not vision._misread("delete", "deleted")
    assert vision._misread("git status", "gil status")


def _with_words(texts):
    ls = lines(*texts)
    vision._last_words = {ln: [(ln[0] + 40 * k, ln[1], 30, 12, w) for k, w in enumerate(ln[2].split())]
                          for ln in ls}
    return ls


def test_locate_fuzzy_follows_the_rule():
    ls = _with_words(["C1ose", "Open"])
    assert vision.locate(ls, "Close")[2] == "C1ose"
    ls = _with_words(["quokka1x", "Open"])
    try:
        vision.locate(ls, "quokka2x")
    except RuntimeError as e:
        assert "no text matching" in str(e)
    else:
        raise AssertionError("quokka2x located in quokka1x")
