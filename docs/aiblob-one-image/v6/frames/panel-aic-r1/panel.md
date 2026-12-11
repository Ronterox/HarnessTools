# Panel: v6/frames/aic.svg

Rubric `purpose`; facts `facts/aic.md`; key `(none)`; grader `claude-opus-5-5`; repeats 2; reader effort `medium` where the model has effort; made 2026-12-06 02:12.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-opus-5-5 | strong | 19.5 ±0.7 [19–20] (n=2) | – | – | 1.5 / – | 0.662 |
| claude-sonnet-5 | strong | 17.5 ±0.7 [17–18] (n=2) | – | – | 3.0 / – | 0.525 |
| claude-haiku-4-5-20251001 | weaker | 13.0 ±1.4 [12–14] (n=2) | – | – | 10.5 / – | 0.363 |
| **panel** | | **16.7** (n=6) | **–** (n=0) | | 5.0 / – | **1.550** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.50 | – | INTUITIVE | 3.00 / – | INTUITIVE | 1.50 / – | below 2 (no key run) |
| users_and_interaction | 1.83 | – | below 2 (no key run) | 2.00 / – | INTUITIVE | 1.50 / – | below 2 (no key run) |
| how_to_run | 2.33 | – | INTUITIVE | 2.50 / – | INTUITIVE | 2.00 / – | INTUITIVE |
| entry_to_exit | 1.67 | – | below 2 (no key run) | 2.00 / – | INTUITIVE | 1.00 / – | below 2 (no key run) |
| component_reasons | 1.83 | – | below 2 (no key run) | 2.25 / – | INTUITIVE | 1.00 / – | below 2 (no key run) |
| endpoints | 2.50 | – | INTUITIVE | 2.75 / – | INTUITIVE | 2.00 / – | INTUITIVE |
| data_model | 2.00 | – | INTUITIVE | 2.00 / – | INTUITIVE | 2.00 / – | INTUITIVE |
| own_vs_external | 2.00 | – | INTUITIVE | 2.00 / – | INTUITIVE | 2.00 / – | INTUITIVE |

## Readers

| model | name | group | output | effort |
|-|-|-|-|-|
| claude-opus-5-5 | Claude Opus 5.5 | strong | structured outputs | medium |
| claude-sonnet-5 | Claude Sonnet 5 | strong | structured outputs | medium |
| claude-haiku-4-5-20251001 | Claude Haiku 4.5 | weaker | structured outputs | (none) |

## Failures

(none)
