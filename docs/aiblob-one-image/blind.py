"""Blind-read test for one-image app explanations.

Run with:  uv run --with anthropic python blind.py <command> ...
Commands: lint, read, grade, round, baseline, models, panel, summarize (see BLIND.md).
"""
import argparse
import base64
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Literal

import anthropic
from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
ENV_FILE = HERE.parents[1] / ".env"
SCRATCH = Path(os.environ.get("BLIND_SCRATCH", "/tmp/claude-1000/s/176561046379/scratchpad/blind"))
READER_MODEL = "claude-sonnet-5-5"
GRADER_MODEL = "claude-opus-5-5"
# USD per million tokens (input, output); first-party API rates.
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0), "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0), "claude-opus-4-7": (5.0, 25.0), "claude-opus-4-6": (5.0, 25.0),
    "claude-opus-4-5": (5.0, 25.0), "claude-sonnet-4-6": (3.0, 15.0), "claude-haiku-4-5": (1.0, 5.0),
}
MAX_RETRIES = 2  # SDK retries (429/529/5xx, honouring retry-after); panel raises it
READER_EFFORT = "medium"  # panel readers: look, do not deliberate (default on Opus 5.5 / Haiku 5.5)
EXCLUDED_FAMILIES = ("fable", "mythos")
STRONG_RE = re.compile(r"^claude-(opus|sonnet)-5(-|$)")  # top-tier current models; the rest are "weaker"
# Models that take the server-side refusal fallback ("default" routing).
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
CRITERIA = ["purpose", "users_and_interaction", "how_to_run", "entry_to_exit",
            "parts_and_roles", "own_vs_external", "rules", "breaks"]

# ---------------------------------------------------------------- schemas

Level = Literal["low", "medium", "high"]


class Part(BaseModel):
    name: str
    role: str


class OwnVsExternal(BaseModel):
    own: List[str]
    external: List[str]


class Break(BaseModel):
    what_fails: str
    what_stops_working: str


class Confidence(BaseModel):
    what_it_does: Level
    who_uses_it: Level
    how_to_start_it: Level
    how_to_interact: Level
    what_goes_in: Level
    what_comes_out: Level
    run_order: Level
    parts: Level
    own_vs_external: Level
    rules: Level
    how_it_breaks: Level


class Answers(BaseModel):
    what_it_does: str = Field(description="2-3 sentences, as exact as possible")
    who_uses_it: str
    how_to_start_it: str
    how_to_interact: str
    what_goes_in: str
    what_comes_out: str
    run_order: List[str] = Field(description="ordered steps from entry to exit")
    parts: List[Part]
    own_vs_external: OwnVsExternal
    rules: List[str] = Field(description="decisions or rules the app enforces")
    how_it_breaks: List[Break]
    confusing: List[str] = Field(description="what in the input was unclear, ambiguous or unreadable")
    confidence: Confidence


class Criterion(BaseModel):
    score: Literal[0, 1, 2, 3]
    reason: str = Field(description="one line")


class Scores(BaseModel):
    purpose: Criterion
    users_and_interaction: Criterion
    how_to_run: Criterion
    entry_to_exit: Criterion
    parts_and_roles: Criterion
    own_vs_external: Criterion
    rules: Criterion
    breaks: Criterion


class Grade(BaseModel):
    scores: Scores
    false_beliefs: List[str]
    missing: List[str] = Field(description="at most 6, most important first")


# Rubric "purpose": the great idea (what it is for, how to run and use it, why each component exists,
# endpoints, data model). Failures/breaks and thresholds are out of scope.
PURPOSE_CRITERIA = ["purpose", "users_and_interaction", "how_to_run", "entry_to_exit",
                    "component_reasons", "endpoints", "data_model", "own_vs_external"]


class Component(BaseModel):
    name: str
    why_it_exists: str


class Endpoint(BaseModel):
    way_in: str = Field(description="the entry point: an HTTP method and path, a command, an editor command or key, "
                                    "a hook or event, ...")
    what_it_does: str


class Record(BaseModel):
    name: str
    fields: List[str]


class PurposeConfidence(BaseModel):
    what_it_does: Level
    who_uses_it: Level
    how_to_start_it: Level
    how_to_interact: Level
    run_order: Level
    components: Level
    endpoints: Level
    data_model: Level
    own_vs_external: Level


class PurposeAnswers(BaseModel):
    what_it_does: str = Field(description="2-3 sentences, as exact as possible")
    who_uses_it: str
    how_to_start_it: str = Field(description="install, start, and run its tests")
    how_to_interact: str
    run_order: List[str] = Field(description="ordered steps from entry to exit")
    components: List[Component]
    endpoints: List[Endpoint]
    data_model: List[Record] = Field(description="the records/objects and their fields")
    own_vs_external: OwnVsExternal
    confusing: List[str] = Field(description="what in the input was unclear, ambiguous or unreadable")
    confidence: PurposeConfidence


class PurposeScores(BaseModel):
    purpose: Criterion
    users_and_interaction: Criterion
    how_to_run: Criterion
    entry_to_exit: Criterion
    component_reasons: Criterion
    endpoints: Criterion
    data_model: Criterion
    own_vs_external: Criterion


class PurposeGrade(BaseModel):
    scores: PurposeScores
    false_beliefs: List[str]
    missing: List[str] = Field(description="at most 6, most important first")


# ---------------------------------------------------------------- prompts

QUESTIONS = """Answer these questions:
- what_it_does: what the application does, in 2-3 sentences, as exact as possible.
- who_uses_it: who uses it.
- how_to_start_it: how to start it (commands, addresses, steps).
- how_to_interact: how a user interacts with it once it runs.
- what_goes_in: what goes into it.
- what_comes_out: what comes out of it.
- run_order: the ordered steps from entry to exit.
- parts: its parts, each with a name and its role.
- own_vs_external: which parts belong to the app itself (own) and which are outside things it relies on (external).
- rules: the decisions or rules the app enforces.
- how_it_breaks: what can fail, and what stops working when it does.
- confusing: what was unclear, ambiguous or unreadable.
- confidence: low, medium or high for each answer."""

READ_INTRO = """You are shown one image and know nothing else. The image explains one software application.
Answer from the image alone. Do not guess beyond it: where the image does not show something, write "cannot tell" (in a list, a single item "cannot tell").

"""

# Large-figure mode: the same intro, plus one sentence on what the images are (never how to read them).
READ_INTRO_TILES = """You are shown one figure and know nothing else. The figure explains one software application. The first image is the whole figure; the other images are close-ups of it, in reading order.
Answer from the figure alone. Do not guess beyond it: where the figure does not show something, write "cannot tell" (in a list, a single item "cannot tell").

"""

PURPOSE_QUESTIONS = """Answer these questions:
- what_it_does: what the application does and what it is for, in 2-3 sentences, as exact as possible.
- who_uses_it: who uses it.
- how_to_start_it: how to install and start it, and how to run its tests (commands, addresses, steps).
- how_to_interact: how a user interacts with it once it runs.
- run_order: the ordered steps from entry to exit.
- components: its components, each with its name and why it exists.
- endpoints: every way into the application (its entry points: HTTP routes with method and path, command-line commands, editor commands or keymaps, hook or event handlers, ...), each with what it does.
- data_model: the records or objects it keeps or passes around, each with its name and its fields.
- own_vs_external: which parts belong to the app itself (own) and which are outside things it relies on (external).
- confusing: what was unclear, ambiguous or unreadable.
- confidence: low, medium or high for each answer."""


# Frames mode: the images are the frames of one figure, in order (and nothing about how to read them).
READ_INTRO_FRAMES = """You are shown one figure and know nothing else. The figure explains one software application. The images are the frames of the figure, in order.
Answer from the figure alone. Do not guess beyond it: where the figure does not show something, write "cannot tell" (in a list, a single item "cannot tell").

"""


def read_prompt(key_text=None, rubric="full", view="single"):
    """The reader prompt; a reading key (general grammar only) goes before the questions."""
    questions = RUBRICS[rubric]["questions"]
    intro = {"tiles": READ_INTRO_TILES, "frames": READ_INTRO_FRAMES}.get(view, READ_INTRO)
    if not key_text:
        return intro + questions
    return intro + "How to read this kind of figure:\n" + key_text.strip() + "\n\n" + questions

