# PromptCompiler benchmark note (offline, 2026-12-11)

Measured locally with `PromptCompiler` on synthetic council-shaped prompts
(no network, no provider call). Token numbers are the compiler's documented
`char/4` **ESTIMATE** (`ceil(chars/4)`), not provider-reported usage; provider
usage is recorded post-hoc in response metadata when compilation is enabled.

## Scenario 1 — duplicated system/evidence across history turns

Shape: 1 system instruction (438 chars) repeated as assistant history 4×,
1 evidence block (620 chars) repeated 4× as user turns, 1 final task.
This mirrors council prompts that restate the specialist system text and the
same evidence pack for every role/turn.

| Metric | Raw | Compiled |
| --- | ---: | ---: |
| Characters | 4597 | 1101 |
| Token ESTIMATE (char/4) | 1150 | 276 |

- Reduction: 3496 chars (−76.0%); 7 exact-duplicate blocks removed
  (4 assistant restatements of the system text, 3 duplicate evidence blocks;
  the first occurrence of each is kept).
- No block text was rewritten: kept blocks appear verbatim, in canonical
  order (instructions → schema → protected markers → evidence → history → task).

Reproduce: `tests/contracts/test_prompt_cache.py::test_council_prompt_benchmark_reduction`.

## Scenario 2 — context-budget trim (TEXT mode, budget = 120 ESTIMATE tokens)

Shape: short system rule, one priority-0 evidence block (2000 chars), one
priority-10 evidence block (200 chars), a `[cutoff]` protected marker, task.

| Metric | Raw | Compiled |
| --- | ---: | ---: |
| Characters | 2379 | 374 |
| Token ESTIMATE (char/4) | 595 | 94 |

- The priority-0 evidence block was dropped (1 block); the priority-10 block,
  the cutoff marker, and the task were retained; result is within budget
  (`over_budget=False`).

## Notes

- Savings come only from exact-duplicate removal and explicit-priority
  evidence trimming — never from paraphrasing or summarizing.
- Near-duplicates (even one character different) are kept verbatim.
- Protected content (instructions, schema, source refs, cutoffs,
  negative-evidence markers, task) is never dropped; if protected content
  alone exceeds budget the compiler reports `over_budget=True` instead.
