# Panel: v2/organism/aigource.png

Facts `facts/aigource.md`; key `v2/organism/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:17.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 11.7 ±0.6 [11–12] (n=3) | 12.0 ±1.0 [11–13] (n=3) | +0.3 | 3.3 / 6.0 | 0.479 |
| claude-sonnet-5-5 | strong | 14.7 ±0.6 [14–15] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +0.3 | 4.7 / 3.7 | 0.685 |
| claude-opus-5-5 | strong | 15.3 ±0.6 [15–16] (n=3) | 16.7 ±0.6 [16–17] (n=3) | +1.3 | 3.0 / 3.7 | 0.850 |
| claude-opus-5 | strong | 16.0 ±1.0 [15–17] (n=3) | 16.3 ±0.6 [16–17] (n=3) | +0.3 | 3.3 / 3.7 | 0.970 |
| claude-sonnet-5 | strong | 12.7 ±0.6 [12–13] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +2.7 | 6.3 / 4.7 | 0.676 |
| claude-opus-4-8 | weaker | 13.3 ±1.2 [12–14] (n=3) | 14.0 ±1.0 [13–15] (n=3) | +0.7 | 3.3 / 3.7 | 0.896 |
| claude-opus-4-7 | weaker | 14.7 ±1.2 [14–16] (n=3) | 15.0 ±0.0 [15–15] (n=3) | +0.3 | 2.7 / 5.0 | 0.910 |
| claude-sonnet-4-6 | weaker | 15.0 ±1.0 [14–16] (n=3) | 12.0 ±0.0 [12–12] (n=3) | -3.0 | 5.3 / 6.7 | 0.748 |
| claude-opus-4-6 | weaker | 14.0 ±1.0 [13–15] (n=3) | 14.7 ±1.2 [14–16] (n=3) | +0.7 | 4.7 / 4.0 | 0.834 |
| claude-opus-4-5-20251101 | weaker | 13.3 ±0.6 [13–14] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +1.7 | 3.7 / 3.7 | 0.727 |
| claude-haiku-4-5-20251001 | weaker | 8.0 ±1.0 [7–9] (n=3) | 8.3 ±1.2 [7–9] (n=3) | +0.3 | 8.0 / 8.7 | 0.480 |
| **panel** | | **13.5** (n=33) | **14.0** (n=33) | | 4.4 / 4.8 | **8.255** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 1.94 | 1.97 | NOT CONVEYED | 2.08 / 2.17 | INTUITIVE | 1.86 / 1.86 | NOT CONVEYED |
| users_and_interaction | 1.64 | 1.61 | NOT CONVEYED | 1.83 / 1.75 | NOT CONVEYED | 1.52 / 1.52 | NOT CONVEYED |
| how_to_run | 2.39 | 2.64 | INTUITIVE | 2.50 / 2.75 | INTUITIVE | 2.33 / 2.57 | INTUITIVE |
| entry_to_exit | 0.91 | 0.97 | NOT CONVEYED | 1.00 / 1.17 | NOT CONVEYED | 0.86 / 0.86 | NOT CONVEYED |
| parts_and_roles | 1.52 | 1.45 | NOT CONVEYED | 1.75 / 1.83 | NOT CONVEYED | 1.38 / 1.24 | NOT CONVEYED |
| own_vs_external | 1.94 | 2.00 | NEEDS A HINT | 2.00 / 2.00 | INTUITIVE | 1.90 / 2.00 | NEEDS A HINT |
| rules | 1.82 | 1.67 | NOT CONVEYED | 1.92 / 2.00 | NEEDS A HINT | 1.76 / 1.48 | NOT CONVEYED |
| breaks | 1.36 | 1.73 | NOT CONVEYED | 1.58 / 2.17 | NEEDS A HINT | 1.24 / 1.48 | NOT CONVEYED |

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
