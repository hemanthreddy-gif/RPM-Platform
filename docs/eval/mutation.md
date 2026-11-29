# Clinical-rule mutation results

On 29 November 2026, the isolated Linux runner executed 335 mutations of
`app/clinical_rules`. Tests killed 308 and 27 survived. The score was **91.94%**
(308 / 335), with zero timeouts, errors, untested mutations or skipped mutations.
This measures the tests' sensitivity to these code changes. Clinical review is pending.

From a disposable copy of `backend/` with its locked dependencies, run
`uv sync --locked --all-extras`, `uv run mutmut run --max-children 2`, then
`uv run mutmut results`. Inspect an individual mutation with `uv run mutmut show <name>`.
The configured suite includes boundary, consecutive reading, deduplication metadata,
medication provenance and malformed-fixture tests.

| Function and surviving mutation numbers | Reviewed effect |
| --- | --- |
| `load_rules` 8, 10, 12 | Change the encoding argument or exception message. UTF-8 case is equivalent. A default encoding can vary by host, and the rejection message is not asserted. |
| `_matches` 53, 65 | Replace a false entry with null. Both are false under the existing boolean aggregation. |
| `evaluate_patterns` 15, 50, 88, 118, 132 | End iteration instead of skipping an unsuitable rule or component. Tests could miss suppression of a later valid pattern. |
| `evaluate_patterns` 45–49, 107–110, 113–116, 139 | Change validation of counts, days, component targets or sample minimums. Configured fixture tests do not distinguish every malformed or one-sample configuration. |
| `_pattern_decision` 12, 14, 15 | Change the urgency field or comparison. The current pattern fixtures do not exercise an urgent pattern. |

The last test pass killed four additional mutations affecting overlapping glucose levels and
one affecting the time and status of a self-reported dose. Remaining configuration and
rule-order cases are follow-up test work before introducing new pattern fixtures.
