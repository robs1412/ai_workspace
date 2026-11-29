#!/bin/zsh
export PATH="/usr/local/opt/php@8.1/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PHP_BIN="${PHP_BIN:-/usr/local/bin/php}"
cd /Users/werkstatt/ai_workspace || exit 1
/usr/local/opt/python@3.15/bin/python3.15 /Users/werkstatt/ai_workspace/scripts/naomi_accounting_poll.py >> /Users/werkstatt/ai_workspace/.private/naomi-accounting/poll.log 2>> /Users/werkstatt/ai_workspace/.private/naomi-accounting/poll-error.log || true
exec /usr/local/opt/python@3.15/bin/python3.15 /Users/admin/.task-flow-launch/runtime/scripts/task_flow_due_runner.py --notify-robert
