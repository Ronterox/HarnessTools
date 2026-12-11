# Panel: v2/preview/flask.png

Facts `facts/flask.md`; key `v2/preview/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 15:43.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 14.7 ±1.2 [14–16] (n=3) | 17.0 ±1.0 [16–18] (n=3) | +2.3 | 5.0 / 3.3 | 0.545 |
| claude-sonnet-5-5 | strong | 19.3 ±0.6 [19–20] (n=3) | 18.3 ±1.2 [17–19] (n=3) | -1.0 | 1.7 / 1.0 | 0.684 |
| claude-opus-5-5 | strong | 20.0 ±0.0 [20–20] (n=3) | 19.7 ±0.6 [19–20] (n=3) | -0.3 | 0.0 / 0.0 | 0.830 |
| claude-opus-5 | strong | 20.0 ±0.0 [20–20] (n=3) | 19.7 ±1.2 [19–21] (n=3) | -0.3 | 1.0 / 0.0 | 1.001 |
| claude-sonnet-5 | strong | 17.7 ±1.5 [16–19] (n=3) | 17.7 ±1.5 [16–19] (n=3) | +0.0 | 2.7 / 1.3 | 0.673 |
| claude-opus-4-8 | weaker | 17.3 ±1.5 [16–19] (n=3) | 16.3 ±1.2 [15–17] (n=3) | -1.0 | 3.0 / 3.0 | 0.941 |
| claude-opus-4-7 | weaker | 19.0 ±1.0 [18–20] (n=3) | 17.7 ±0.6 [17–18] (n=3) | -1.3 | 1.3 / 2.7 | 0.897 |
| claude-sonnet-4-6 | weaker | 15.3 ±0.6 [15–16] (n=3) | 16.0 ±1.0 [15–17] (n=3) | +0.7 | 5.0 / 5.3 | 0.721 |
| claude-opus-4-6 | weaker | 16.7 ±0.6 [16–17] (n=3) | 18.0 ±0.0 [18–18] (n=3) | +1.3 | 2.0 / 1.7 | 0.772 |
| claude-opus-4-5-20251101 | weaker | 15.3 ±1.5 [14–17] (n=3) | 16.0 ±1.0 [15–17] (n=3) | +0.7 | 2.3 / 2.0 | 0.744 |
| claude-haiku-4-5-20251001 | weaker | 12.3 ±2.1 [10–14] (n=3) | 13.3 ±0.6 [13–14] (n=3) | +1.0 | 4.3 / 3.3 | 0.485 |
| **panel** | | **17.1** (n=33) | **17.2** (n=33) | | 2.6 / 2.2 | **8.294** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.88 | 2.91 | INTUITIVE | 3.00 / 3.00 | INTUITIVE | 2.81 / 2.86 | INTUITIVE |
| users_and_interaction | 2.58 | 2.58 | INTUITIVE | 2.83 / 2.92 | INTUITIVE | 2.43 / 2.38 | INTUITIVE |
| how_to_run | 2.09 | 2.30 | INTUITIVE | 2.75 / 2.75 | INTUITIVE | 1.71 / 2.05 | NEEDS A HINT |
| entry_to_exit | 1.61 | 1.61 | NOT CONVEYED | 1.92 / 1.83 | NOT CONVEYED | 1.43 / 1.48 | NOT CONVEYED |
| parts_and_roles | 2.06 | 2.03 | INTUITIVE | 2.17 / 2.08 | INTUITIVE | 2.00 / 2.00 | INTUITIVE |
| own_vs_external | 2.64 | 2.39 | INTUITIVE | 2.83 / 2.42 | INTUITIVE | 2.52 / 2.38 | INTUITIVE |
| rules | 1.91 | 2.00 | NEEDS A HINT | 2.00 / 2.00 | INTUITIVE | 1.86 / 2.00 | NEEDS A HINT |
| breaks | 1.30 | 1.42 | NOT CONVEYED | 1.75 / 1.83 | NOT CONVEYED | 1.05 / 1.19 | NOT CONVEYED |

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
