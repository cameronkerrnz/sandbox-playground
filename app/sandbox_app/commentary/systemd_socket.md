# systemd Socket Activation + bubblewrap Commentary

## Architecture

This sandbox is a hybrid: **systemd** manages the service lifecycle,
socket activation, and cgroup resource limits, while **bubblewrap**
provides the namespace and filesystem isolation. Each tool does what
it does best.

The wrapper script (`sandbox-report-wrapper.sh`) is the glue:
1. `nsenter --net` enters the pre-created network namespace
2. `runuser` drops to the unprivileged sandboxer user
3. `bwrap` creates PID, UTS, IPC, and mount namespaces with a whitelist
   filesystem view

This replaces the earlier approach where the wrapper manually called
`unshare`, `mount -t proc`, `mount -t tmpfs`, `hostname`, etc. bwrap
handles all of that in a single, well-tested binary.

## Why Combine systemd and bwrap?

**systemd alone** (237 on Ubuntu 18.04) can't do everything:
- No `NetworkNamespacePath=` (needs 243+)
- `ProtectSystem=strict` hides nothing from `/run` (sockets are still visible)
- No PID namespace isolation
- No UTS (hostname) isolation
- `InaccessiblePaths` is a blacklist -- must enumerate each path to hide

**bwrap alone** can't do everything:
- No service lifecycle management
- No socket activation
- No cgroup resource limits (memory, task count)
- No automatic instance management for concurrent requests

**Together** they cover all the bases: systemd handles the operations side
(listen, spawn, limit, clean up) and bwrap handles the security side
(namespaces, mounts, isolation).

## Concurrency

`Accept=yes` on the socket unit means systemd spawns a new service
instance per connection. Each instance runs its own bwrap, which creates
independent PID, mount, UTS, and IPC namespaces. All instances share the
pre-created `systemd-sandbox` network namespace.

With `MaxConnections=4`, up to 4 handlers run concurrently, each with
independent cgroup limits (512MB memory, 256 tasks per instance).

This is inherently more concurrent-safe than firejail's chroot approach,
where shared I/O directories limit you to one instance.

## Permissions Model

The wrapper starts as **root** because `nsenter --net` requires
`CAP_SYS_ADMIN`. It immediately drops to `sandboxer` via `runuser`
before invoking bwrap. bwrap runs entirely unprivileged.

On systemd 243+ (Ubuntu 20.04+), `NetworkNamespacePath=` in the unit
file would eliminate root entirely. The service could set `User=sandboxer`
and bwrap would handle all isolation unprivileged.

The Celery worker side is the cleanest of all sandbox types: it just
opens a Unix socket and sends HTTP. No sudo, no helper scripts.

## The inetd/FaaS Analogy

This is architecturally closest to a function-as-a-service platform:
- **Socket** = the API endpoint (like an HTTP load balancer)
- **Instance** = a function invocation (stateless, ephemeral)
- **systemd** = the orchestrator (like Lambda's control plane)
- **bwrap** = the sandbox (like Firecracker)

The handler reads a request, does work, returns a response, and exits.
systemd cleans up. No persistent state between invocations.

## What Surprised Me

- bwrap's `--die-with-parent` is critical: if systemd kills the service
  (timeout, OOM), bwrap's child processes die too. Without it, orphaned
  phantomjs processes could linger.
- The `resolv.conf` symlink chain (`/etc/resolv.conf` -> `/run/systemd/resolve/stub-resolv.conf`)
  is handled cleanly by bwrap: just `--ro-bind` a file with public DNS
  directly to `/etc/resolv.conf`.
- systemd's `MemoryLimit=512M` in the unit file applies to the entire
  cgroup including all bwrap child processes. This is true per-instance
  resource limiting that none of the standalone tools provide as easily.
- The service unit file is dramatically simpler now that bwrap handles
  filesystem isolation. It's just `ExecStart` + `MemoryLimit` + `TasksMax`.

## When I'd Choose This

For production services that need both the operational benefits of systemd
(socket activation, auto-restart, journald logging, cgroup limits) and
the security benefits of bwrap (whitelist filesystem, PID isolation).
The inetd model fits naturally for request-response workloads like
report rendering, document conversion, or code execution sandboxes.
