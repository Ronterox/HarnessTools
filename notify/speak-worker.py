"""Resident Piper synthesizer for speak: loads the voice once, then renders the
sentences it is sent on parallel threads.

    python -I speak-worker.py MODEL OUT_DIR THREADS [LENGTH NOISE NOISE_W]

Each stdin line is a job, {"id": "3", "text": "...", "caption": "..."}. The
optional caption supplies the original words for timing. The raw s16le audio goes to
OUT_DIR/<id>.raw, when each word starts to OUT_DIR/<id>.json ({"starts": [s, ...]},
one per space-separated word of the text, in seconds of the raw audio), and
"<id> ok" (or "<id> error ...") is printed once both are complete. Jobs start in the order they arrive. Loading the model takes ~5 s and
a sentence ~0.4 s, so one process beats a `piper` launch per sentence by a lot;
ONNX Runtime releases the GIL, so threads overlap for real.

Must be run with piper-tts's own interpreter (the shebang of `piper`).
"""

import json
import os
import sys
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from piper import PiperVoice
from piper.config import SynthesisConfig

model, out_dir, threads = sys.argv[1], sys.argv[2], int(sys.argv[3])
scales = [float(v) if v else None for v in (sys.argv[4:7] + ["", "", ""])[:3]]
config = SynthesisConfig(length_scale=scales[0], noise_scale=scales[1], noise_w_scale=scales[2])

voice = PiperVoice.load(model)
lock = threading.Lock()


def reply(line: str) -> None:
    with lock:
        print(line, flush=True)


# Word timing. The voices don't report it (no alignment output), so it is
# estimated from two things: each word's share of the sentence's sounds
# (phonemes, so "2026" counts as "two thousand twenty six"), and the silences
# in the audio itself. Pause length after punctuation varies the most, so each
# comma or full stop is pinned to the silence nearest where it should fall,
# and words are spread by sound between those anchors: drift can't build up.
# The values below were tuned by comparing against renders of each sentence cut
# after every word, for Teto and Amy: mean error 0.17-0.19 s with the old
# letter count, 0.09-0.11 s with this.
FRAME = 0.01  # s of audio per loudness frame
MIN_SILENCE = 0.08  # s; shortest silence a punctuation mark may be pinned to
MIN_PAUSE = 0.07  # s; longer silences are skipped when spreading words
QUIET = 0.04  # of the loudest frame
ANCHOR_REACH = 0.8  # s; how far from its predicted time a pause may be
LENGTH_BONUS = 2  # longer silences win over nearer ones by this much per s


VOWELS = set("aeiouyæɑɐɒɔəɘɚɛɜɝɞɪɨʉʊʌʏøœɤɯ")
VOWEL_WEIGHT = 2.0  # a vowel's length against a consonant's


def phoneme_weight(word: str) -> float:
    try:
        sounds = [p for sentence in voice.phonemize(word) for p in sentence]
    except Exception:  # noqa: BLE001
        sounds = list(word)
    sounds = [p for p in sounds if p not in "ˈˌː " and not unicodedata.category(p).startswith("P")]
    return max(1.0, sum(VOWEL_WEIGHT if p in VOWELS else 1.0 for p in sounds))


def spread(weights: list[int], frames: np.ndarray) -> list[float]:
    """Start frames for words sharing these speech frames, by weight."""
    total = sum(weights)
    starts, before = [], 0
    for weight in weights:
        position = min(len(frames) - 1, int(before / total * len(frames)))
        starts.append(float(frames[position]))
        before += weight
    return starts


def word_starts(text: str, audio: bytes) -> list[float] | None:
    words = text.split()
    samples = np.frombuffer(audio, dtype=np.int16).astype(np.float32)
    hop = int(voice.config.sample_rate * FRAME)
    count = len(samples) // hop
    if not words or count == 0:
        return None
    loudness = np.sqrt(np.mean(samples[: count * hop].reshape(count, hop) ** 2, axis=1))
    voiced = loudness > max(loudness.max() * QUIET, 60)
    if not voiced.any():
        return None
    first, last = (int(i) for i in np.flatnonzero(voiced)[[0, -1]])
    silences, run = [], None  # [start, end) frames inside the speech
    for frame in range(first, last + 1):
        if not voiced[frame]:
            run = frame if run is None else run
        elif run is not None:
            if (frame - run) * FRAME >= MIN_SILENCE:
                silences.append((run, frame))
            run = None
    paused = np.zeros(count, dtype=bool)
    for a, b in silences:
        if (b - a) * FRAME >= MIN_PAUSE:
            paused[a:b] = True

    def speech(lo: int, hi: int) -> np.ndarray:
        frames = np.arange(lo, hi)
        kept = frames[~paused[lo:hi]]
        return kept if len(kept) else (frames if len(frames) else np.array([lo]))

    weights = [phoneme_weight(word) for word in words]
    predicted = spread(weights, speech(first, last + 1))
    # Pin each punctuation mark to a silence: near where it is predicted,
    # longer ones preferred, in order.
    anchors, after = [], first
    for i, word in enumerate(words[:-1]):
        if word[-1] not in ",.;:!?":
            continue
        best = None
        for a, b in silences:
            if b <= after:
                continue
            distance = abs(b - predicted[i + 1]) * FRAME
            if distance <= ANCHOR_REACH:
                score = distance - LENGTH_BONUS * (b - a) * FRAME
                if best is None or score < best[0]:
                    best = (score, a, b)
        if best:
            anchors.append((i + 1, best[1], best[2]))
            after = best[2]
    # Spread each run of words over the speech between its anchors.
    starts, word, lo = [], 0, first
    for next_word, pause_start, pause_end in anchors + [(len(words), last + 1, None)]:
        starts += spread(weights[word:next_word], speech(lo, pause_start))
        word, lo = next_word, pause_end
    return [frame * FRAME for frame in starts]


def render(job_id: str, text: str, caption: str) -> None:
    try:
        out = os.path.join(out_dir, f"{job_id}.raw")
        audio = b"".join(chunk.audio_int16_bytes for chunk in voice.synthesize(text, config))
        with open(out, "wb") as f:
            f.write(audio)
        try:
            starts = word_starts(caption, audio)
        except Exception:  # noqa: BLE001 - timing is a nicety; the audio is what matters
            starts = None
        if starts:
            with open(os.path.join(out_dir, f"{job_id}.json"), "w") as f:
                json.dump({"starts": starts}, f)
        reply(f"{job_id} ok")
    except Exception as error:  # noqa: BLE001 - report, never die mid-announcement
        reply(f"{job_id} error {str(error).replace(chr(10), ' ')}")


reply("ready")
with ThreadPoolExecutor(max_workers=threads) as pool:
    for line in sys.stdin:
        if line.strip():
            job = json.loads(line)
            pool.submit(render, str(job["id"]), job["text"], job.get("caption", job["text"]))
