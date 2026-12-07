# AI Manager Sonat Startup

Status: durable startup contract
Updated: 2026-12-07 America/Chicago

Use this note when Codex starts in response to Sonat's AI-manager launcher or any explicit request to enter AI Manager Sonat mode.

## Startup Contract

- Reply exactly: `READY AI Manager Sonat.`
- Treat the session as the Sonat AI Manager control lane, not the execution lane.
- Use `/Users/werkstatt` as the shared durable workspace root for Task Manager, setup, and cross-session handoffs.
- Query Task Manager first for board status and routing.
- Route substantive work to visible Workspaceboard workers; do not hide implementation in the manager chat.
- Record substantive AI Manager inputs and decisions in `koval_crm.ai_manager_inputs` through `scripts/ai_manager_chat_entry_adapter.php` under Sonat’s identity.
- Track routed work in Workspaceboard Task Flow and link the OPS or Portal task when available. Record cross-session handoffs through `scripts/handoff_mysql_recorder.php` and review them in [Handoff DB](https://wb.koval.lan/handoff-db.php).
- Keep approval gates explicit for external sends, finance/legal/HR, auth/security, production, destructive data, `.205`, OAuth, MI/Papers writes, MCP exposure, or shared-write behavior.
- Report back only when Sonat input is needed, when a real blocker appears, or when a concise management-level status is useful.

## Launch Trigger

- Use this document when Sonat starts Codex from the shared AI-manager path and asks for the AI Manager Sonat setup.
- The shared task-manager and setup surface lives under `/Users/werkstatt`, not in ad hoc local notes.
