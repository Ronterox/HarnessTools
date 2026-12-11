# Panel: v2/preview/aigource.png

Facts `facts/aigource.md`; key `v2/preview/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:49.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 14.7 ±0.6 [14–15] (n=3) | 16.0 ±1.0 [15–17] (n=3) | +1.3 | 5.3 / 3.3 | 0.532 |
| claude-sonnet-5-5 | strong | 15.7 ±0.6 [15–16] (n=3) | 16.7 ±0.6 [16–17] (n=3) | +1.0 | 2.3 / 2.7 | 0.712 |
| claude-opus-5-5 | strong | 18.0 ±1.7 [17–20] (n=3) | 18.3 ±1.2 [17–19] (n=3) | +0.3 | 1.3 / 3.0 | 0.913 |
| claude-opus-5 | strong | 18.0 ±2.0 [16–20] (n=3) | 19.3 ±0.6 [19–20] (n=3) | +1.3 | 2.3 / 2.7 | 1.105 |
| claude-sonnet-5 | strong | 15.7 ±0.6 [15–16] (n=3) | 16.0 ±1.0 [15–17] (n=3) | +0.3 | 3.3 / 3.7 | 0.700 |
| claude-opus-4-8 | weaker | 17.3 ±0.6 [17–18] (n=3) | 17.0 ±0.0 [17–17] (n=3) | -0.3 | 1.0 / 2.7 | 0.927 |
| claude-opus-4-7 | weaker | 16.3 ±0.6 [16–17] (n=3) | 15.7 ±0.6 [15–16] (n=3) | -0.7 | 2.3 / 3.7 | 0.974 |
| claude-sonnet-4-6 | weaker | 15.0 ±1.0 [14–16] (n=3) | 15.7 ±1.5 [14–17] (n=3) | +0.7 | 4.7 / 4.3 | 0.752 |
| claude-opus-4-6 | weaker | 16.3 ±1.5 [15–18] (n=3) | 14.3 ±1.5 [13–16] (n=3) | -2.0 | 2.7 / 4.0 | 0.863 |
| claude-opus-4-5-20251101 | weaker | 14.3 ±0.6 [14–15] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +0.7 | 2.7 / 3.0 | 0.786 |
| claude-haiku-4-5-20251001 | weaker | 9.3 ±1.2 [8–10] (n=3) | 9.7 ±1.5 [8–11] (n=3) | +0.3 | 6.3 / 6.7 | 0.466 |
| **panel** | | **15.5** (n=33) | **15.8** (n=33) | | 3.1 / 3.6 | **8.729** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.24 | 2.33 | INTUITIVE | 2.42 / 2.50 | INTUITIVE | 2.14 / 2.24 | INTUITIVE |
| users_and_interaction | 1.85 | 1.79 | NOT CONVEYED | 2.08 / 2.00 | INTUITIVE | 1.71 / 1.67 | NOT CONVEYED |
| how_to_run | 2.24 | 2.24 | INTUITIVE | 2.50 / 2.83 | INTUITIVE | 2.10 / 1.90 | INTUITIVE |
| entry_to_exit | 1.09 | 1.15 | NOT CONVEYED | 1.25 / 1.50 | NOT CONVEYED | 1.00 / 0.95 | NOT CONVEYED |
| parts_and_roles | 1.85 | 1.88 | NOT CONVEYED | 2.00 / 1.92 | INTUITIVE | 1.76 / 1.86 | NOT CONVEYED |
| own_vs_external | 2.67 | 2.85 | INTUITIVE | 2.67 / 3.00 | INTUITIVE | 2.67 / 2.76 | INTUITIVE |
| rules | 1.61 | 1.55 | NOT CONVEYED | 1.75 / 1.67 | NOT CONVEYED | 1.52 / 1.48 | NOT CONVEYED |
| breaks | 1.97 | 2.00 | NEEDS A HINT | 2.17 / 2.17 | INTUITIVE | 1.86 / 1.90 | NOT CONVEYED |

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
