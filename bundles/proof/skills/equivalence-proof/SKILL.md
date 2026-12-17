---
name: equivalence-proof
description: Proves in Lean 4 with Mathlib that two definitions agree, or finds where they differ. Each side is code or a paper's definition, so it checks a rewrite for speed against the original as well as an implementation against its paper. The claim is written down, compared with the code on test inputs, approved and locked by the user, then proved and checked offline by a bundled script that rejects sorry and nonstandard axioms.
argument-hint: "<the two things to compare: files and functions, or a paper's equation and the code>"
disable-model-invocation: true
allowed-tools:
  - Bash(python3 -I "${CLAUDE_SKILL_DIR}/scripts/proof_check.py" check *)
  - Bash(python3 -I "${CLAUDE_SKILL_DIR}/scripts/proof_check.py" status *)
---

# Equivalence proof

Request: $ARGUMENTS

Show that the two definitions named in the request agree, by a proof that Lean checks, or show where they differ.

The risk is a proof of the wrong thing: a Lean model that does not match the code, a claim weakened until it is easy, or a gap filled with an assumption nobody approved. So the claim is compared with the code on test inputs and approved by the user before any proof starts, it cannot change after approval without the user locking it again, and a bundled script, not your reading of Lean's output, says whether it is proved. The standards are in `.claude/rules/proof.md`; this skill is the procedure.

What a proof here covers: the definitions over the real numbers, for every input that meets the claim's hypotheses. What it does not: floating-point rounding, operations reordered by a compiler or a library, overflow, and anything in the code that the model leaves out. Ask the user one question at a time, each with your recommendation and the reason.

## Steps

1. **Agree on the two sides.** For code: the files, functions and the inputs that matter. For a paper: the equation, section and page, from a copy you have read in full (not an abstract); if the paper leaves something open (the range of a sum, an epsilon, where indices start, a normalization), do not choose for it: list each gap and ask how to fill it. Where the authors published code, offer to compare it too.

2. **Check the Lean setup.** The project needs `proofs/` with `lean-toolchain`, `lakefile.toml`, `lake-manifest.json` and a link `proofs/.lake/packages` to a shared store.
   - No store yet: give the user `python3 -I "${CLAUDE_SKILL_DIR}/scripts/lean_store.py" create` to run in their own terminal (it downloads a few GB and refuses to run inside Claude Code), and wait.
   - No `proofs/`: run `python3 -I "${CLAUDE_SKILL_DIR}/scripts/lean_store.py" init`. A `proofs/` without the link (a fresh clone): run `... lean_store.py link`.
   Never change the store or ask for it to be made writable.

3. **Write the claim** in `proofs/<Name>.lean`, top level, no namespace:
   - Imports, then the two definitions, then `def Claim : Prop := ...` stating that they agree under the hypotheses the inputs meet, then a line `-- END CLAIM`. The proof goes after it, as `theorem claim : Claim`.
   - Model each side step by step as written: the same loops (as recursion or list functions), index ranges, masks, tie-breaking and order of results. Put the source (`path:line`, or the paper's equation) in a comment above each definition. Do not simplify a side into what you expect it to equal; that is what the proof is for.
   - Write each definition over a type parameter with the operations it uses passed in or taken from type classes, so it can be used at `ℝ` for the claim and at `Float` for step 4.
   - Mathlib's names change between versions: find each lemma and import by searching the installed sources (`proofs/.lake/packages/mathlib/Mathlib`), not from memory.

4. **Compare the model with the code.** Evaluate both definitions at `Float` on a few small fixed inputs with `#eval` in the proof part, including edge cases (ties, zeros, empty or length-one inputs), and run the code on the same inputs. Report both outputs side by side; they must agree to within rounding. A difference means the model is wrong: fix it before going on.

5. **Have the claim approved.** Show the user the file up to `-- END CLAIM` and explain in plain words what it says, every hypothesis, and what each definition models. Ask them to read it and lock it in their own terminal:
   `python3 -I .claude/skills/equivalence-proof/scripts/proof_check.py lock proofs/<Name>.lean`
   Wait for that. Do not start the proof before it, and do not change anything above the end marker afterwards: if the claim must change, say why and ask the user to lock it again with `--revise`.

6. **Prove it.** Check with `python3 -I "${CLAUDE_SKILL_DIR}/scripts/proof_check.py" check proofs/<Name>.lean` after each change. No `sorry`, no new axioms, no options that skip the kernel. If the claim looks false, look for a counterexample: evaluate both sides on it at `Float`, and for an exact answer at `ℚ` where the definitions allow it.

7. **Report**, with the last lines of the script's output as printed:
   - **Proved** (only if the script says "proved" and "approved"): what holds, under which hypotheses, over the reals.
   - **Tested**: the inputs compared in step 4.
   - **Not verified**: rounding, reordering, overflow, and the parts of the code the model leaves out, named.
   - Or **not equivalent**: the counterexample, both outputs, and which side looks wrong (the code, the paper, or the claim).
   Commit nothing; the user decides whether `proofs/` goes into the repository.
