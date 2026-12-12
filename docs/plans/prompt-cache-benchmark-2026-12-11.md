# PromptCompiler benchmark note (offline, 2026-12-11)

Measured locally with `PromptCompiler` on synthetic council-shaped prompts
(no network, no provider call). Token numbers are the compiler's documented
`char/4` **ESTIMATE** (`ceil(chars/4)`), not provider-reported usage; provider
usage is recorded post-hoc in response metadata when compilation is enabled.

## Scenario 1 — duplicated system/evidence across history turns

Shape: system instruction (438 chars) sent 3× as system messages, repeated
4× as assistant history, 1 evidence block (620 chars) repeated 4× as user
turns, 1 final task. Dedup is scoped within kind, so the instruction,
history, and evidence copies each collapse to one.

| Metric | Raw | Compiled |
| --- | ---: | ---: |
| Characters | 5435 | 1532 |
| Token ESTIMATE (char/4) | 1359 | 383 |

- Reduction: 3903 chars (−71.8%); 8 exact-duplicate blocks removed
  (2 duplicate system messages, 3 duplicate history turns, 3 duplicate
  evidence blocks; the first occurrence of each kind/content is kept).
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
- Untagged messages are protected by default; only explicitly tagged
  `[evidence priority=N]` blocks are droppable. Tool-result tags are
  stripped before classification (tool content is untrusted).
