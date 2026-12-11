# Panel: v2/chart/flask.png

Facts `facts/flask.md`; key `v2/chart/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:27.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 16.0 ±1.0 [15–17] (n=3) | 16.3 ±0.6 [16–17] (n=3) | +0.3 | 1.7 / 3.7 | 0.523 |
| claude-sonnet-5-5 | strong | 18.7 ±0.6 [18–19] (n=3) | 18.7 ±0.6 [18–19] (n=3) | +0.0 | 1.0 / 1.3 | 0.666 |
| claude-opus-5-5 | strong | 18.7 ±0.6 [18–19] (n=3) | 19.0 ±0.0 [19–19] (n=3) | +0.3 | 0.7 / 1.0 | 0.820 |
| claude-opus-5 | strong | 18.0 ±0.0 [18–18] (n=3) | 17.7 ±0.6 [17–18] (n=3) | -0.3 | 2.3 / 2.7 | 0.930 |
| claude-sonnet-5 | strong | 18.0 ±1.0 [17–19] (n=3) | 17.3 ±1.2 [16–18] (n=3) | -0.7 | 4.3 / 3.7 | 0.658 |
| claude-opus-4-8 | weaker | 18.0 ±1.0 [17–19] (n=3) | 18.0 ±0.0 [18–18] (n=3) | +0.0 | 3.3 / 1.0 | 0.900 |
| claude-opus-4-7 | weaker | 19.0 ±0.0 [19–19] (n=3) | 18.3 ±1.2 [17–19] (n=3) | -0.7 | 3.0 / 2.0 | 0.888 |
| claude-sonnet-4-6 | weaker | 16.3 ±0.6 [16–17] (n=3) | 17.3 ±0.6 [17–18] (n=3) | +1.0 | 4.0 / 2.7 | 0.709 |
| claude-opus-4-6 | weaker | 16.7 ±0.6 [16–17] (n=3) | 17.0 ±1.0 [16–18] (n=3) | +0.3 | 3.3 / 2.7 | 0.787 |
| claude-opus-4-5-20251101 | weaker | 16.3 ±1.2 [15–17] (n=3) | 16.3 ±0.6 [16–17] (n=3) | +0.0 | 1.7 / 3.0 | 0.734 |
| claude-haiku-4-5-20251001 | weaker | 14.0 ±1.0 [13–15] (n=3) | 13.3 ±0.6 [13–14] (n=3) | -0.7 | 5.0 / 5.3 | 0.506 |
| **panel** | | **17.2** (n=33) | **17.2** (n=33) | | 2.8 / 2.6 | **8.121** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.67 | 2.73 | INTUITIVE | 2.67 / 2.67 | INTUITIVE | 2.67 / 2.76 | INTUITIVE |
| users_and_interaction | 2.55 | 2.42 | INTUITIVE | 2.92 / 2.83 | INTUITIVE | 2.33 / 2.19 | INTUITIVE |
| how_to_run | 2.97 | 3.00 | INTUITIVE | 3.00 / 3.00 | INTUITIVE | 2.95 / 3.00 | INTUITIVE |
| entry_to_exit | 1.61 | 1.58 | NOT CONVEYED | 1.92 / 1.83 | NOT CONVEYED | 1.43 / 1.43 | NOT CONVEYED |
| parts_and_roles | 2.00 | 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE |
| own_vs_external | 2.00 | 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE |
| rules | 1.97 | 1.91 | NOT CONVEYED | 2.00 / 1.92 | INTUITIVE | 1.95 / 1.90 | NOT CONVEYED |
| breaks | 1.48 | 1.58 | NOT CONVEYED | 1.83 / 1.92 | NOT CONVEYED | 1.29 / 1.38 | NOT CONVEYED |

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
