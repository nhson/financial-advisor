# Architecture Decision Records

One file per decision that is hard to reverse or surprising without context: `NNNN-short-title.md`
(`0001-...`, `0002-...`). Write them during grilling, when the decision is made, not afterwards.
Language: Vietnamese.

Shape (keep it short; a paragraph per heading is plenty):

```markdown
# <The decision, stated as a sentence>

<Context: what forced the choice.>

Decision: <what we do.>

Considered and rejected: <the alternatives, and why each lost.>

Consequences: <what this makes easy, what it costs.>

## Update (YYYY-MM-DD)
<Append when the decision is refined. Never rewrite history; supersede with a new ADR if it flips.>
```
