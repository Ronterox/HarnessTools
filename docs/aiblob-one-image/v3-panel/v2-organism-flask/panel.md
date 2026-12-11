# Panel: v2/organism/flask.png

Facts `facts/flask.md`; key `v2/organism/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:11.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 16.0 ±1.0 [15–17] (n=3) | 15.3 ±1.5 [14–17] (n=3) | -0.7 | 2.3 / 2.3 | 0.541 |
| claude-sonnet-5-5 | strong | 18.0 ±0.0 [18–18] (n=3) | 17.3 ±0.6 [17–18] (n=3) | -0.7 | 1.0 / 0.7 | 0.654 |
| claude-opus-5-5 | strong | 19.0 ±0.0 [19–19] (n=3) | 18.7 ±0.6 [18–19] (n=3) | -0.3 | 0.3 / 1.0 | 0.838 |
| claude-opus-5 | strong | 19.0 ±0.0 [19–19] (n=3) | 19.0 ±0.0 [19–19] (n=3) | +0.0 | 2.0 / 1.0 | 0.933 |
| claude-sonnet-5 | strong | 17.0 ±1.0 [16–18] (n=3) | 17.0 ±1.0 [16–18] (n=3) | +0.0 | 1.7 / 2.3 | 0.666 |
| claude-opus-4-8 | weaker | 17.0 ±1.0 [16–18] (n=3) | 18.0 ±1.0 [17–19] (n=3) | +1.0 | 1.7 / 2.3 | 0.898 |
| claude-opus-4-7 | weaker | 17.3 ±0.6 [17–18] (n=3) | 18.3 ±0.6 [18–19] (n=3) | +1.0 | 3.0 / 2.7 | 0.911 |
| claude-sonnet-4-6 | weaker | 16.7 ±1.2 [16–18] (n=3) | 17.3 ±1.2 [16–18] (n=3) | +0.7 | 3.3 / 3.0 | 0.676 |
| claude-opus-4-6 | weaker | 14.3 ±1.2 [13–15] (n=3) | 14.7 ±0.6 [14–15] (n=3) | +0.3 | 3.3 / 3.7 | 0.739 |
| claude-opus-4-5-20251101 | weaker | 15.0 ±1.0 [14–16] (n=3) | 14.7 ±1.2 [14–16] (n=3) | -0.3 | 2.3 / 3.7 | 0.653 |
| claude-haiku-4-5-20251001 | weaker | 13.3 ±1.5 [12–15] (n=3) | 12.7 ±0.6 [12–13] (n=3) | -0.7 | 5.3 / 5.0 | 0.517 |
| **panel** | | **16.6** (n=33) | **16.6** (n=33) | | 2.4 / 2.5 | **8.026** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.73 | 2.73 | INTUITIVE | 3.00 / 2.92 | INTUITIVE | 2.57 / 2.62 | INTUITIVE |
| users_and_interaction | 2.33 | 2.48 | INTUITIVE | 2.83 / 2.83 | INTUITIVE | 2.05 / 2.29 | INTUITIVE |
| how_to_run | 3.00 | 2.94 | INTUITIVE | 3.00 / 2.83 | INTUITIVE | 3.00 / 3.00 | INTUITIVE |
| entry_to_exit | 1.64 | 1.55 | NOT CONVEYED | 1.92 / 1.92 | NOT CONVEYED | 1.48 / 1.33 | NOT CONVEYED |
| parts_and_roles | 2.00 | 1.94 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 1.90 | INTUITIVE |
| own_vs_external | 2.03 | 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.05 / 2.00 | INTUITIVE |
| rules | 1.73 | 1.76 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.57 / 1.62 | NOT CONVEYED |
| breaks | 1.15 | 1.24 | NOT CONVEYED | 1.50 / 1.50 | NOT CONVEYED | 0.95 / 1.10 | NOT CONVEYED |

## Readers

| model | name | group | output | effort |
|-|-|-|-|-|
| claude-haiku-5-5 | Claude Haiku 5.5 | weaker | structured outputs | medium |
| claude-sonnet-5-5 | Claude Sonnet 5.5 | strong | structured outputs | medium |
| claude-opus-5-5 | Claude Opus 5.5 | strong | structured outputs | medium |
| claude-opus-5 | Claude Opus 5 | strong | structured outputs | medium |
| claude-sonnet-5 | Claude Sonnet 5 | strong | structured outputs | medium |
| claude-opus-4-8 | Claude Opus 4.8 | weaker | structured outputs | medium |
| claude-opus-4-7 | Claude Opus 4.7 | weaker | structured outputs | medium |
| claude-sonnet-4-6 | Claude Sonnet 4.6 | weaker | structured outputs | medium |
| claude-opus-4-6 | Claude Opus 4.6 | weaker | structured outputs | medium |
| claude-opus-4-5-20251101 | Claude Opus 4.5 | weaker | structured outputs | medium |
| claude-haiku-4-5-20251001 | Claude Haiku 4.5 | weaker | structured outputs | (none) |
| claude-fable-5-2 | excluded | | Fable/Mythos family (excluded by request) | |
| claude-fable-5-1 | excluded | | Fable/Mythos family (excluded by request) | |
| claude-fable-5 | excluded | | Fable/Mythos family (excluded by request) | |

## Failures

(none)
