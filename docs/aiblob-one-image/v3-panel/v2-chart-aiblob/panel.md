# Panel: v2/chart/aiblob.png

Facts `facts/aiblob.md`; key `v2/chart/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:38.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 13.3 ±0.6 [13–14] (n=3) | 12.0 ±1.0 [11–13] (n=3) | -1.3 | 4.0 / 7.3 | 0.569 |
| claude-sonnet-5-5 | strong | 15.3 ±0.6 [15–16] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +0.0 | 3.0 / 2.7 | 0.730 |
| claude-opus-5-5 | strong | 14.3 ±0.6 [14–15] (n=3) | 15.7 ±0.6 [15–16] (n=3) | +1.3 | 2.7 / 2.7 | 0.887 |
| claude-opus-5 | strong | 16.0 ±0.0 [16–16] (n=3) | 15.7 ±0.6 [15–16] (n=3) | -0.3 | 2.7 / 2.3 | 1.035 |
| claude-sonnet-5 | strong | 14.3 ±1.2 [13–15] (n=3) | 14.0 ±1.0 [13–15] (n=3) | -0.3 | 6.7 / 3.3 | 0.688 |
| claude-opus-4-8 | weaker | 15.7 ±0.6 [15–16] (n=3) | 16.0 ±0.0 [16–16] (n=3) | +0.3 | 4.0 / 2.0 | 0.960 |
| claude-opus-4-7 | weaker | 15.7 ±0.6 [15–16] (n=3) | 16.0 ±1.7 [15–18] (n=3) | +0.3 | 3.3 / 2.3 | 0.948 |
| claude-sonnet-4-6 | weaker | 14.0 ±1.0 [13–15] (n=3) | 15.0 ±0.0 [15–15] (n=3) | +1.0 | 4.7 / 5.0 | 0.744 |
| claude-opus-4-6 | weaker | 14.3 ±1.2 [13–15] (n=3) | 14.0 ±0.0 [14–14] (n=3) | -0.3 | 5.3 / 4.0 | 0.879 |
| claude-opus-4-5-20251101 | weaker | 13.3 ±1.5 [12–15] (n=3) | 14.3 ±0.6 [14–15] (n=3) | +1.0 | 4.7 / 3.7 | 0.846 |
| claude-haiku-4-5-20251001 | weaker | 9.3 ±1.2 [8–10] (n=3) | 10.3 ±0.6 [10–11] (n=3) | +1.0 | 6.3 / 9.3 | 0.535 |
| **panel** | | **14.2** (n=33) | **14.4** (n=33) | | 4.3 / 4.1 | **8.820** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 1.85 | 1.91 | NOT CONVEYED | 1.92 / 2.00 | NEEDS A HINT | 1.81 / 1.86 | NOT CONVEYED |
| users_and_interaction | 1.52 | 1.55 | NOT CONVEYED | 1.58 / 1.58 | NOT CONVEYED | 1.48 / 1.52 | NOT CONVEYED |
| how_to_run | 2.76 | 2.79 | INTUITIVE | 2.92 / 2.92 | INTUITIVE | 2.67 / 2.71 | INTUITIVE |
| entry_to_exit | 1.91 | 1.85 | NOT CONVEYED | 2.00 / 1.92 | INTUITIVE | 1.86 / 1.81 | NOT CONVEYED |
| parts_and_roles | 1.85 | 1.85 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.76 / 1.76 | NOT CONVEYED |
| own_vs_external | 2.00 | 1.97 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 1.95 | INTUITIVE |
| rules | 0.94 | 1.03 | NOT CONVEYED | 1.00 / 1.00 | NOT CONVEYED | 0.90 / 1.05 | NOT CONVEYED |
| breaks | 1.33 | 1.45 | NOT CONVEYED | 1.58 / 1.75 | NOT CONVEYED | 1.19 / 1.29 | NOT CONVEYED |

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
