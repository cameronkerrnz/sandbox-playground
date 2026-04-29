# Bubblewrap + slirp4netns Commentary

## First Impressions

This is the "fully unprivileged" variant, and the orchestration complexity
shows it. The setup chain is: `unshare --user --net` to create namespaces,
then `slirp4netns` to provide userspace networking, then `nsenter` to enter
the namespace, then `bwrap` for filesystem isolation. Four tools chained
together.

The payoff is real though: no kernel veth pair creation, no SUID, no
CAP_NET_ADMIN. This is how rootless Podman works.

## Permissions Model

In theory, this is the **most unprivileged** approach. `unshare --user --net`
creates user and network namespaces without root. slirp4netns provides
networking entirely in userspace. bwrap creates the mount/PID/IPC namespaces.

In practice, we still need **limited sudo** for two things:
1. **Port blocking**: iptables inside the user namespace requires nsenter from
   root to inject rules blocking Redis/PostgreSQL ports on the slirp gateway
   (10.0.2.2). Without this, `--disable-host-loopback` blocks 127.0.0.1 but
   not the gateway IP.
2. **The orchestrator script**: In this demo, the orchestrator runs as root
   (`sudo bash _run_slirp.sh`) because nsenter into a user namespace created
   by another process requires matching UIDs or root.

The sudoers rule is scoped to the specific script path:
```
sandboxer ALL=(root) NOPASSWD: /bin/bash /tmp/sandbox-in-*/_run_slirp.sh
```

A production deployment might avoid this by running the entire orchestration
inside a single process (as Podman does with its conmon runtime).

## What Surprised Me

- slirp4netns's `--disable-host-loopback` is a great default, but it only
  blocks 127.0.0.1. Services bound to the host's real IP (like Redis on
  127.0.0.1 accessed via the gateway 10.0.2.2) still need iptables rules.
- The ~10-20% latency overhead of userspace networking is measurable but
  not a problem for batch workloads like screenshot capture.
- nsenter into a user namespace is surprisingly tricky. The `--user` flag
  must match the target namespace, and permission checks are strict.

## When I'd Choose This

For CI/CD runners, shared development machines, or any environment where
getting root access (even for helper scripts) is politically or technically
impossible. The complexity tax is worth it when "no root at all" is a
hard requirement.
