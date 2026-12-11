# Panel: v2/preview/aiblob.png

Facts `facts/aiblob.md`; key `v2/preview/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:56.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 14.7 ±1.2 [14–16] (n=3) | 13.7 ±0.6 [13–14] (n=3) | -1.0 | 5.7 / 6.7 | 0.641 |
| claude-sonnet-5-5 | strong | 15.0 ±1.0 [14–16] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +0.0 | 4.7 / 6.0 | 0.774 |
| claude-opus-5-5 | strong | 17.7 ±0.6 [17–18] (n=3) | 17.7 ±1.2 [17–19] (n=3) | +0.0 | 2.7 / 4.3 | 0.976 |
| claude-opus-5 | strong | 18.3 ±1.2 [17–19] (n=3) | 17.7 ±0.6 [17–18] (n=3) | -0.7 | 2.7 / 3.0 | 1.183 |
| claude-sonnet-5 | strong | 14.0 ±0.0 [14–14] (n=3) | 14.7 ±0.6 [14–15] (n=3) | +0.7 | 6.0 / 5.3 | 0.770 |
| claude-opus-4-8 | weaker | 16.7 ±0.6 [16–17] (n=3) | 15.7 ±0.6 [15–16] (n=3) | -1.0 | 2.7 / 4.0 | 1.033 |
| claude-opus-4-7 | weaker | 16.0 ±1.0 [15–17] (n=3) | 16.3 ±1.2 [15–17] (n=3) | +0.3 | 3.3 / 4.7 | 1.043 |
| claude-sonnet-4-6 | weaker | 16.0 ±0.0 [16–16] (n=3) | 16.0 ±0.0 [16–16] (n=3) | +0.0 | 5.7 / 6.0 | 0.847 |
| claude-opus-4-6 | weaker | 14.7 ±1.5 [13–16] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +0.7 | 5.0 / 5.0 | 0.928 |
| claude-opus-4-5-20251101 | weaker | 14.3 ±0.6 [14–15] (n=3) | 14.7 ±1.5 [13–16] (n=3) | +0.3 | 5.3 / 5.0 | 0.831 |
| claude-haiku-4-5-20251001 | weaker | 9.0 ±1.0 [8–10] (n=3) | 8.7 ±1.2 [8–10] (n=3) | -0.3 | 7.7 / 7.7 | 0.568 |
| **panel** | | **15.1** (n=33) | **15.0** (n=33) | | 4.7 / 5.2 | **9.592** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 1.88 | 1.85 | NOT CONVEYED | 2.00 / 1.92 | INTUITIVE | 1.81 / 1.81 | NOT CONVEYED |
| users_and_interaction | 2.03 | 2.03 | INTUITIVE | 2.25 / 2.33 | INTUITIVE | 1.90 / 1.86 | NOT CONVEYED |
| how_to_run | 2.24 | 2.18 | INTUITIVE | 2.33 / 2.25 | INTUITIVE | 2.19 / 2.14 | INTUITIVE |
| entry_to_exit | 1.42 | 1.42 | NOT CONVEYED | 1.75 / 1.75 | NOT CONVEYED | 1.24 / 1.24 | NOT CONVEYED |
| parts_and_roles | 1.88 | 1.94 | NOT CONVEYED | 1.92 / 2.00 | NEEDS A HINT | 1.86 / 1.90 | NOT CONVEYED |
| own_vs_external | 2.61 | 2.70 | INTUITIVE | 2.67 / 2.83 | INTUITIVE | 2.57 / 2.62 | INTUITIVE |
| rules | 1.21 | 1.03 | NOT CONVEYED | 1.42 / 1.08 | NOT CONVEYED | 1.10 / 1.00 | NOT CONVEYED |
| breaks | 1.85 | 1.88 | NOT CONVEYED | 1.92 / 2.08 | NEEDS A HINT | 1.81 / 1.76 | NOT CONVEYED |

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
