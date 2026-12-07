+++
format_version = 2
id = "update-coding-reasoning"
kind = "procedure"
title = "Update Coding Reasoning Protocol"
description = "Compare a proposed coding decision with the coding-reasoning lane; refine or merge overlapping coding rules and add only a distinct one."
argument_name = "context"
argument_description = "the proposed coding rule and a concrete example; asks for the rule if omitted"
+++
# Update Coding Reasoning Protocol

Compare a proposed rule that only fires for a **coding** agent with the fleet's **coding-reasoning lane**. The question is whether it would change a decision.

The lane is fleet memory, but it is its own record type, so a chat agent's awakening never carries it: `awaken` loads its universal layer by type, and the coding lane is not that type. Only `/awaken-coder` reads it, and this procedure is the only one that writes it. Every change to it is therefore a shared change.

*How* the lane is physically read and written is delegated to the active **storage backend**.

## Arguments

`$ARGUMENTS` — the proposed coding rule and a concrete example, from a direct request or a project wrap-up. If either is missing, ask on a direct request; during unattended wrap-up, return `Needs review` for that lesson.

## 1. Compare the decisions

Read the coding lane, and the shared and agent reasoning rules the acting agent already uses (**§ read-coding-lane**). Only coding rules can be changed here; the others are read so that a lesson they already cover is not duplicated in the lane. Use the situation, action and alternative names as clues. Read every plausible rule’s instruction, exceptions, anchor and examples before choosing. A similar title is not proof of overlap; a different title is not proof of novelty.

Apply each candidate to the proposed example, then try the candidates’ own examples. Compare all matches before choosing an outcome:

- **Merge** when two or more active coding rules repeat a decision and one rule can cover their cases clearly. Keep the best-fitting existing rule and its UUID. Draft the combined instruction, preserving distinct conditions, exceptions, anchors and examples. Replay every original example: would the combined rule still prescribe the right action in each? If not, revise it or keep the decisions separate. Never move a rule out of the coding lane just to remove overlap.
- **Skip** when the applicable rules — coding or not — already prescribe the action and need no change, or when you could have worked the instruction out yourself — ordinary care a competent agent brings anyway. Name the covering rules, or say what makes it derivable. A different title or a fresh example alone does not justify a write.
- **Refine** when an existing coding rule guides this decision but needs a correction, narrower limit, or additional case. Preserve the existing UUID and test the revised wording against its previous examples as well as the new one. Distinguish an intentional correction from an accidental loss of coverage. If the rule that needs refining is a shared or agent rule rather than a coding one, report it for `/update-reasoning` instead of editing it here.
- **Add** only when you can name what a competent coding agent would do here by default, why that default is wrong, and a second situation in a different project where the rule changes the action. Strip out steps already covered. If the remaining instruction complements another rule, reference that rule by name and record UUID where it applies; if nothing remains, skip.

If matches remain ambiguous, or a candidate cannot be read, do not infer that a new rule is needed. Resolve the missing information on a direct request; during wrap-up return `Needs review`. Because the lane is shared, present the exact wording and any rules to archive, and obtain explicit agreement before adding, editing or archiving. Without that agreement during wrap-up, defer the change.

## 2. Save the chosen change

For an addition, draft the rule from the reasoning-pattern template: Title (action plus consequence, an emoji, and a PATTERN TYPE tag), Display Name, Why (the pain anchor, kept sharp), Signals, Rule plus the optional Do / Guardrail / Siblings where they add beyond it, and a Final Conclusion. The UUID the body states is the record's own id, so a citation of it can be fetched. For a refinement or merge, keep the Final Conclusion consistent with the instruction. Before merging, check references to the rules being retired. Update active references you are authorized to change; keep historical references resolvable. Skip requires no write.

@start storage id="db-preamble" ref="procedures/memory/storage-backends/{backend}.md" target="all-procedures" applies_to="db"
@end storage
@start storage id="mechanics" ref="procedures/memory/storage-backends/{backend}.md" target="update-coding-reasoning"
@end storage

Return `added`, `refined`, `merged`, or `skipped` with the rule names; for a merge identify the survivor and the archived rules. For `Needs review`, state the proposed change and what is needed. If a required write or verification fails, report what was saved and what remains; an incomplete merge is not `merged`.
