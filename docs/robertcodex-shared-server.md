# Robert's manual shared-server launcher

The no-argument `scripts/robertcodex` launch used by Robert AI / cmux starts
`scripts/robertcodex_shared.cjs`. It connects the terminal to the existing local
Codex daemon through a private Unix socket. The adapter adds Robert's four
`CODEX_OWNER_*` shell-environment settings to `thread/start` and `thread/resume` requests.
It sends no automatic user prompt and does not execute model turns itself.

This is required for Codex 0.159.0: passing these values as CLI `-c` overrides
forces embedded mode. Simply using `--remote unix://` with those overrides
avoids the warning but does not preserve the owner settings.

The adapter uses Node and the workspace's existing `ws` module. Its socket
directory has mode 0700 and the socket has mode 0600. It removes both on normal
exit. It can start a stopped daemon but never restarts an existing daemon.
Connection failures stop the launch rather than silently dropping owner identity.

After exit, the adapter prints a reconnect command using `robertcodex resume ID`.
Use that final command: the CLI's preceding hint contains the temporary socket,
which has already been removed. A direct `codex --remote unix:// resume ID`
resets the owner environment; the Robert launcher restores it when resuming.
Other explicit argument-bearing `robertcodex` calls
retain their previous CLI behavior and may still show the embedded-mode warning.

Verification on 2026-09-29, Codex CLI and daemon 0.159.0:

- Bash and Node syntax checks passed.
- Actual no-argument launcher opened a blank session without the embedded warning.
- A shell command inside that session returned `1|Robert|ai-manager-robert|ai`.
- Private directory/socket modes were verified; no runtime directory remained
  after the terminal exited successfully.
- `robertcodex --version` retained its previous behavior.
- `robertcodex resume ID` reattached through the shared server and again returned
  all four correct owner values; its temporary socket was cleaned up on exit.

This changes only the manual launcher; there is no OPS/Workspaceboard integration.
