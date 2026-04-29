# Bubblewrap + Network Namespace Commentary

## First Impressions

Bubblewrap's whitelist-only model is refreshing after firejail's blacklist
approach. Nothing exists in the sandbox until you `--ro-bind` or `--bind` it
in. This makes the security posture much clearer: if you didn't mount it,
the sandbox can't see it.

The downside is verbosity. Even a basic sandbox invocation is 20+ flags.
Wrapping this in a shell script is essentially mandatory.

## Permissions Model

Bubblewrap itself can run **unprivileged** (with `kernel.unprivileged_userns_clone=1`).
It uses user namespaces to set up the mount namespace, PID namespace, etc.
No SUID binary needed for the core sandbox.

However, **network isolation requires root**. Creating a veth pair and network
namespace requires `CAP_NET_ADMIN`. In this demo we handle this with a
**privileged helper script** (`bwrap-netns-setup.sh`) that the `sandboxer`
user can invoke via a tightly-scoped sudoers rule:

```
sandboxer ALL=(root) NOPASSWD: /usr/local/sbin/bwrap-netns-setup.sh *
```

The helper validates its arguments (alphanumeric namespace names only) and
performs only the specific operations needed: create namespace, create veth,
assign IPs, apply iptables rules. The bwrap process itself then runs
unprivileged inside this pre-created namespace via `ip netns exec ... runuser`.

This is the recommended production pattern: narrow, auditable privilege
escalation for the specific operation that needs it.

## What Surprised Me

- bwrap 0.2.1 (Ubuntu 18.04) doesn't support `--` as an option terminator.
  Had to use a wrapper script instead of inline bash.
- The `--dev /dev` flag helpfully creates `/dev/null`, `/dev/zero`,
  `/dev/urandom`, and `/dev/fd` automatically. nsjail's tmpfs `/dev` does not.
- Getting PhantomJS to work required mounting `/usr/local/share` (for the
  PhantomJS libraries) and `/etc/fonts` (for fontconfig). The explicit mount
  model means you discover these dependencies the hard way.

## When I'd Choose This

For production workloads where I want minimum trusted code in the sandbox
toolchain. bwrap's ~1000 lines of C is far easier to audit than firejail's
codebase. The helper script pattern gives a clean privilege boundary.
