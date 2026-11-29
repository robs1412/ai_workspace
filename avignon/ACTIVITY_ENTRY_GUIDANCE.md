# Avignon Activity Entry Guidance

Updated: 2026-05-18

This is the standing Avignon guidance for Portal activity creation and activity follow-up.

- If Sonat asks Avignon to create a Portal activity tied to a distributor, use the distributor contact as the activity contact by default.
- If Sonat names a different account, use the named account instead of the distributor default.
- If the activity is about a distributor contact, Sonat should usually say so explicitly. If the account, contact, or attachment target is unclear, ask Sonat immediately before creating the activity.
- When an activity request is blocked for any reason, Sonat must be told right away in plain English.
- A blocked activity request should say what is missing, what Avignon already confirmed, and the next step needed to finish the Portal entry.
- Do not guess at account or contact matching when Sonat has not specified the target clearly enough to avoid a bad CRM write.

## Requests With Multiple Items

- Track each requested activity, follow-up task, reminder, and future meeting separately against the verified existing contact/account. One unresolved field must not hold independent items that have all required facts.
- Keep future meetings distinct from completed activities. If the timezone is unconfirmed, preserve the proposed date and local time as unconfirmed in task state; do not put the meeting on a calendar until Sonat confirms the timezone. Continue the other authorized entries.
- A reminder is complete only after verifying both the durable owner/due/status task and the approved mechanism that will deliver the reminder. A note saying "email Sonat" is not delivery proof. Preserve an unconditional reminder even if the underlying program never launches.
- Before reporting completion, read back each item’s record id, correct contact/account links, owner, dates, type/status, and requested notes. Report any remaining item separately with its exact blocker; do not describe the entire request as complete while one item is missing.
- If routing or worker access fails, retain the full source brief and per-item state in Task Flow and the DB handoff ledger. Record the technical recovery owner and next step; do not ask Sonat to reconstruct a brief already present in the source.
