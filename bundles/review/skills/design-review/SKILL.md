---
name: design-review
description: Reviews a design document or ADR from five perspectives (operability, ML and data validity, API contract, security and privacy, red team) with read-only critics that have not seen this conversation, then verifies and merges their findings. Use before implementing a design.
argument-hint: "<path to design doc or ADR> [focus]"
disable-model-invocation: true
---

# Design review

Request: $ARGUMENTS

Do not modify the document or any other file during the review.

1. **Read the document** named in the request, and note its stated goal, the decisions it makes and the files or documents it points to. If no document is named or it does not exist, ask for it and stop.

2. **Start five `design-critic` agents in the same turn**, one per perspective: `operability`, `ml-data`, `api-contract`, `security-privacy`, `red-team`. Give each the document path, its perspective and the focus from the request, and nothing else from this conversation. Skip a perspective only when it clearly does not apply (for example `api-contract` for a design with no interface), and say which one you skipped.

3. **Verify the evidence.** For each finding, confirm that the quoted text is in the document (or the code) and says what the finding claims. Drop findings that fail, and say how many.

4. **Merge.** Combine duplicates across perspectives. Keep findings with confidence 80 or more, and any blocker regardless of confidence. Do not add findings of your own; put your own observations in a separate, labelled list.

5. **For an ADR**, also check that it lists the alternatives considered, states the consequences, and says what would make the decision worth revisiting.

6. **Report**, most severe first: claim, evidence with location, severity, which perspectives raised it, and the alternative or question. Then the questions the document must answer before implementation, and what the review did not cover. Write the report to a file only if the user asks.
