# Panel: v3/merged/aiblob.png

Facts `facts/aiblob.md`; key `v3/merged/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 16:15.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 12.7 ±1.2 [12–14] (n=3) | 14.0 ±0.0 [14–14] (n=3) | +1.3 | 5.0 / 5.7 | 0.619 |
| claude-sonnet-5-5 | strong | 15.0 ±0.0 [15–15] (n=3) | 15.7 ±0.6 [15–16] (n=3) | +0.7 | 3.7 / 3.0 | 0.744 |
| claude-opus-5-5 | strong | 15.7 ±1.2 [15–17] (n=3) | 16.3 ±0.6 [16–17] (n=3) | +0.7 | 2.7 / 2.3 | 0.929 |
| claude-opus-5 | strong | 16.0 ±0.0 [16–16] (n=3) | 14.7 ±0.6 [14–15] (n=3) | -1.3 | 3.0 / 4.3 | 1.035 |
| claude-sonnet-5 | strong | 14.3 ±0.6 [14–15] (n=3) | 14.0 ±1.7 [13–16] (n=3) | -0.3 | 7.7 / 6.3 | 0.760 |
| claude-opus-4-8 | weaker | 15.0 ±0.0 [15–15] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +0.3 | 3.7 / 3.3 | 1.001 |
| claude-opus-4-7 | weaker | 14.7 ±0.6 [14–15] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +0.7 | 4.7 / 4.0 | 0.971 |
| claude-sonnet-4-6 | weaker | 13.3 ±1.5 [12–15] (n=3) | 13.0 ±1.0 [12–14] (n=3) | -0.3 | 4.7 / 6.3 | 0.752 |
| claude-opus-4-6 | weaker | 11.0 ±0.0 [11–11] (n=3) | 12.7 ±1.2 [12–14] (n=3) | +1.7 | 7.3 / 5.7 | 0.852 |
| claude-opus-4-5-20251101 | weaker | 13.3 ±1.5 [12–15] (n=3) | 15.0 ±1.0 [14–16] (n=3) | +1.7 | 5.3 / 4.3 | 0.823 |
| claude-haiku-4-5-20251001 | weaker | 10.3 ±0.6 [10–11] (n=3) | 9.0 ±1.0 [8–10] (n=3) | -1.3 | 6.3 / 8.3 | 0.529 |
| **panel** | | **13.8** (n=33) | **14.1** (n=33) | | 4.9 / 4.9 | **9.017** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 1.85 | 1.91 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.76 / 1.86 | NOT CONVEYED |
| users_and_interaction | 1.64 | 1.67 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.43 / 1.48 | NOT CONVEYED |
| how_to_run | 1.73 | 1.52 | NOT CONVEYED | 1.83 / 1.58 | NOT CONVEYED | 1.67 / 1.48 | NOT CONVEYED |
| entry_to_exit | 1.79 | 1.79 | NOT CONVEYED | 1.92 / 1.92 | NOT CONVEYED | 1.71 / 1.71 | NOT CONVEYED |
| parts_and_roles | 1.85 | 1.94 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.76 / 1.90 | NOT CONVEYED |
| own_vs_external | 2.00 | 1.94 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 1.90 | INTUITIVE |
| rules | 1.24 | 1.45 | NOT CONVEYED | 1.58 / 1.67 | NOT CONVEYED | 1.05 / 1.33 | NOT CONVEYED |
| breaks | 1.67 | 1.88 | NOT CONVEYED | 1.92 / 2.00 | NEEDS A HINT | 1.52 / 1.81 | NOT CONVEYED |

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
