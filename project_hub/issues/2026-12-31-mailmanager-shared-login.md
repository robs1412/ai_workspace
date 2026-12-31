# Shared KOVAL sign-in for MailManager

Master incident ID AI-INC-20261231-MAILMANAGER-SSO-01. Opened December 31, 2026 for Robert. Awaiting a signed-in test.

## Scope

MailManager 0.30.0 makes OPS, Workspaceboard and ThoughtAtlas optional. Existing inbox profiles retain their actions. New profiles opt in under Settings → Add-ons.

## Symptoms

Personal Quick Add required a separate local OPS session. The hosted connector was missing.

## Root cause

The desktop origin and hosted KOVAL site have separate login sessions. The production checkout also predated the MailManager integrations.

## Repo logs

- OPS 9a14fe2 deployed by approved fast-forward from e384dc8. Reuse the existing hosted login with explicit consent. Check the active account and limit requests to the approved actions.
- MailManager 1b44110 pushed. The connected tab retains the login. Personal Quick Add verifies the saved record. Workspaceboard checks identity before the existing authorized adapter starts a session and verifies sidebar registration and insertion. No changes to the board's separate web access policy.
- The mail lock, Google account sign-in and ThoughtAtlas are independent.

## Verification notes

Live and local browser checks reached shared login. Unauthenticated and cross-origin requests were rejected. All 96 Node tests and 31 Python tests passed. The Chrome test used simulated accounts, task records and sessions. The four checkout compatibility checks passed.

## Rollback plan

Disable the affected add-ons under Settings. Any production rollback requires owner approval.

## Follow-ups

Apply the update after unlocking the local app. Verify personal task creation and a new Workspaceboard draft from a signed-in profile. Confirm the notification table fix against the reported LinkedIn email.

## December 31 follow-up

MailManager 0.30.2 fbcaca0 addressed collapsed spreadsheets and attachment previews. Verified the reported table with blocked network access. MailManager 0.31.0 66027e9 and OPS 98cf6a0 add a limited in-memory grant for closing the consent tab, project and account choices, assignee chips and additional task fields. OPS 9a14fe2 remains live pending approval for the second pull. Earlier guidance to keep the tab open applies only to that older deployment.

The local app is running 0.30.0 with the updater locked. ThoughtAtlas now runs 1.8.4. A synthetic Workspaceboard draft was verified live without submitting it. All 127 MailManager tests passed along with OPS scope, task field and local browser checks, the ThoughtAtlas exact-note test and the suite compatibility check. The signed-in hosted flow still needs verification after rollout.

## December 31 rollout

OPS 98cf6a0 is deployed. Hosted consent assets and origin checks passed. Personal task creation still needs an authenticated browser check. MailManager 0.32.0 (2312205) saves verified session and note links, separates Local AI controls, adds reviewable conversation context and Follow-ups, previews saved mail during refresh and supports scanned XLSX reports in Quick Look. All 134 tests passed. The four application manifests are compatible.

The local service still runs 0.31.1. Use the authenticated updater for 0.32.0. Quick Look rendered a synthetic Excel report. Chrome tests reproduce and correct an empty blocked-avatar gutter in a LinkedIn-style card. Verify the specific Power BI attachment and LinkedIn email in the signed-in mailbox.

## Phase 3 release candidate

MailManager 316789a (0.33.0) and OPS 5a78aca are pushed to main. The suite now requires the matching OPS revision. App lock can optionally protect a browser-specific KOVAL grant between unlocks. Recovery checks hosted identity and keeps the original expiry. Disconnect removes saved access. Account identity and expiry checks remain mandatory.

Sync links now and optional five-minute sync use hashed source references for up to 100 loaded messages and reminders. Updated OPS checks up to 500 recent matching descriptions, limited to the actor and owner. Quick Add warns about prior tasks. New Workspaceboard sessions use a reference in the title to identify an existing live owned session. Existing titles and edited source fields may prevent a match. Task completion can resolve explicitly linked follow-ups. No tasks or messages were sent for tests.

The app also includes local category corrections, a briefing, mailbox writing preferences, IMAP Message-ID lookup and fixes for hidden preheaders, photo layouts and clipped calendar labels. Private mail and comparison captures were excluded from Git.

Verification included 110 Node tests, 32 Python tests, OPS PHP checks, a local login redirect, consent asset comparison, suite compatibility and update preflight. The local service last reported 0.32.0. Pending explicit production pull approval for OPS 5a78aca and a normal authenticated MailManager update. Verify signed-in sync across Macs before closing live acceptance. Disable link sync and the remember option in Settings if needed.
