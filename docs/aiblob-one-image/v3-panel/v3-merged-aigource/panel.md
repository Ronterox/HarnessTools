# Panel: v3/merged/aigource.png

Facts `facts/aigource.md`; key `v3/merged/KEY.md`; grader `claude-opus-5-5`; repeats 3; reader effort `medium` where the model has effort; made 2026-12-05 16:08.

Strong readers: Opus/Sonnet 5.x. Weaker readers: every older or smaller model.

## Totals (0–24): mean ±sd [min–max] (n)

| model | group | no key | key | gain | false beliefs no key / key | cost $ |
|-|-|-|-|-|-|-|
| claude-haiku-5-5 | weaker | 14.3 ±0.6 [14–15] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +1.0 | 5.3 / 4.3 | 0.535 |
| claude-sonnet-5-5 | strong | 16.7 ±1.2 [16–18] (n=3) | 16.7 ±0.6 [16–17] (n=3) | +0.0 | 3.0 / 3.0 | 0.717 |
| claude-opus-5-5 | strong | 17.3 ±1.2 [16–18] (n=3) | 18.3 ±1.2 [17–19] (n=3) | +1.0 | 2.7 / 2.0 | 0.927 |
| claude-opus-5 | strong | 17.0 ±0.0 [17–17] (n=3) | 17.7 ±1.5 [16–19] (n=3) | +0.7 | 1.7 / 3.3 | 1.042 |
| claude-sonnet-5 | strong | 15.3 ±0.6 [15–16] (n=3) | 15.3 ±0.6 [15–16] (n=3) | +0.0 | 4.0 / 3.7 | 0.703 |
| claude-opus-4-8 | weaker | 16.3 ±0.6 [16–17] (n=3) | 16.0 ±0.0 [16–16] (n=3) | -0.3 | 2.3 / 2.7 | 0.962 |
| claude-opus-4-7 | weaker | 16.7 ±1.2 [16–18] (n=3) | 16.0 ±0.0 [16–16] (n=3) | -0.7 | 3.7 / 4.0 | 0.976 |
| claude-sonnet-4-6 | weaker | 14.7 ±2.3 [12–16] (n=3) | 14.7 ±0.6 [14–15] (n=3) | +0.0 | 6.3 / 7.0 | 0.757 |
| claude-opus-4-6 | weaker | 14.7 ±0.6 [14–15] (n=3) | 14.7 ±0.6 [14–15] (n=3) | +0.0 | 5.0 / 5.3 | 0.868 |
| claude-opus-4-5-20251101 | weaker | 15.0 ±1.0 [14–16] (n=3) | 15.0 ±0.0 [15–15] (n=3) | +0.0 | 4.7 / 3.3 | 0.787 |
| claude-haiku-4-5-20251001 | weaker | 10.7 ±0.6 [10–11] (n=3) | 8.7 ±1.5 [7–10] (n=3) | -2.0 | 6.3 / 7.0 | 0.468 |
| **panel** | | **15.3** (n=33) | **15.3** (n=33) | | 4.1 / 4.2 | **8.741** |

## Criteria (0–3), pooled over runs

INTUITIVE: no-key mean ≥ 2.0. NEEDS A HINT: no-key < 2.0 and (key ≥ 2.0 or key gains ≥ 0.7). NOT CONVEYED: both < 2.0.

| criterion | no key | key | panel | strong no key / key | strong | weaker no key / key | weaker |
|-|-|-|-|-|-|-|-|
| purpose | 2.03 | 2.03 | INTUITIVE | 2.08 / 2.25 | INTUITIVE | 2.00 / 1.90 | INTUITIVE |
| users_and_interaction | 1.73 | 1.67 | NOT CONVEYED | 1.92 / 1.92 | NOT CONVEYED | 1.62 / 1.52 | NOT CONVEYED |
| how_to_run | 2.12 | 2.00 | INTUITIVE | 2.42 / 2.25 | INTUITIVE | 1.95 / 1.86 | NOT CONVEYED |
| entry_to_exit | 1.09 | 1.09 | NOT CONVEYED | 1.25 / 1.33 | NOT CONVEYED | 1.00 / 0.95 | NOT CONVEYED |
| parts_and_roles | 1.85 | 1.88 | NOT CONVEYED | 2.00 / 2.00 | INTUITIVE | 1.76 / 1.81 | NOT CONVEYED |
| own_vs_external | 2.85 | 2.88 | INTUITIVE | 2.92 / 3.00 | INTUITIVE | 2.81 / 2.81 | INTUITIVE |
| rules | 1.73 | 1.64 | NOT CONVEYED | 2.00 / 1.83 | INTUITIVE | 1.57 / 1.52 | NOT CONVEYED |
| breaks | 1.94 | 2.12 | NEEDS A HINT | 2.00 / 2.42 | INTUITIVE | 1.90 / 1.95 | NOT CONVEYED |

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
