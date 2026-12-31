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