JSON_FALLBACK = """

Reply with one JSON object only, no other text and no code fence, matching this JSON schema:
{schema}"""

BASELINE_PROMPT = """You are shown only the title of one software application and know nothing else.
Title: "{title}"
Answer from the title alone. Do not guess beyond it: where the title does not tell you something, write "cannot tell" (in a list, a single item "cannot tell").

""" + QUESTIONS

GRADE_PROMPT = """You grade how well a reader understood an application. The reader saw only an image; you see the fact sheet (the answer key) and the reader's answers, not the image.

<fact_sheet>
{facts}
</fact_sheet>

<reader_answers>
{answers}
</reader_answers>

Score each criterion 0-3: 0 = absent or wrong, 1 = vague, 2 = mostly right, 3 = exact. Give a one-line reason.
- purpose: what the app does and why (reader fields what_it_does, what_goes_in, what_comes_out).
- users_and_interaction: who uses it and how they interact (who_uses_it, how_to_interact).
- how_to_run: how to install and start it (how_to_start_it).
- entry_to_exit: the run order from entry to exit (run_order).
- parts_and_roles: the parts and their roles (parts).
- own_vs_external: what is the app's own vs external (own_vs_external).
- rules: the rules and decisions it enforces (rules).
- breaks: what fails and what stops working (how_it_breaks).
"cannot tell" scores 0 but is NOT a false belief.
false_beliefs: things the reader stated that the fact sheet contradicts (quote or paraphrase the reader, then the fact). Empty if none.
missing: the most important facts the reader did not get, at most 6, most important first."""

PURPOSE_GRADE_PROMPT = """You grade how well a reader understood an application. The reader saw only an image; you see the fact sheet (the answer key) and the reader's answers, not the image.

<fact_sheet>
{facts}
</fact_sheet>

<reader_answers>
{answers}
</reader_answers>

This rubric measures the app's great idea: what it is for, how to run and use it, why each component exists, its entry points and its data model. Failures, ways it breaks, error responses, limits and thresholds (counts, length caps, time windows) are OUT OF SCOPE for this rubric: do not score them, and never list them under missing, even where the fact sheet describes them.

Score each criterion 0-3: 0 = absent or wrong, 1 = vague, 2 = mostly right, 3 = exact. Give a one-line reason.
- purpose: what the app does and what it is for (what_it_does).
- users_and_interaction: who uses it and how they interact (who_uses_it, how_to_interact).
- how_to_run: how to install and start it and how to run its tests (how_to_start_it).
- entry_to_exit: the run order from entry to exit (run_order).
- component_reasons: for the components the fact sheet lists, is each one's reason for existing right? Judge coverage (how many of them the reader names) and accuracy (whether each reason is right) (components).
- endpoints: each entry point the fact sheet lists (HTTP routes with method and path, command-line commands, editor commands or keymaps, hook events, ...) and its effect; judge coverage and accuracy (endpoints).
- data_model: the records or objects and their fields; judge coverage and accuracy (data_model).
- own_vs_external: what is the app's own vs external (own_vs_external).
"cannot tell" scores 0 but is NOT a false belief.
false_beliefs: things the reader stated that the fact sheet contradicts (quote or paraphrase the reader, then the fact). Empty if none.
missing: the most important in-scope facts the reader did not get, at most 6, most important first."""

RUBRICS = {
    "full": {"answers": Answers, "grade": Grade, "questions": QUESTIONS, "grade_prompt": GRADE_PROMPT,
             "criteria": CRITERIA},
    "purpose": {"answers": PurposeAnswers, "grade": PurposeGrade, "questions": PURPOSE_QUESTIONS,
                "grade_prompt": PURPOSE_GRADE_PROMPT, "criteria": PURPOSE_CRITERIA},
}


def rubric_of(doc):
    """Rubric a result was made with; results from before rubrics existed are 'full'."""
    return doc.get("meta", {}).get("rubric") or doc.get("rubric") or "full"

# ---------------------------------------------------------------- API


