# Panel: v2/organism/aiblob.png

Facts `facts/aiblob.md`; key `v2/organism/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:22.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 11.3 ±1.5 [10–13] (n=3) | 11.3 ±0.6 [11–12] (n=3) | +0.0 | 4.7 / 6.3 | 0.506 |
| claude-sonnet-5-5 | strong | 14.3 ±0.6 [14–15] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +0.7 | 4.7 / 4.0 | 0.693 |
| claude-opus-5-5 | strong | 14.0 ±0.0 [14–14] (n=3) | 14.0 ±0.0 [14–14] (n=3) | +0.0 | 6.0 / 6.3 | 0.933 |
| claude-opus-5 | strong | 14.0 ±0.0 [14–14] (n=3) | 14.0 ±0.0 [14–14] (n=3) | +0.0 | 8.0 / 6.3 | 1.050 |
| claude-sonnet-5 | strong | 14.3 ±1.2 [13–15] (n=3) | 13.0 ±1.0 [12–14] (n=3) | -1.3 | 7.3 / 8.0 | 0.685 |
| claude-opus-4-8 | weaker | 12.7 ±0.6 [12–13] (n=3) | 13.0 ±1.0 [12–14] (n=3) | +0.3 | 8.0 / 6.3 | 0.917 |
| claude-opus-4-7 | weaker | 13.3 ±1.5 [12–15] (n=3) | 12.7 ±1.5 [11–14] (n=3) | -0.7 | 4.3 / 7.3 | 0.859 |
| claude-sonnet-4-6 | weaker | 13.0 ±0.0 [13–13] (n=3) | 13.3 ±0.6 [13–14] (n=3) | +0.3 | 8.7 / 7.3 | 0.694 |
| claude-opus-4-6 | weaker | 13.0 ±1.0 [12–14] (n=3) | 13.3 ±0.6 [13–14] (n=3) | +0.3 | 7.3 / 6.3 | 0.832 |
| claude-opus-4-5-20251101 | weaker | 12.3 ±0.6 [12–13] (n=3) | 11.0 ±1.7 [9–12] (n=3) | -1.3 | 6.3 / 6.3 | 0.720 |
| claude-haiku-4-5-20251001 | weaker | 10.0 ±1.0 [9–11] (n=3) | 10.0 ±1.0 [9–11] (n=3) | +0.0 | 7.7 / 8.7 | 0.520 |
| **panel** | | **12.9** (n=33) | **12.8** (n=33) | | 6.6 / 6.7 | **8.410** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 1.79 | 1.67 | NOT CONVEYED | 2.00 / 1.83 | INTUITIVE | 1.67 / 1.57 | NOT CONVEYED |
| users_and_interaction | 1.91 | 1.88 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.86 / 1.81 | NOT CONVEYED |
| how_to_run | 2.27 | 2.21 | INTUITIVE | 2.33 / 2.25 | INTUITIVE | 2.24 / 2.19 | INTUITIVE |
| entry_to_exit | 1.48 | 1.58 | NOT CONVEYED | 1.83 / 1.75 | NOT CONVEYED | 1.29 / 1.48 | NOT CONVEYED |
| parts_and_roles | 1.39 | 1.27 | NOT CONVEYED | 1.92 / 1.67 | NOT CONVEYED | 1.10 / 1.05 | NOT CONVEYED |
| own_vs_external | 2.00 | 1.88 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 1.81 | INTUITIVE |
| rules | 0.88 | 0.91 | NOT CONVEYED | 1.00 / 1.00 | NOT CONVEYED | 0.81 / 0.86 | NOT CONVEYED |
| breaks | 1.21 | 1.39 | NOT CONVEYED | 1.08 / 1.50 | NOT CONVEYED | 1.29 / 1.33 | NOT CONVEYED |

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
