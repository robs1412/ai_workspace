# Mac mini audio CPU recovery

On November 18, 2026, `audiomxd` held one CPU core near 100% on the headless Workspaceboard Mac mini. The administrator saved the launchd disable flag, then stopped the process with a direct `SIGTERM`. SIP stayed enabled and the Mac did not reboot.

Connect with `ssh admin@192.168.55.230` and save or confirm the disable flag:

```sh
sudo launchctl disable system/com.apple.audiomxd
sudo launchctl print-disabled system | grep -F com.apple.audiomxd
```

Find the current PID with `pgrep -x audiomxd`. The number below was specific to this incident. Use the current PID and confirm the command is `/usr/libexec/audiomxd` immediately before signaling it:

```sh
ps -p 39428 -o pid,comm
sudo /bin/kill -TERM 39428
```

`launchctl bootout` and `launchctl kill` were denied on this host. Direct `sudo /bin/kill -TERM` succeeded. Use the following checks after a short interval and again after the next planned reboot to verify whether the daemon stays down:

```sh
pgrep -x audiomxd || echo 'audiomxd is stopped'
csrutil status
top -l 2 -s 2 -n 5 -stats pid,cpu,mem,command
curl -fsSL -o /dev/null -w 'Workspaceboard HTTP %{http_code}\n' http://wb.koval.lan/
```

The daemon was absent in the live follow-up, the disable flag was still set, CPU was about 75% idle, and Workspaceboard returned HTTP 200. Startup behavior remains unverified.
