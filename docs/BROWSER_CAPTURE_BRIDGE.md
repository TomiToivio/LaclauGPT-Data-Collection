# Browser capture: how a Windows browser reaches a WSL backend

The Firefox collector posts to `http://127.0.0.1:8765/capture`. On a single-machine install that is
one loopback and everything just works. On the WSL2 laptop it is two machines sharing the same
address, and the capture path fails in the least visible way possible: the backend is healthy, the
extension is installed, the cron looks fine, and every post is refused on the Windows side.

## The rule

The capture backend binds loopback only. Anything else is refused at three layers —
`ai26_browser.run_backend`, `capture_server.CaptureServer` and `deployment.validate_profile` — because
a capture surface reachable from the network is a different privacy posture from one that is not.

## The one exception, and how to ask for it

`LACLAUGPT_BROWSER_ALLOW_BRIDGE=1` permits a non-loopback bind. It exists for exactly one situation:

```
WSL2 (NAT)                      Windows
┌───────────────────────┐      ┌────────────────────────┐
│ backend 127.0.0.1:8765│  ✗   │ Firefox → 127.0.0.1:8765│
│ backend 0.0.0.0:8765  │  ✓   │ Firefox → 127.0.0.1:8765│   (localhost forwarding)
└───────────────────────┘      └────────────────────────┘
```

WSL2 forwards a listener bound to `0.0.0.0` to the Windows host's own `localhost`, so the extension
needs no change and no new host permission. The listener is still unreachable from the LAN, because
NAT does not route inbound connections to the guest.

Set it in `data/config/<study>-localhost.env` next to `LACLAUGPT_BROWSER_HOST=0.0.0.0`, and only for
that host. Do not set it on Laskin, where nothing needs to bridge.

## The cleaner alternative, when a restart is acceptable

`%USERPROFILE%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
```

Mirrored networking puts WSL on the host's stack, so one `127.0.0.1` is genuinely enough and the
bridge flag can be removed. It takes effect only after `wsl --shutdown`, which terminates the WSL
session — including any agent working inside it.

## Verifying it

```bash
curl -s http://127.0.0.1:8765/status          # from WSL, and from Windows if you can
ss -ltn | grep 8765                          # 0.0.0.0:8765 with the bridge, 127.0.0.1:8765 without
python scripts/ai26_capture_path_probe.py    # posts the extension's exact envelope; prints the
                                             # stored record's host, execution and handoff
```

`scripts/ai26_localhost_readiness.py` reports the networking mode and whether the Windows Firefox
profile that actually runs the collector is visible, so this is not left to memory.
