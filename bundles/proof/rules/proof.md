# Proofs

Standards for claims that two definitions agree. `/equivalence-proof` is the procedure; its scripts are in `.claude/skills/equivalence-proof/scripts/`.

- Only a checked proof is a proof: say "proved" only when `proof_check.py check` says "proved" and "approved". Report its output as printed.
- Approved first: the claim (imports, definitions, statement) is approved and locked by the user before a proof starts, and does not change afterwards without a new lock.
- Faithful models: each side is modelled step by step from its source, with the source cited; checked against the code on test inputs, edge cases included, before approval.
- No gaps filled silently: where a paper or the code leaves something open, the choice is a stated hypothesis the user approved.
- Say the limits: a proof over the reals says nothing about rounding, reordering, overflow or code the model leaves out. Name what was proved, what was tested and what was not verified.
- Not equivalent is a result: give the counterexample and both outputs.
- The shared Mathlib store is read-only: never write to it or ask for write access to it.
