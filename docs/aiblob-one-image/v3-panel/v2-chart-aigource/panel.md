# Panel: v2/chart/aigource.png

Facts `facts/aigource.md`; key `v2/chart/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:32.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 13.0 ±1.0 [12–14] (n=3) | 12.7 ±0.6 [12–13] (n=3) | -0.3 | 3.3 / 3.3 | 0.511 |
| claude-sonnet-5-5 | strong | 14.7 ±0.6 [14–15] (n=3) | 14.0 ±0.0 [14–14] (n=3) | -0.7 | 2.3 / 1.7 | 0.684 |
| claude-opus-5-5 | strong | 14.3 ±0.6 [14–15] (n=3) | 15.0 ±0.0 [15–15] (n=3) | +0.7 | 3.3 / 2.3 | 0.830 |
| claude-opus-5 | strong | 14.3 ±1.5 [13–16] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +0.7 | 3.7 / 2.3 | 0.923 |
| claude-sonnet-5 | strong | 11.3 ±0.6 [11–12] (n=3) | 12.0 ±0.0 [12–12] (n=3) | +0.7 | 7.3 / 5.0 | 0.641 |
| claude-opus-4-8 | weaker | 13.7 ±0.6 [13–14] (n=3) | 14.3 ±1.2 [13–15] (n=3) | +0.7 | 2.7 / 3.0 | 0.844 |
| claude-opus-4-7 | weaker | 13.7 ±1.5 [12–15] (n=3) | 13.7 ±1.2 [13–15] (n=3) | +0.0 | 4.3 / 3.0 | 0.843 |
| claude-sonnet-4-6 | weaker | 12.0 ±0.0 [12–12] (n=3) | 12.3 ±0.6 [12–13] (n=3) | +0.3 | 5.0 / 6.0 | 0.682 |
| claude-opus-4-6 | weaker | 13.0 ±1.0 [12–14] (n=3) | 12.0 ±1.0 [11–13] (n=3) | -1.0 | 4.7 / 5.7 | 0.762 |
| claude-opus-4-5-20251101 | weaker | 12.0 ±1.0 [11–13] (n=3) | 12.7 ±1.5 [11–14] (n=3) | +0.7 | 3.7 / 3.0 | 0.721 |
| claude-haiku-4-5-20251001 | weaker | 8.7 ±0.6 [8–9] (n=3) | 9.3 ±2.1 [7–11] (n=3) | +0.7 | 7.0 / 7.0 | 0.466 |
| **panel** | | **12.8** (n=33) | **13.0** (n=33) | | 4.3 / 3.8 | **7.908** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 1.91 | 1.94 | NOT CONVEYED | 2.00 / 2.08 | INTUITIVE | 1.86 / 1.86 | NOT CONVEYED |
| users_and_interaction | 1.70 | 1.52 | NOT CONVEYED | 1.75 / 1.50 | NOT CONVEYED | 1.67 / 1.52 | NOT CONVEYED |
| how_to_run | 2.24 | 2.33 | INTUITIVE | 2.50 / 2.50 | INTUITIVE | 2.10 / 2.24 | INTUITIVE |
| entry_to_exit | 1.00 | 1.03 | NOT CONVEYED | 1.08 / 1.17 | NOT CONVEYED | 0.95 / 0.95 | NOT CONVEYED |
| parts_and_roles | 1.45 | 1.39 | NOT CONVEYED | 1.67 / 1.75 | NOT CONVEYED | 1.33 / 1.19 | NOT CONVEYED |
| own_vs_external | 2.00 | 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE |
| rules | 1.00 | 0.94 | NOT CONVEYED | 1.00 / 1.00 | NOT CONVEYED | 1.00 / 0.90 | NOT CONVEYED |
| breaks | 1.48 | 1.85 | NOT CONVEYED | 1.67 / 2.00 | NEEDS A HINT | 1.38 / 1.76 | NOT CONVEYED |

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
