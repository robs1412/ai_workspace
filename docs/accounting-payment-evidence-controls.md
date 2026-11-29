# Accounting payment evidence and completion controls

Owner instruction: September 14, 2026. Actual accounting entries must never use invented or estimated amounts, dates, bank/card accounts, invoice allocations, or payment events.

Applies to daily bank reconciliation (OPS 378161), vendor payments (378183), approved accounting processing (378173), invoice intake (378246), and monthly card reconciliation (379701). These are controls for the existing tasks, not additional recurring jobs.

## Before recording or proposing a payment

- Identify the company, vendor, exact invoice, amount/currency, source document, and current QBO objects. Check Bills, Purchases, BillPayments, vendor credits, and existing BID holds. Search all relevant bank/card accounts, not only the selected account.
- A QBO BillPayment, zero bill balance, account assignment, memo, or prior handoff is accounting evidence; none independently proves that money moved. An issued check can be QBO-recorded but outstanding. Label it accordingly.
- For an already-executed payment, require the original bank/card transaction or exact owner-confirmed execution evidence. Record its external transaction/check reference, amount, account, source date, and invoice allocation. Owner-confirmed but unposted remains unposted and DO NOT PAY AGAIN, never bank-cleared.
- Do not infer a payment account or date from historical habits, entry timestamps, matching totals, or an invoice's existence. Missing evidence creates a visible exception, not a transaction.
- If a bank debit was categorized as an expense but pays an existing bill, stop another payment. Correct/apply the existing transaction through a supported QBO workflow with authorization. Preserve the real bank amount, date, reference and account; do not add another cash entry or fictitious vendor credit.
- Before bank release, recheck pending/scheduled payments and existing withdrawals as well as QBO open bills. An open bill alone is not authorization to pay it again.
- Forecasts and proposals must be explicitly labeled and separated from accounting actuals. They may never supply missing evidence for a posted transaction or reconciled balance.

## Reconciliation must work in both directions

1. Every source bank/card transaction must match an exact QBO transaction or remain an explicit exception.
2. Every in-scope QBO bank/card posting must match source evidence or be an exact supported timing item such as an issued, outstanding check. Include Purchases, refunds/credits, credit-card and check BillPayments, transfers, journals, deposits, and statement-closing entries as applicable. A QBO-only payment must not disappear from the report because no bank row exists for it.
3. Match the exact account and amount/currency, source transaction and posting dates, external reference, and vendor/invoice allocation. Amount/date coincidence or subset sums only identify candidates. Ambiguous candidates remain unmatched.
4. Separate pending activity, source-cutoff gaps, outstanding checks, duplicate bookkeeping, and duplicate money movement. Do not offset unrelated errors to produce a zero difference. Never insert a plug or change a source date to force a match.
5. Preserve each source filename/ID, covered dates, retrieval time, checksum when available, matching QBO IDs, match counts in both directions, and unresolved count/amount. An old export must retain its original cutoff.

## Visible exceptions and task completion

- Record each unresolved item in BID's existing intake/hold controls with source facts, amount, affected QBO/bank IDs, reason, responsible task/lane, and next check. Paid or owner-confirmed items carry DO NOT PAY AGAIN even if reconciliation is unfinished.
- Keep the original source and the disputed record visible until corrected. Do not call a source reconciled solely because it was archived, a bill reached zero, a CSV imported, the report balanced, or a wrapper/task closed.
- A daily review may be delivered with disclosed exceptions; those exceptions and their follow-up stay open. Never describe the underlying reconciliation or accounting correction as complete while required matching or bank proof is missing.
- Completion proof must state source cutoff, counts/amounts, exact QBO changes, durable readback, unresolved exceptions, and next action. Keep recurrence/ownership intact. Record results in the DB handoff and BID, not as a growing results log inside the recurring task description.
- Deletions and corrections need authorization, an exact pre-change copy, guarded identity/version checks, a supported accounting operation, and post-change readback. Verify no duplicate cash movement, no unsupported credit, and the correct remaining bill balance. Reconciled-period changes require a visible follow-up to verify the affected reconciliation; do not assume the historical close stayed valid.
- Identify the creator only from QBO Audit Log or equivalent source attribution. A subsequent worker repeating a record is not proof that worker created it.

## September 14 examples

- Opici: two $525.45 bank withdrawals exist. An expense entry left the four bills payable; a later bill-payment set closed them. Keep the duplicate recovery separate from the paid bills.
- Chicago Candle: cleared check 7098 is supported; the August 17 credit-card BillPayment 119599 was not present in the card export and was removed with owner approval. Handoff 2151 had incorrectly treated that QBO payment as sufficient proof. This is why QBO-to-bank matching is mandatory.

Owner review: https://www.koval-distillery.com/bid/finance_controls.php?surface=ap-intake-review&history=1
