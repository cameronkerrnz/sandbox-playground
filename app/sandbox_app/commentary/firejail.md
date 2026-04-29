# Firejail Commentary

## First Impressions

Firejail is by far the easiest sandbox to get running. A single command with
the right flags and you have filesystem isolation, network filtering, seccomp,
and capability dropping. No helper scripts, no multi-phase setup.

The `--net=br0` bridge networking is particularly elegant -- firejail creates
the veth pair, assigns the IP, and applies your netfilter rules automatically.
Compare this to the manual veth+iptables dance required for bubblewrap.

## The Chroot Approach

Firejail's default mode exposes the entire host filesystem and relies on
`--blacklist` to hide sensitive paths. This is fragile: you must remember to
blacklist every sensitive path (Unix sockets in `/run`, database sockets,
`/etc/shadow`, etc.). Forget one and the sandbox can reach it.

Using `--chroot` inverts this model. The sandbox sees *only* what's in the
chroot directory (`/opt/sandbox-chroot/`). No host paths are visible at all.
The chroot is built by a script that copies specific binaries and their
library dependencies via `ldd`. To add a tool to the sandbox, add it to
the `BINARIES` list in `build-sandbox-chroot.sh` and re-provision.

**Important caveat**: several firejail features are **disabled in chroot
mode**, including `--private-dev`, `--private-tmp`, and `--whitelist`. This
means we cannot use firejail to create per-invocation private `/tmp`
directories or whitelist specific paths inside the chroot. Instead, this
demo uses fixed directories (`/sandbox_input/` and `/sandbox_output/`) in
the chroot tree.

## Concurrency Limitation

Because the I/O directories are fixed paths inside the chroot, **only one
firejail sandbox instance can run at a time**. If two instances ran
concurrently, they would see each other's input and output files. The other
sandboxes (bwrap, nsjail) don't have this limitation because they use
per-invocation bind mounts to unique temp directories.

Possible workarounds for production use:
- Create multiple chroot copies (one per worker)
- Use `--overlay-tmpfs` instead of `--chroot` (but this doesn't hide host
  Unix sockets)
- Accept the serialisation and use a dedicated Celery queue with
  concurrency=1 for firejail jobs

In this demo, firejail is assigned a single bridge IP (10.10.10.2) which
also limits it to one concurrent instance, so the I/O serialisation is
not an additional constraint.

## Permissions Model

Firejail installs as a **SUID root binary**. This is the elephant in the room:
every user on the system can invoke it, and any vulnerability in firejail's
argument parsing or namespace setup code runs with root privileges.

In this demo, the Celery worker (running as `sandboxer`) invokes firejail
directly -- no `sudo` needed. This is convenient but means the SUID binary is
in the attack surface of any process that the sandboxer user runs.

The `--chroot` flag requires firejail to run as root internally (which it does
via SUID), so no additional sudo is needed for the chroot mount.

There have been historical CVEs in firejail's SUID path (e.g. CVE-2022-31214).
If you use firejail in production, keep it updated and consider restricting
which users can execute it via `firecfg` or filesystem permissions.

## What Surprised Me

- Without `--chroot`, firejail exposes *all* Unix domain sockets on the host
  (`/run/snapd.socket`, `/run/dbus/system_bus_socket`, etc.). The blacklist
  model makes this easy to miss.
- With `--chroot`, PhantomJS "just works" because the chroot includes all
  its library dependencies (fontconfig, freetype, libpng, etc.).
- The `--netfilter` file uses raw iptables syntax, which is powerful but
  means you're writing firewall rules in a sandbox config.
- Many useful features (`--private-dev`, `--private-tmp`, `--whitelist`)
  are silently disabled in chroot mode. You only discover this from stderr
  warnings.

## When I'd Choose This

For quick prototyping, developer sandboxing, or anywhere you want "good enough"
isolation with minimal setup cost. The `--chroot` approach makes it suitable
for production too, as long as you're comfortable with the SUID attack surface
and the single-instance concurrency limitation.