def client():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key and ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line.startswith("ANTHROPIC_API_KEY="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    kw = {"max_retries": MAX_RETRIES}
    return anthropic.Anthropic(api_key=key, **kw) if key else anthropic.Anthropic(**kw)


def price(model):
    """(input, output) USD/MTok; dated snapshot ids (claude-x-y-2025...) match their alias."""
    for k in sorted(PRICES, key=len, reverse=True):
        if model == k or model.startswith(k + "-2"):
            return PRICES[k]
    return (0.0, 0.0)


def usage_meta(model, resp):
    u = resp.usage
    served = resp.model
    pin, pout = price(served) if price(served) != (0.0, 0.0) else price(model)
    cw, cr = u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0
    cost = (u.input_tokens * pin + cw * pin * 1.25 + cr * pin * 0.1 + u.output_tokens * pout) / 1e6
    meta = {"model": model, "served_by": served, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "cache_write_tokens": cw, "cache_read_tokens": cr, "cost_usd": round(cost, 5),
            "stop_reason": resp.stop_reason, "request_id": resp._request_id}
    if pin == 0.0:
        meta["price_unknown"] = True
    print(f"  [{served}] in={u.input_tokens} out={u.output_tokens} cache_w={cw} cache_r={cr} ~${cost:.4f}")
    return meta


def call(model, content, schema, effort=None):
    """One structured-output call. Returns (parsed dict, meta dict)."""
    kwargs = {}
    if model in FALLBACK_MODELS:
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if effort:
        kwargs["output_config"] = {"effort": effort}
    resp = client().beta.messages.parse(
        model=model, max_tokens=16000, messages=[{"role": "user", "content": content}],
        output_format=schema, **kwargs)
    meta = usage_meta(model, resp)
    if resp.stop_reason == "refusal":
        d = resp.stop_details
        sys.exit(f"refused: category={getattr(d, 'category', None)} {getattr(d, 'explanation', '')}")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        sys.exit(f"no structured output (stop_reason={resp.stop_reason})")
    return resp.parsed_output.model_dump(), meta


class NoAnswer(Exception):
    def __init__(self, msg, cost=0.0):
        super().__init__(msg)
        self.cost = cost


def check_stop(resp, cost):
    if resp.stop_reason == "refusal":
        d = resp.stop_details
        raise NoAnswer(f"refused: category={getattr(d, 'category', None)} {getattr(d, 'explanation', '')}", cost)
    if resp.stop_reason == "max_tokens":
        raise NoAnswer("hit max_tokens", cost)


def call_reader(content, info, schema=Answers):
    """Panel reader: the model's own answer (no refusal fallback), its effort where it has one, structured
    outputs where it supports them, else JSON in the prompt with strict parsing and one retry."""
    c = client()
    kw = {"model": info["id"], "max_tokens": min(16000, info.get("max_tokens") or 16000)}
    if info.get("effort"):
        kw["output_config"] = {"effort": info["effort"]}
    if info.get("structured"):
        try:
            resp = c.beta.messages.parse(messages=[{"role": "user", "content": content}], output_format=schema, **kw)
            meta = usage_meta(info["id"], resp)
            check_stop(resp, meta["cost_usd"])
            if resp.parsed_output is None:
                raise NoAnswer(f"no structured output (stop_reason={resp.stop_reason})", meta["cost_usd"])
            meta["structured"] = True
            return resp.parsed_output.model_dump(), meta
        except anthropic.BadRequestError as e:
            reason = f"structured outputs rejected: {e.message}"
    else:
        reason = "Models API: structured_outputs not supported"
    text_part = {"type": "text", "text": content[-1]["text"] + JSON_FALLBACK.format(
        schema=json.dumps(schema.model_json_schema()))}
    msgs = [{"role": "user", "content": content[:-1] + [text_part]}]
    metas, err = [], ""
    for _ in range(2):
        resp = c.messages.create(messages=msgs, **kw)
        metas.append(usage_meta(info["id"], resp))
        cost = sum(m["cost_usd"] for m in metas)
        check_stop(resp, cost)
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        try:
            answers = schema.model_validate_json(body).model_dump()
        except ValueError as e:  # pydantic.ValidationError, including invalid JSON
            err = str(e)[:600]
            msgs += [{"role": "assistant", "content": text or "(empty)"},
                     {"role": "user", "content": f"That reply did not parse:\n{err}\nReply again with only the corrected JSON object."}]
            continue
        meta = dict(metas[-1])
        for k in ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens"):
            meta[k] = sum(m[k] for m in metas)
        meta.update(cost_usd=round(cost, 5), structured=False, fallback_reason=reason, attempts=len(metas),
                    request_id=[m["request_id"] for m in metas])
        return answers, meta
    raise NoAnswer(f"JSON fallback ({reason}) failed twice: {err}", sum(m["cost_usd"] for m in metas))


def cap(caps, *path):
    """capabilities[path...]['supported'] from the Models API, tolerant of dicts or objects."""
    for p in path:
        caps = caps.get(p) if isinstance(caps, dict) else getattr(caps, p, None)
        if caps is None:
            return False
    return bool(caps.get("supported") if isinstance(caps, dict) else getattr(caps, "supported", False))


def model_info(m):
    caps = m.capabilities or {}
    effort = READER_EFFORT if cap(caps, "effort") and cap(caps, "effort", READER_EFFORT) else None
    return {"id": m.id, "display_name": m.display_name, "max_tokens": getattr(m, "max_tokens", None),
            "image_input": cap(caps, "image_input"), "structured": cap(caps, "structured_outputs"),
            "effort": effort, "group": "strong" if STRONG_RE.match(m.id) else "weaker"}


# Chosen 2026-12-05 from 792 panel readings: the three readers whose answers overlap least, both in which
# questions they get right (per-question profile) and in the specific wrong beliefs and confusions they hold.
# Opus 5 ~ Opus 5.5, Opus 4.7 ~ 4.8 and Opus 4.5 ~ 4.6 pair up; Sonnet 4.6 and Haiku 5.5 sit in the middle of everyone.
DEFAULT_PANEL = ("claude-opus-5-5", "claude-sonnet-5", "claude-haiku-4-5-20251001")


def resolve_models(ids=None):
    """(panel, excluded). Default: every served model with image input, minus the Fable and Mythos families."""
    c = client()
    found, excluded = [], []
    if ids:
        for i in ids:
            try:
                found.append(c.models.retrieve(i))
            except anthropic.NotFoundError:
                excluded.append({"id": i, "why": "not served (404 from the Models API)"})
    else:
        for m in c.models.list():
            if any(f in f"{m.id} {m.display_name}".lower() for f in EXCLUDED_FAMILIES):
                excluded.append({"id": m.id, "why": "Fable/Mythos family (excluded by request)"})
            else:
                found.append(m)
    panel = []
    for m in found:
        info = model_info(m)
        if not info["image_input"]:
            excluded.append({"id": m.id, "why": "no image input (Models API)"})
        else:
            panel.append(info)
    return panel, excluded


def print_models(panel, excluded):
    print(f"panel models ({len(panel)}):")
    for i in panel:
        so = "structured" if i["structured"] else "JSON-in-prompt fallback"
        print(f"  {i['id']:<28} {i['display_name']:<20} {i['group']:<7} {so}, effort={i['effort'] or '(none)'}")
    for x in excluded:
        print(f"  excluded {x['id']}: {x['why']}")


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- lint

SIZE_RE = re.compile(r"font-size\s*:\s*([\d.]+)(px)?\s*(?:;|$)")
WORDY = re.compile(r"[A-Za-z0-9]")


def css_sizes(root):
    """Font sizes from <style>: {'.cls' or 'text'/'tspan': px}. Later rules win."""
    sizes = {}
    for st in root.iter():
        if st.tag.split("}")[-1] != "style" or not st.text:
            continue
        for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", st.text):
            m = SIZE_RE.search(body)
            if m:
                for s in sel.split(","):
                    sizes[s.strip()] = float(m.group(1))
    return sizes


def own_size(el, sizes):
    m = SIZE_RE.search(el.get("style", ""))
    if m:
        return float(m.group(1))
    fs = el.get("font-size")
    if fs and re.fullmatch(r"[\d.]+(px)?", fs.strip()):
        return float(fs.strip().rstrip("px"))
    for c in reversed(el.get("class", "").split()):
        if "." + c in sizes:
            return sizes["." + c]
    return sizes.get(el.tag.split("}")[-1])


def labels_of(svg_path):
    """Each <text> is split into labels at every <tspan> carrying x, y or dy (a new line)."""
    root = ET.parse(svg_path).getroot()
    sizes = css_sizes(root)
    labels = []
    texts = [t for t in root.iter() if t.tag.split("}")[-1] == "text"]
    for ti, t in enumerate(texts):
        cur = {"text": "", "classes": set(), "size": None}

        def flush():
            if cur["text"].strip():
                labels.append({"text": " ".join(cur["text"].split()), "classes": cur["classes"], "size": cur["size"],
                               "ti": ti})
            cur.update(text="", classes=set(), size=None)

        def add(s, classes, size):
            if s and s.strip():
                cur["text"] += s
                cur["classes"] |= classes
                if size is not None:
                    cur["size"] = size if cur["size"] is None else min(cur["size"], size)
            elif s:
                cur["text"] += s

        def walk(el, classes, size):
            classes = classes | set(el.get("class", "").split())
            size = own_size(el, sizes) or size
            if el.tag.split("}")[-1] == "tspan" and any(el.get(a) for a in ("x", "y", "dy")):
                flush()
            add(el.text, classes, size)
            for ch in el:
                walk(ch, classes, size)
                add(ch.tail, classes, size)

        walk(t, set(), None)
        flush()
    return labels


def nwords(s):
    return sum(1 for w in s.split() if WORDY.search(w))


def lint(svg_path):
    labels = labels_of(svg_path)
    bad = []
    titles = [lb for lb in labels if "title" in lb["classes"]]
    if len(titles) > 1:
        bad.append(("-", f"{len(titles)} title labels", "at most one title"))
    for i, lb in enumerate(labels, 1):
        s, w, lit = lb["text"], nwords(lb["text"]), "lit" in lb["classes"]
        if "title" in lb["classes"]:
            if w > 6:
                bad.append((i, s, f"title has {w} words (max 6)"))
        elif lit:
            if len(s.split()) > 6:
                bad.append((i, s, f"literal has {len(s.split())} tokens (max 6)"))
        elif w > 3:
            bad.append((i, s, f"{w} words (max 3)"))
        if not lit:
            if "→" in s or "=" in s:
                bad.append((i, s, "explains with → or ="))
            if re.search(r":(\s|$)", s):
                bad.append((i, s, "explains with ':'"))
            if w >= 2 and s.endswith(".") and not s.endswith(".."):
                bad.append((i, s, "sentence (ends with a period)"))
        if lb["size"] is not None and lb["size"] < 16:
            bad.append((i, s, f"font-size {lb['size']:g}px (min 16)"))
    total_words = sum(nwords(lb["text"]) for lb in labels)
    if frames_spec(svg_path):  # a frames figure: caps per frame, at what each frame shows
        for fr, nl, nw, fbad in lint_frames(svg_path, labels):
            bad += [(f"f{fr['step']}", fr.get("title", ""), why) for why in fbad]
        return labels, total_words, bad
    max_labels, max_words = caps(svg_path)
    if len(labels) > max_labels:
        bad.append(("-", f"{len(labels)} labels", f"at most {max_labels} labels"))
    if total_words > max_words:
        bad.append(("-", f"{total_words} words", f"at most {max_words} words"))
    return labels, total_words, bad


SCREEN_AREA = 1920 * 1200  # the round-4 frame: 30 labels and 80 words per screen of area


def caps(svg_path):
    """Global caps grow with area at the round-4 density (30 labels, 80 words per 1920x1200); never below them."""
    w, h = svg_size(svg_path)
    screens = max(1.0, w * h / SCREEN_AREA)
    return int(30 * screens), int(80 * screens)


def cmd_lint(a):
    if frames_spec(a.svg):
        labels = labels_of(a.svg)
        print(f"{'frame':<26} labels words  violations")
        nbad = 0
        for fr, nl, nw, fbad in lint_frames(a.svg, labels):
            print(f"{fr['step']:>2} {fr.get('title', ''):<23} {nl:>6} {nw:>5}  {len(fbad)}")
            for why in fbad:
                print(f"     - {why}")
            nbad += len(fbad)
        labels, words, bad = lint(a.svg)
        rest = [b for b in bad if not str(b[0]).startswith("f")]
        for i, s_, why in rest:
            print(f"{str(i):>4}  {s_[:48]:<48}  {why}")
        print(f"labels={len(labels)} words={words} frames={len(frames_spec(a.svg)['frames'])} violations={nbad + len(rest)}")
        return 1 if nbad or rest else 0
    labels, words, bad = lint(a.svg)
    if bad:
        print(f"{'#':>4}  {'label':<48}  violation")
        for i, s, why in bad:
            print(f"{str(i):>4}  {(s[:45] + '...') if len(s) > 48 else s:<48}  {why}")
    ml, mw = caps(a.svg)
    w, h = svg_size(a.svg)
    print(f"size={w}x{h} labels={len(labels)}/{ml} words={words}/{mw} violations={len(bad)}")
    return 1 if bad else 0


# ---------------------------------------------------------------- read / grade / render


# ---------------------------------------------------------------- large-figure mode (overview + tiles)
# Image limits, from https://platform.claude.com/docs/en/build-with-claude/vision (read 2026-12-05):
# - "Claude 4.7 and later models": high-resolution tier, 2,576 px long edge and 4,784 visual tokens;
#   all other models (Haiku 4.5, Opus/Sonnet 4.6 and older): standard tier, 1,568 px and 1,568 visual tokens.
# - visual tokens = ceil(w/28) * ceil(h/28); a larger image is downscaled (aspect kept) to the largest size inside both limits.
# - per request: 600 images (100 on 200k-context models such as Haiku 4.5); with more than 20 images a stricter
#   per-image dimension limit applies (the docs: keep both sides <= 3,000 px or send <= 20 images; we use 2,000 px);
#   10 MB per image (base64); 128 MB per request (first-party API).
VISION_TIERS = {"high": (2576, 4784), "standard": (1568, 1568)}
STANDARD_VISION_RE = re.compile(r"^claude-(3|haiku-4-5|(opus|sonnet)-4(-[0-6])?($|-20\d{6}))")
# One eye-sized chunk for every reader: 1200x750 px (5/8 of the old 1920x1200 frame, a 2x2 grid of it), read
# natively by both tiers (1,161 visual tokens; standard tier allows 1,568), so 16 px labels stay 16 px.
TILE_PX = (1200, 750)
TILE_OVERLAP = 96  # px of the chunk shared with its neighbour (8%)
FEW_IMAGES = 20  # up to here any size within the tier; above it every image <= MANY_IMAGES_EDGE
MANY_IMAGES_EDGE = 2000
MAX_IMAGES = 100  # the lower per-request image cap (200k-context models)
MAX_IMAGE_B64 = 10 * 1024 * 1024
MAX_REQUEST_B64 = 100 * 1024 * 1024  # under the 128 MB request cap, leaving room for the prompt


def vision_tier(model):
    return "standard" if STANDARD_VISION_RE.match(model) else "high"


def vtokens(w, h):
    return -(-w // 28) * -(-h // 28)


def fit_native(w, h, tier):
    """Largest (w, h) with the same aspect that the tier reads without downscaling."""
    long_edge, max_tok = VISION_TIERS[tier]
    k = min(1.0, long_edge / max(w, h))
    while vtokens(max(1, int(w * k)), max(1, int(h * k))) > max_tok:
        k *= 0.995
    return max(1, int(w * k)), max(1, int(h * k))


def spans(total, tile, overlap):
    """(starts, size): the fewest chunks of at most `tile` px covering [0, total), each sized so that neighbours share
    exactly `overlap` px."""
    if total <= tile:
        return [0], total
    n = -(-(total - overlap) // (tile - overlap))
    size = -(-(total + (n - 1) * overlap) // n)
    return [min(i * (size - overlap), total - size) for i in range(n)], size


def tiled_images(png, tier):
    """[(PIL image, box)]: the overview (whole figure fitted to the tier's limit) then eye-sized chunks at full
    resolution, rows top to bottom, each row left to right. More than FEW_IMAGES images only when every image fits
    MANY_IMAGES_EDGE; if the chunks still do not fit the image cap, the figure is scaled down until they do."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(png).convert("RGB")
    W, H = im.size
    ow, oh = fit_native(W, H, tier)
    cap = (MAX_IMAGES if max(TILE_PX) <= MANY_IMAGES_EDGE else FEW_IMAGES) - 1
    scale = 1.0
    while True:
        sw, sh = round(W * scale), round(H * scale)
        (xs, tw), (ys, th) = spans(sw, TILE_PX[0], TILE_OVERLAP), spans(sh, TILE_PX[1], TILE_OVERLAP)
        if len(xs) * len(ys) <= cap:
            break
        scale *= 0.95
    if len(xs) * len(ys) + 1 > FEW_IMAGES and max(ow, oh) > MANY_IMAGES_EDGE:
        k = MANY_IMAGES_EDGE / max(ow, oh)
        ow, oh = int(ow * k), int(oh * k)
    big = im if scale == 1.0 else im.resize((sw, sh), Image.LANCZOS)
    out = [(im if (ow, oh) == (W, H) else im.resize((ow, oh), Image.LANCZOS), (0, 0, W, H))]
    for y in ys:
        for x in xs:
            box = (x, y, min(x + tw, sw), min(y + th, sh))
            out.append((big.crop(box), tuple(round(v / scale) for v in box)))
    meta = {"view": "tiles", "tier": tier, "image_px": [W, H], "overview_px": [ow, oh], "tile_px": [tw, th],
            "tile_overlap_px": TILE_OVERLAP, "tile_scale": round(scale, 4), "grid": [len(ys), len(xs)],
            "tiles": len(out) - 1, "images": len(out), "tile_boxes": [b for _, b in out[1:]],
            "visual_tokens": sum(vtokens(*i.size) for i, _ in out)}
    return [i for i, _ in out], meta


# ---------------------------------------------------------------- frames view (a walkthrough of designed views)
# The SVG declares its frames in <metadata id="frames"> as JSON:
#   {"extras": {"highlight": true, "title": true, "trace": true}, "dim": 0.16, "faint": 0.14,
#    "frames": [{"step": 1, "title": "Run it", "rect": [x, y, w, h]}, ...]}
# Elements carry data-steps="3 5" (the steps that light them) and roads data-road="k" (the step that traces them).
# For frame n: viewBox = rect; with highlight, [data-steps] not naming n are dimmed to `dim`; with trace, roads of
# steps > n are faint; with title, a badge with the frame's position (1, 2, ...) and its title (<= 3 words) sits in
# the frame's top-left corner. Step ids only need to grow with the frame order (a dropped frame leaves no gap).
# Each frame is rendered by headless Chrome (Playwright) at the largest size inside the reader tier's native limits,
# long edge <= 1920: a 16:10 frame is 1920x1200 for the high tier and 1372x857 for the standard tier.
FRAME_LONG = 1920
FRAME_LIT_MIN = 0.5  # effective opacity from which a label counts as visible in a frame (dimmed context is below it)
_FRAMES_CACHE, _FRAMES_LOCK = {}, threading.Lock()

APPLY_JS = """({rect, n, no, ow, oh, dim, faint, ex, title, steps}) => {
  const NS = 'http://www.w3.org/2000/svg', svg = document.documentElement;
  svg.setAttribute('viewBox', rect.join(' ')); svg.setAttribute('width', ow); svg.setAttribute('height', oh);
  svg.setAttribute('preserveAspectRatio', 'xMidYMid slice');
  let st = document.getElementById('framestyle');
  if (!st) { st = document.createElementNS(NS, 'style'); st.id = 'framestyle'; svg.appendChild(st); }
  let css = '';
  if (ex.highlight) css += `[data-steps]{opacity:${dim}} [data-steps~="${n}"]{opacity:1}`;
  if (ex.trace) {
    css += `[data-road]{opacity:${faint}}`;
    const done = steps.filter(s => s <= n).map(s => `[data-road="${s}"]`);
    if (done.length) css += done.join(',') + '{opacity:1}';
  }
  st.textContent = css;
  let g = document.getElementById('frametitle'); if (g) g.remove();
  if (ex.title && title) {
    const k = rect[2] / ow, x = rect[0] + 22 * k, y = rect[1] + 22 * k, h = 76 * k;
    const w = h + 30 * k + title.length * 25 * k;
    g = document.createElementNS(NS, 'g'); g.id = 'frametitle';
    g.innerHTML = `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${14 * k}" fill="#05090c" fill-opacity=".92" stroke="#fff1c2" stroke-width="${3 * k}"/>`
      + `<circle cx="${x + h / 2}" cy="${y + h / 2}" r="${h * .36}" fill="#fff1c2"/>`
      + `<text class="frameno" x="${x + h / 2}" y="${y + h / 2 + 14 * k}" font-size="${40 * k}" font-weight="700" fill="#05090c" text-anchor="middle">${no}</text>`
      + `<text class="frametitle" x="${x + h + 8 * k}" y="${y + h / 2 + 15 * k}" font-size="${44 * k}" font-weight="700" fill="#fff1c2">${title}</text>`;
    svg.appendChild(g);
  }
}"""

MEASURE_JS = """({n, ow, oh, rect}) => {
  const sc = ow / rect[2];
  const eff = el => { let o = 1; for (let e = el; e && e.nodeType === 1; e = e.parentNode) o *= parseFloat(getComputedStyle(e).opacity || 1); return o; };
  const box = el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const texts = [...document.querySelectorAll('text')].filter(t => !t.closest('#frametitle')).map(t => ({
    box: box(t), op: eff(t),
    px: Math.min(...[t, ...t.querySelectorAll('tspan')].map(e => parseFloat(getComputedStyle(e).fontSize))) * sc}));
  const lit = [...document.querySelectorAll(`[data-steps~="${n}"] text, [data-steps~="${n}"] image`)]
    .map(e => ({tag: e.tagName, box: box(e), txt: (e.textContent || '').trim().slice(0, 40)}));
  return {texts, lit};
}"""


def frames_spec(svg):
    """The frames JSON of an SVG (<metadata id="frames">), or None."""
    for el in ET.parse(svg).getroot().iter():
        if el.tag.split("}")[-1] == "metadata" and el.get("id") == "frames":
            return json.loads(el.text)
    return None


def frame_out(w, h, tier):
    """Output size of a frame rect: long edge <= FRAME_LONG, inside the tier's native limits (no downscale by the API)."""
    long_edge, max_tok = VISION_TIERS[tier]
    k = min(long_edge, FRAME_LONG) / max(w, h)
    while vtokens(int(w * k), int(h * k)) > max_tok:
        k *= 0.995
    return int(w * k), int(h * k)


def with_frames(svg, tier, fn):
    """Open the SVG once in headless Chrome and call fn(page, frame, n, ow, oh) with each frame applied, in order."""
    from playwright.sync_api import sync_playwright
    spec = frames_spec(svg)
    ex = {"highlight": True, "title": True, "trace": True, **spec.get("extras", {})}
    steps = sorted({f["step"] for f in spec["frames"]})
    out = []
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        try:
            pg = br.new_page(viewport={"width": 800, "height": 500})
            pg.set_default_timeout(300000)
            pg.goto(Path(svg).resolve().as_uri(), wait_until="load")
            for no, fr in enumerate(spec["frames"], 1):
                ow, oh = frame_out(fr["rect"][2], fr["rect"][3], tier)
                pg.set_viewport_size({"width": ow, "height": oh})
                pg.evaluate(APPLY_JS, {"rect": fr["rect"], "n": fr["step"], "no": no, "ow": ow, "oh": oh, "dim": spec.get("dim", .16),
                                       "faint": spec.get("faint", .14), "ex": ex, "title": fr.get("title", ""), "steps": steps})
                pg.wait_for_timeout(150)
                out.append(fn(pg, fr, fr["step"], ow, oh))
        finally:
            br.close()
    return out, ex


def render_frames(svg, tier):
    """[(png bytes, frame meta)] for one tier, cached per (svg, tier) so a panel renders each tier once."""
    key = (str(Path(svg).resolve()), Path(svg).stat().st_mtime, tier)
    with _FRAMES_LOCK:
        if key not in _FRAMES_CACHE:
            shots, ex = with_frames(svg, tier, lambda pg, fr, n, ow, oh: (
                pg.screenshot(clip={"x": 0, "y": 0, "width": ow, "height": oh}),
                {"step": n, "title": fr.get("title", ""), "rect": fr["rect"], "px": [ow, oh],
                 "scale": round(ow / fr["rect"][2], 4)}))
            _FRAMES_CACHE[key] = (shots, ex)
        return _FRAMES_CACHE[key]


def frame_blocks(svg, tier):
    shots, ex = render_frames(svg, tier)
    datas = [base64.standard_b64encode(png).decode() for png, _ in shots]
    if max(len(d) for d in datas) > MAX_IMAGE_B64 or sum(len(d) for d in datas) > MAX_REQUEST_B64:
        sys.exit("frames exceed the per-image or per-request size limit")
    frames = [m for _, m in shots]
    meta = {"view": "frames", "tier": tier, "frames": len(frames), "images": len(frames), "extras": ex,
            "frame_list": frames, "visual_tokens": sum(vtokens(*m["px"]) for m in frames),
            "request_mb": round(sum(len(d) for d in datas) / 1e6, 2)}
    print(f"  frames: {tier} tier, {len(frames)} frames, ~{meta['visual_tokens']} visual tokens, {meta['request_mb']} MB")
    return [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": d}} for d in datas], meta


def lint_frames(svg_path, labels, tier="standard"):
    """Per frame, at the smallest reader tier's output: names-only caps (30 labels, 80 words) over the visible labels
    (inside the frame, effective opacity >= FRAME_LIT_MIN), rendered size >= 16 px, frame title <= 3 words, and no
    highlighted label or capture cut by the frame's edge. Returns [(frame, n_labels, n_words, [violations])]."""
    by_ti = {}
    for lb in labels:
        by_ti.setdefault(lb["ti"], []).append(lb)

    def measure(pg, fr, n, ow, oh):
        m = pg.evaluate(MEASURE_JS, {"n": n, "ow": ow, "oh": oh, "rect": fr["rect"]})
        return fr, ow, oh, m
    results, _ = with_frames(svg_path, tier, measure)
    out = []
    for fr, ow, oh, m in results:
        bad, vis = [], []
        for ti, t in enumerate(m["texts"]):
            l, tp, r, b = t["box"]
            area = max(1e-6, (r - l) * (b - tp))
            inside = max(0, min(r, ow) - max(l, 0)) * max(0, min(b, oh) - max(tp, 0))
            if inside / area >= .5 and t["op"] >= FRAME_LIT_MIN:
                for lb in by_ti.get(ti, []):
                    vis.append(lb)
                    if t["px"] < 16 - 1e-6:
                        bad.append(f"'{lb['text'][:30]}' renders at {t['px']:.1f}px (min 16)")
        for e in m["lit"]:
            l, tp, r, b = e["box"]
            touches = r > 0 and b > 0 and l < ow and tp < oh and r > l and b > tp
            if touches and (l < -1 or tp < -1 or r > ow + 1 or b > oh + 1):
                bad.append(f"highlighted {e['tag']} cut by the frame edge ('{e['txt']}' at "
                           f"{[round(v) for v in e['box']]} in {ow}x{oh})")
        words = sum(nwords(lb["text"]) for lb in vis)
        if len(vis) > 30:
            bad.append(f"{len(vis)} visible labels (max 30)")
        if words > 80:
            bad.append(f"{words} visible words (max 80)")
        if nwords(fr.get("title", "")) > 3:
            bad.append(f"frame title '{fr['title']}' has more than 3 words")
        out.append((fr, len(vis), words, bad))
    return out


def png_b64(im):
    import io
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return base64.standard_b64encode(buf.getvalue()).decode()


def image_blocks(png, model, view):
    """Image content blocks plus view metadata. single: the PNG as is (the original behaviour). frames: `png` is the SVG."""
    if view == "frames":
        return frame_blocks(png, vision_tier(model))
    if view == "single":
        SCRATCH.mkdir(parents=True, exist_ok=True)
        tmp = SCRATCH / f"{uuid.uuid4().hex}.png"
        shutil.copyfile(png, tmp)
        try:
            data = base64.standard_b64encode(tmp.read_bytes()).decode()
        finally:
            tmp.unlink()
        return [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}], {"view": "single", "tiles": 0}
    ims, meta = tiled_images(png, vision_tier(model))
    datas = [png_b64(i) for i in ims]
    if max(len(d) for d in datas) > MAX_IMAGE_B64:
        sys.exit(f"an image is {max(len(d) for d in datas) / 1e6:.1f} MB base64 (limit 10 MB)")
    if sum(len(d) for d in datas) > MAX_REQUEST_B64:
        sys.exit(f"images total {sum(len(d) for d in datas) / 1e6:.1f} MB base64 (kept under 100 MB)")
    meta["request_mb"] = round(sum(len(d) for d in datas) / 1e6, 2)
    print(f"  tiles: {meta['tier']} tier, figure {meta['image_px'][0]}x{meta['image_px'][1]}, overview "
          f"{meta['overview_px'][0]}x{meta['overview_px'][1]}, {meta['tiles']} tiles {meta.get('grid', '')} "
          f"at scale {meta.get('tile_scale', 1.0)}, ~{meta['visual_tokens']} visual tokens, {meta['request_mb']} MB")
    return [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": d}} for d in datas], meta


def do_read(png, model, key=None, info=None, rubric="full", view="single"):
    """key: path of a reading key (reader prompt only, never the grader). info: panel model info -> call_reader.
    view: single = the PNG as one image (default); tiles = overview + close-ups for figures larger than one screen."""
    images, vmeta = image_blocks(png, info["id"] if info else model, view)
    key_text = Path(key).read_text() if key else None
    content = images + [{"type": "text", "text": read_prompt(key_text, rubric, view)}]
    print("read:")
    schema = RUBRICS[rubric]["answers"]
    answers, meta = call_reader(content, info, schema) if info else call(model, content, schema)
    doc = {"answers": answers, "meta": {"reader": meta, "cost_usd": meta["cost_usd"], "rubric": rubric}}
    doc["meta"]["view"] = vmeta
    if key:
        doc["meta"]["key"] = str(key)
    return doc


def do_grade(answers_doc, facts_md, model, rubric="full"):
    if rubric_of(answers_doc) != rubric:
        sys.exit(f"answers were read with rubric '{rubric_of(answers_doc)}', not '{rubric}'")
    r = RUBRICS[rubric]
    print("grade:")
    prompt = r["grade_prompt"].format(facts=Path(facts_md).read_text(),
                                      answers=json.dumps(answers_doc["answers"], indent=2, ensure_ascii=False))
    g, meta = call(model, prompt, r["grade"], effort="high")
    g["missing"] = g["missing"][:6]
    g["total"] = sum(g["scores"][c]["score"] for c in r["criteria"])
    reader_cost = answers_doc.get("meta", {}).get("cost_usd", 0.0)
    g["meta"] = {"grader": meta, "reader_cost_usd": reader_cost,
                 "cost_usd": round(reader_cost + meta["cost_usd"], 5), "rubric": rubric}
    return g


def summary(score, answers_doc):
    s = score["scores"]
    print(f"\nTOTAL {score['total']}/24 (rubric {rubric_of(score)})   cost ~${score['meta']['cost_usd']:.4f}")
    for c in RUBRICS[rubric_of(score)]["criteria"]:
        print(f"  {c:<22} {s[c]['score']}  {s[c]['reason']}")
    for head, items in (("false beliefs", score["false_beliefs"]), ("missing", score["missing"]),
                        ("reader found confusing", answers_doc["answers"]["confusing"])):
        print(f"{head}:")
        for x in items or ["(none)"]:
            print(f"  - {x}")


def svg_size(svg):
    """(width, height) in px from the root's width/height, else its viewBox."""
    root = ET.parse(svg).getroot()
    w, h = root.get("width", ""), root.get("height", "")
    if re.fullmatch(r"[\d.]+(px)?", w) and re.fullmatch(r"[\d.]+(px)?", h):
        return round(float(w.rstrip("px"))), round(float(h.rstrip("px")))
    vb = root.get("viewBox", "").replace(",", " ").split()
    if len(vb) == 4:
        return round(float(vb[2])), round(float(vb[3]))
    return 1920, 1200


def render(svg, png, size=(1920, 1200)):
    """Screenshot the SVG in headless Chrome with the window at `size` (the figure's natural size in tiles mode)."""
    SCRATCH.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="chrome-", dir=SCRATCH)
    cmd = ["google-chrome", "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={size[0]},{size[1]}",
           f"--user-data-dir={profile}", f"--screenshot={Path(png).resolve()}", Path(svg).resolve().as_uri()]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        p.wait(timeout=60 + int(size[0] * size[1] / SCREEN_AREA * 15))  # a large figure takes longer to paint
    finally:
        try:  # kill the whole process group: renderer/zygote children can outlive the parent
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
        shutil.rmtree(profile, ignore_errors=True)
    if not Path(png).exists():
        sys.exit("chrome did not write a screenshot")


def save_frames(svg, tier, outdir):
    """Write the exact frame PNGs a reader of this tier receives: 01.png, 02.png, ..."""
    outdir.mkdir(parents=True, exist_ok=True)
    shots, _ = render_frames(svg, tier)
    for i, (png, _) in enumerate(shots, 1):
        (outdir / f"{i:02d}.png").write_bytes(png)
    return [m for _, m in shots]


VIEWER = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>What the reader saw</title><style>
html,body{margin:0;height:100%;background:#111;color:#ccc;font:16px system-ui}
#bar{position:fixed;top:0;left:0;right:0;padding:6px 12px;background:#000c;z-index:1}
#img{display:block;margin:36px auto 0;max-width:100vw;max-height:calc(100vh - 40px)}
#intro{max-width:760px;margin:15vh auto;font-size:20px;line-height:1.5}
</style></head><body><div id="bar"><span id="cap"></span> &nbsp;·&nbsp; ← → or click</div>
<div id="intro"><p>INTRO</p><p>(then the questions)</p><p>Press → to start.</p></div>
<img id="img" hidden><script>
const N=NAMES, C=CAPS; let i=-1;
function show(){const im=document.getElementById('img'),it=document.getElementById('intro');
 if(i<0){im.hidden=true;it.hidden=false;document.getElementById('cap').textContent='What the reader was told';return}
 it.hidden=true;im.hidden=false;im.src=N[i];document.getElementById('cap').textContent=C[i]+'  ('+(i+1)+'/'+N.length+')';}
addEventListener('keydown',e=>{if(e.key=='ArrowRight'||e.key==' ')i=Math.min(N.length-1,i+1);else if(e.key=='ArrowLeft')i=Math.max(-1,i-1);else return;show()});
addEventListener('click',e=>{i=Math.min(N.length-1,i+1);show()});show();
</script></body></html>
"""


def cmd_viewer(a):
    """Write OUTDIR/index.html plus the frame PNGs a reader of the given model's tier receives, stepped with the arrows."""
    out = Path(a.outdir)
    tier = vision_tier(a.reader_model)
    frames = save_frames(a.svg, tier, out)
    names = [f"{i:02d}.png" for i in range(1, len(frames) + 1)]
    caps_ = [f"Frame {i} of {len(frames)} ({m['px'][0]}x{m['px'][1]}, {tier} tier)" for i, m in enumerate(frames, 1)]
    intro = READ_INTRO_FRAMES.strip().replace("\n", "<br>")
    (out / "index.html").write_text(VIEWER.replace("INTRO", html_escape(intro)).replace("<br>", "<br>")
                                    .replace("NAMES", json.dumps(names)).replace("CAPS", json.dumps(caps_)))
    print(f"wrote {out / 'index.html'} and {len(names)} frames")


def html_escape(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("&lt;br&gt;", "<br>")


def cmd_read(a):
    write_json(a.o, do_read(a.png, a.reader_model, a.key, rubric=a.rubric, view=a.view))
    print(f"wrote {a.o}")


def cmd_grade(a):
    score = do_grade(json.loads(Path(a.answers).read_text()), a.facts, a.grader_model, a.rubric)
    write_json(a.o, score)
    print(f"wrote {a.o}  total={score['total']}/24")


def cmd_round(a):
    labels, words, bad = lint(a.svg)
    print(f"lint: labels={len(labels)} words={words} violations={len(bad)}")
    if bad and not a.skip_lint:
        cmd_lint(a)
        return 1
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    taken = [int(m.group(1)) for f in out.iterdir() if (m := re.fullmatch(r"r(\d+)\.svg", f.name))]
    n = max(taken, default=0) + 1
    stem = out / f"r{n}"
    shutil.copyfile(a.svg, f"{stem}.svg")
    if a.view == "frames":
        answers = do_read(f"{stem}.svg", a.reader_model, rubric=a.rubric, view=a.view)
        save_frames(f"{stem}.svg", vision_tier(a.reader_model), Path(f"{stem}.frames"))
    else:
        render(f"{stem}.svg", f"{stem}.png", svg_size(a.svg) if a.view == "tiles" else (1920, 1200))
        answers = do_read(f"{stem}.png", a.reader_model, rubric=a.rubric, view=a.view)
    write_json(f"{stem}.answers.json", answers)
    score = do_grade(answers, a.facts, a.grader_model, a.rubric)
    score["lint"] = {"skipped": bool(a.skip_lint), "violations": len(bad), "labels": len(labels), "words": words}
    score["meta"]["view"] = answers["meta"]["view"]
    write_json(f"{stem}.score.json", score)
    print(f"round r{n} -> {out}")
    summary(score, answers)
    return 0


def cmd_baseline(a):
    print("read (title only):")
    r = RUBRICS[a.rubric]
    prompt = BASELINE_PROMPT.replace(QUESTIONS, r["questions"]).format(title=a.title)
    answers, meta = call(a.reader_model, prompt, r["answers"])
    doc = {"answers": answers, "meta": {"reader": meta, "cost_usd": meta["cost_usd"], "title": a.title, "rubric": a.rubric}}
    o = str(a.o)
    write_json(o[:-len(".score.json")] + ".answers.json" if o.endswith(".score.json") else o + ".answers.json", doc)
    score = do_grade(doc, a.facts, a.grader_model, a.rubric)
    score["baseline_title"] = a.title
    write_json(o, score)
    summary(score, doc)


# ---------------------------------------------------------------- panel


def cmd_models(a):
    print_models(*resolve_models(a.models.split(",") if a.models else None))


def panel_run(a, info, cond, n):
    """One blind read + grade. Existing files in OUTDIR are reused, so a re-run only fills the gaps."""
    stem = Path(a.outdir) / f"{info['id']}.{cond}.{n}"
    ans_p, score_p = Path(f"{stem}.answers.json"), Path(f"{stem}.score.json")
    rec = {"model": info["id"], "group": info["group"], "condition": cond, "n": n, "status": "ok"}
    answers = None
    try:
        answers = json.loads(ans_p.read_text()) if ans_p.exists() else None
        if answers is None:
            answers = do_read(a.png, info["id"], a.key if cond == "key" else None, info, a.rubric, a.view)
            write_json(ans_p, answers)
        if score_p.exists():
            score = json.loads(score_p.read_text())
        else:
            score = do_grade(answers, a.facts, a.grader_model, a.rubric)
            write_json(score_p, score)
        got_view = answers.get("meta", {}).get("view", {}).get("view", "single")
        if got_view != a.view:
            raise ValueError(f"existing {stem.name} answers were read with view '{got_view}', not '{a.view}'")
        if rubric_of(answers) != a.rubric or rubric_of(score) != a.rubric:
            raise ValueError(f"existing {stem.name} files use rubric '{rubric_of(score)}', not '{a.rubric}'")
        rm = answers["meta"]["reader"]
        rec.update(total=score["total"],
                   scores={c: score["scores"][c]["score"] for c in RUBRICS[a.rubric]["criteria"]},
                   false_beliefs=len(score["false_beliefs"]), cost_usd=score["meta"]["cost_usd"],
                   structured=rm.get("structured", True), fallback_reason=rm.get("fallback_reason"),
                   reader_output_tokens=rm.get("output_tokens"))
    except (Exception, SystemExit) as e:  # call() exits on refusal; a panel records it and goes on
        cost = getattr(e, "cost", 0.0) + (answers or {}).get("meta", {}).get("cost_usd", 0.0)
        rec.update(status="failed", error=f"{type(e).__name__}: {e}"[:600], cost_usd=round(cost, 5))
    return rec


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def fmt(x, nd=1):
    return "–" if x is None else f"{x:.{nd}f}"


def classify(nk, k):
    if nk is None:
        return "–"
    if nk >= 2.0:
        return "INTUITIVE"
    if k is None:
        return "below 2 (no key run)"
    if k >= 2.0 or k - nk >= 0.7:
        return "NEEDS A HINT"
    return "NOT CONVEYED"


def aggregate(runs, criteria=CRITERIA):
    """Pooled means over successful runs, per group (all/strong/weaker) and condition."""
    ok = [r for r in runs if r["status"] == "ok"]
    out = {}
    for g in ("all", "strong", "weaker"):
        for cond in ("nokey", "key"):
            rs = [r for r in ok if r["condition"] == cond and (g == "all" or r["group"] == g)]
            out[f"{g}.{cond}"] = {
                "n": len(rs), "total": mean([r["total"] for r in rs]),
                "false_beliefs": mean([r["false_beliefs"] for r in rs]),
                "criteria": {c: mean([r["scores"][c] for r in rs]) for c in criteria}}
    return out


def spread(xs):
    if not xs:
        return "–"
    s = f"{mean(xs):.1f}"
    if len(xs) > 1:
        s += f" ±{statistics.stdev(xs):.1f} [{min(xs)}–{max(xs)}]"
    return s + f" (n={len(xs)})"


def panel_md(doc):
    runs, agg, conds = doc["runs"], doc["aggregate"], doc["conditions"]
    L = [f"# Panel: {doc['image']}", "",
         f"Rubric `{rubric_of(doc)}`; facts `{doc['facts']}`; key `{doc['key'] or '(none)'}`; grader `{doc['grader']}`; "
         f"repeats {doc['repeats']}; reader effort `{READER_EFFORT}` where the model has effort; "
         f"made {doc['created']}.", "",
         "Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.", "",
         "## Totals (0–24): mean ±sd [min–max] (n)", "",
         "| model | group | no key | key | gain | false beliefs no key / key | cost $ |", "|-|-|-|-|-|-|-|"]
    for info in doc["models"]:
        m = info["id"]
        tot = {c: [r["total"] for r in runs if r["model"] == m and r["condition"] == c and r["status"] == "ok"]
               for c in ("nokey", "key")}
        fb = {c: mean([r["false_beliefs"] for r in runs if r["model"] == m and r["condition"] == c
                       and r["status"] == "ok"]) for c in ("nokey", "key")}
        gain = (mean(tot["key"]) - mean(tot["nokey"])) if tot["key"] and tot["nokey"] else None
        cost = sum(r.get("cost_usd") or 0 for r in runs if r["model"] == m)
        L.append(f"| {m} | {info['group']} | {spread(tot['nokey'])} | "
                 f"{spread(tot['key']) if 'key' in conds else '–'} | {'–' if gain is None else f'{gain:+.1f}'} | "
                 f"{fmt(fb['nokey'])} / {fmt(fb['key'])} | {cost:.3f} |")
    L.append("| **panel** | | " + " | ".join(
        f"**{fmt(agg[f'all.{c}']['total'])}** (n={agg[f'all.{c}']['n']})" for c in ("nokey", "key"))
        + f" | | {fmt(agg['all.nokey']['false_beliefs'])} / {fmt(agg['all.key']['false_beliefs'])} "
        f"| **{doc['cost_usd']:.3f}** |")
    L += ["", "## Criteria (0–3), pooled over runs", "",
          "INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). "
          "NOT CONVEYED: both < 2.0.", "",
          "| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |",
          "|-|-|-|-|-|-|-|-|"]
    for c in RUBRICS[rubric_of(doc)]["criteria"]:
        row = [c]
        for g in ("all", "strong", "weaker"):
            nk, k = agg[f"{g}.nokey"]["criteria"][c], agg[f"{g}.key"]["criteria"][c]
            row += ([fmt(nk, 2), fmt(k, 2)] if g == "all" else [f"{fmt(nk, 2)} / {fmt(k, 2)}"]) + [classify(nk, k)]
        L.append("| " + " | ".join(row) + " |")
    L += ["", "## Readers", "", "| model | name | group | output | effort |", "|-|-|-|-|-|"]
    for i in doc["models"]:
        fbs = sorted({r["fallback_reason"] for r in runs if r["model"] == i["id"] and r.get("fallback_reason")})
        how = "structured outputs" if i["structured"] and not fbs else "JSON in prompt (" + "; ".join(
            fbs or ["Models API: no structured outputs"]) + ")"
        L.append(f"| {i['id']} | {i['display_name']} | {i['group']} | {how} | {i['effort'] or '(none)'} |")
    for x in doc["excluded"]:
        L.append(f"| {x['id']} | excluded | | {x['why']} | |")
    fails = [r for r in runs if r["status"] != "ok"]
    L += ["", "## Failures", ""] + ([f"- {r['model']} {r['condition']} #{r['n']}: {r['error']}" for r in fails]
                                    or ["(none)"])
    return "\n".join(L) + "\n"


def cmd_panel(a):
    global MAX_RETRIES
    MAX_RETRIES = 8
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    panel, excluded = resolve_models(None if a.models == "all" else a.models.split(","))
    print_models(panel, excluded)
    conds = ["nokey"] + (["key"] if a.key else [])
    jobs = [(info, cond, n) for info in panel for cond in conds for n in range(1, a.repeats + 1)]
    print(f"{len(jobs)} runs, {a.jobs} at a time")
    runs = []
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(panel_run, a, *j): j for j in jobs}
        for f in as_completed(futs):
            r = f.result()
            runs.append(r)
            what = f"total={r['total']}/24 fb={r['false_beliefs']}" if r["status"] == "ok" else f"FAILED {r['error']}"
            print(f"[{len(runs)}/{len(jobs)}] {r['model']} {r['condition']} #{r['n']}: {what}")
    order = {(i["id"], c, n): k for k, (i, c, n) in enumerate(jobs)}
    runs.sort(key=lambda r: order[(r["model"], r["condition"], r["n"])])
    doc = {"image": str(a.png), "facts": str(a.facts), "key": str(a.key) if a.key else None, "rubric": a.rubric,
           "view": a.view,
           "grader": a.grader_model, "reader_effort": READER_EFFORT, "repeats": a.repeats, "conditions": conds,
           "created": time.strftime("%Y-%m-%d %H:%M"), "models": panel, "excluded": excluded, "runs": runs,
           "cost_usd": round(sum(r.get("cost_usd") or 0 for r in runs), 4),
           "aggregate": aggregate(runs, RUBRICS[a.rubric]["criteria"])}
    write_json(out / "panel.json", doc)
    (out / "panel.md").write_text(panel_md(doc))
    print(f"wrote {out / 'panel.json'} and {out / 'panel.md'}  cost ~${doc['cost_usd']:.3f}")
    print(panel_md(doc))
    return 1 if any(r["status"] != "ok" for r in runs) else 0


def cmd_summarize(a):
    L = ["| image | rubric | key | no-key mean | key mean | strong no key / key | weaker no key / key "
         "| false beliefs no key / key | runs ok | cost $ |", "|-|-|-|-|-|-|-|-|-|-|"]
    rubrics = set()
    for d in a.dirs:
        doc = json.loads((Path(d) / "panel.json").read_text())
        rubrics.add(rubric_of(doc))
        g = aggregate(doc["runs"], RUBRICS[rubric_of(doc)]["criteria"])
        img = Path(doc["image"])
        ok = sum(r["status"] == "ok" for r in doc["runs"])
        L.append(f"| {img.parent.name}/{img.stem} | {rubric_of(doc)} "
                 f"| {Path(doc['key']).parent.name + '/' if doc['key'] else '–'} "
                 f"| {fmt(g['all.nokey']['total'])} | {fmt(g['all.key']['total'])} "
                 f"| {fmt(g['strong.nokey']['total'])} / {fmt(g['strong.key']['total'])} "
                 f"| {fmt(g['weaker.nokey']['total'])} / {fmt(g['weaker.key']['total'])} "
                 f"| {fmt(g['all.nokey']['false_beliefs'])} / {fmt(g['all.key']['false_beliefs'])} "
                 f"| {ok}/{len(doc['runs'])} | {doc['cost_usd']:.2f} |")
    if len(rubrics) > 1:
        L += ["", f"WARNING: mixed rubrics ({', '.join(sorted(rubrics))}); totals of different rubrics "
                  "measure different things and are not comparable."]
    text = "\n".join(L) + "\n"
    print(text, end="")
    if a.o:
        Path(a.o).write_text(text)
        print(f"wrote {a.o}")


def view_arg(p):
    p.add_argument("--view", choices=["tiles", "single", "frames"], default="tiles",
                   help="tiles (default): an overview (the whole figure fitted to the reader's image limit) then "
                        "eye-sized close-ups (1200x750, 96 px overlap) at full resolution in reading order; round "
                        "renders the SVG at its natural size. single: the PNG as one image, as every result before "
                        "2026-12-05 was read (files without meta.view). frames: the SVG's own declared frames, in "
                        "order (read/panel then take the SVG instead of a PNG)")


def rubric_arg(p):
    p.add_argument("--rubric", choices=list(RUBRICS), default="full",
                   help="full: the original 8 criteria (default); purpose: the great idea, component reasons, "
                        "endpoints, data model, no breaks")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reader-model", default=READER_MODEL)
    ap.add_argument("--grader-model", default=GRADER_MODEL)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("lint"); p.add_argument("svg"); p.set_defaults(f=cmd_lint)
    p = sub.add_parser("read"); p.add_argument("png"); p.add_argument("-o", required=True)
    p.add_argument("--reader-model", default=argparse.SUPPRESS); p.add_argument("--key")
    rubric_arg(p); view_arg(p); p.set_defaults(f=cmd_read)
    p = sub.add_parser("grade"); p.add_argument("answers"); p.add_argument("facts"); p.add_argument("-o", required=True)
    rubric_arg(p); p.set_defaults(f=cmd_grade)
    p = sub.add_parser("round"); p.add_argument("svg"); p.add_argument("facts"); p.add_argument("outdir")
    p.add_argument("--skip-lint", action="store_true"); rubric_arg(p); view_arg(p); p.set_defaults(f=cmd_round)
    p = sub.add_parser("baseline"); p.add_argument("title"); p.add_argument("facts"); p.add_argument("-o", required=True)
    rubric_arg(p); p.set_defaults(f=cmd_baseline)
    p = sub.add_parser("models"); p.add_argument("--models"); p.set_defaults(f=cmd_models)
    p = sub.add_parser("panel"); p.add_argument("png"); p.add_argument("facts"); p.add_argument("outdir")
    p.add_argument("--key"); p.add_argument("--models", default=",".join(DEFAULT_PANEL),
                                            help="comma-separated ids, or 'all' for every served model with vision "
                                                 "(default: the three least alike readers, see DEFAULT_PANEL)")
    p.add_argument("--repeats", type=int, default=2); p.add_argument("--jobs", type=int, default=6)
    rubric_arg(p); view_arg(p); p.set_defaults(f=cmd_panel)
    p = sub.add_parser("viewer"); p.add_argument("svg"); p.add_argument("outdir")
    p.add_argument("--reader-model", default=argparse.SUPPRESS); p.set_defaults(f=cmd_viewer)
    p = sub.add_parser("summarize"); p.add_argument("dirs", nargs="+"); p.add_argument("-o")
    p.set_defaults(f=cmd_summarize)
    a = ap.parse_args()
    try:
        return a.f(a) or 0
    except anthropic.AuthenticationError:
        sys.exit("API error: authentication failed (check ANTHROPIC_API_KEY)")
    except anthropic.RateLimitError as e:
        sys.exit(f"API error: rate limited after retries ({e.message})")
    except anthropic.APIStatusError as e:
        sys.exit(f"API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        sys.exit("API error: network connection failed")


if __name__ == "__main__":
    sys.exit(main())
