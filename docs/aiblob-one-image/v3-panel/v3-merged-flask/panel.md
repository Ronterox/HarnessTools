# Panel: v3/merged/flask.png

Facts `facts/flask.md`; key `v3/merged/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 16:00.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 18.3 ±0.6 [18–19] (n=3) | 16.3 ±0.6 [16–17] (n=3) | -2.0 | 1.0 / 2.0 | 0.517 |
| claude-sonnet-5-5 | strong | 19.3 ±0.6 [19–20] (n=3) | 18.3 ±1.5 [17–20] (n=3) | -1.0 | 0.7 / 1.0 | 0.667 |
| claude-opus-5-5 | strong | 18.7 ±1.2 [18–20] (n=3) | 18.7 ±1.2 [18–20] (n=3) | +0.0 | 0.3 / 1.3 | 0.855 |
| claude-opus-5 | strong | 18.7 ±0.6 [18–19] (n=3) | 19.3 ±0.6 [19–20] (n=3) | +0.7 | 1.0 / 0.3 | 0.973 |
| claude-sonnet-5 | strong | 18.7 ±0.6 [18–19] (n=3) | 19.3 ±0.6 [19–20] (n=3) | +0.7 | 3.3 / 2.3 | 0.665 |
| claude-opus-4-8 | weaker | 18.0 ±1.0 [17–19] (n=3) | 17.7 ±0.6 [17–18] (n=3) | -0.3 | 0.3 / 1.0 | 0.897 |
| claude-opus-4-7 | weaker | 17.7 ±0.6 [17–18] (n=3) | 18.3 ±0.6 [18–19] (n=3) | +0.7 | 0.7 / 0.7 | 0.855 |
| claude-sonnet-4-6 | weaker | 17.0 ±0.0 [17–17] (n=3) | 17.0 ±1.0 [16–18] (n=3) | +0.0 | 2.7 / 1.7 | 0.685 |
| claude-opus-4-6 | weaker | 18.3 ±0.6 [18–19] (n=3) | 18.7 ±0.6 [18–19] (n=3) | +0.3 | 1.0 / 2.3 | 0.795 |
| claude-opus-4-5-20251101 | weaker | 17.0 ±1.0 [16–18] (n=3) | 16.3 ±1.5 [15–18] (n=3) | -0.7 | 1.7 / 1.7 | 0.776 |
| claude-haiku-4-5-20251001 | weaker | 12.0 ±0.0 [12–12] (n=3) | 11.7 ±1.5 [10–13] (n=3) | -0.3 | 6.3 / 6.0 | 0.461 |
| **panel** | | **17.6** (n=33) | **17.4** (n=33) | | 1.7 / 1.8 | **8.146** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.88 | 2.82 | INTUITIVE | 3.00 / 3.00 | INTUITIVE | 2.81 / 2.71 | INTUITIVE |
| users_and_interaction | 2.24 | 2.21 | INTUITIVE | 2.42 / 2.58 | INTUITIVE | 2.14 / 2.00 | INTUITIVE |
| how_to_run | 2.73 | 2.67 | INTUITIVE | 3.00 / 2.75 | INTUITIVE | 2.57 / 2.62 | INTUITIVE |
| entry_to_exit | 1.73 | 1.73 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.57 / 1.57 | NOT CONVEYED |
| parts_and_roles | 2.12 | 2.18 | INTUITIVE | 2.17 / 2.42 | INTUITIVE | 2.10 / 2.05 | INTUITIVE |
| own_vs_external | 2.00 | 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE |
| rules | 1.97 | 1.97 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.95 / 1.95 | NOT CONVEYED |
| breaks | 1.94 | 1.85 | NOT CONVEYED | 2.25 / 2.17 | INTUITIVE | 1.76 / 1.67 | NOT CONVEYED |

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
