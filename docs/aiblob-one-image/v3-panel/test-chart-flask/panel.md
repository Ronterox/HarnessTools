# Panel: v2/chart/flask.png

Facts `facts/flask.md`; key `v2/chart/KEY.md`; grader `claude-opus-5-5`; repeats 1; reader effort `medium` where the model has effort; made 2026-12-05 15:05.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 16.0 (n=1) | 16.0 (n=1) | +0.0 | 3.0 / 1.0 | 0.174 |
| claude-sonnet-5-5 | strong | 19.0 (n=1) | 18.0 (n=1) | -1.0 | 1.0 / 2.0 | 0.227 |
| claude-opus-5-5 | strong | 19.0 (n=1) | 19.0 (n=1) | +0.0 | 2.0 / 1.0 | 0.278 |
| claude-opus-5 | strong | 18.0 (n=1) | 20.0 (n=1) | +2.0 | 2.0 / 2.0 | 0.303 |
| claude-sonnet-5 | strong | 18.0 (n=1) | 17.0 (n=1) | -1.0 | 1.0 / 4.0 | 0.227 |
| claude-opus-4-8 | weaker | 17.0 (n=1) | 17.0 (n=1) | +0.0 | 3.0 / 3.0 | 0.306 |
| claude-opus-4-7 | weaker | 17.0 (n=1) | 17.0 (n=1) | +0.0 | 4.0 / 3.0 | 0.288 |
| claude-sonnet-4-6 | weaker | 16.0 (n=1) | 16.0 (n=1) | +0.0 | 4.0 / 6.0 | 0.234 |
| claude-opus-4-6 | weaker | 17.0 (n=1) | 17.0 (n=1) | +0.0 | 2.0 / 3.0 | 0.263 |
| claude-opus-4-5-20251101 | weaker | 17.0 (n=1) | 16.0 (n=1) | -1.0 | 1.0 / 3.0 | 0.248 |
| claude-haiku-4-5-20251001 | weaker | 13.0 (n=1) | 12.0 (n=1) | -1.0 | 7.0 / 8.0 | 0.154 |
| **panel** | | **17.0** (n=11) | **16.8** (n=11) | | 2.7 / 3.3 | **2.703** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.55 | 2.45 | INTUITIVE | 2.75 / 2.75 | INTUITIVE | 2.43 / 2.29 | INTUITIVE |
| users_and_interaction | 2.55 | 2.36 | INTUITIVE | 3.00 / 2.50 | INTUITIVE | 2.29 / 2.29 | INTUITIVE |
| how_to_run | 3.00 | 3.00 | INTUITIVE | 3.00 / 3.00 | INTUITIVE | 3.00 / 3.00 | INTUITIVE |
| entry_to_exit | 1.64 | 1.64 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.43 / 1.43 | NOT CONVEYED |
| parts_and_roles | 2.00 | 2.00 | INTUITIVE | 2.00 / 2.25 | INTUITIVE | 2.00 / 1.86 | INTUITIVE |
| own_vs_external | 2.00 | 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE | 2.00 / 2.00 | INTUITIVE |
| rules | 1.91 | 1.91 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.86 / 1.86 | NOT CONVEYED |
| breaks | 1.36 | 1.45 | NOT CONVEYED | 1.75 / 2.00 | NEEDS A HINT | 1.14 / 1.14 | NOT CONVEYED |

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
