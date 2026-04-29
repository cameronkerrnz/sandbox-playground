# Sandboxing Your Workloads: A Practical Comparison of Linux Sandbox Technologies

Need to sandbox a workload on your monolithic server environment? Read on to survey the possibilities and see what fits... without having to upgrade your server.

TODO:
- seccomp
- sanitizing environment variables
- debugging (eg. network namespaces and -j LOG ... where did it go? Use -j AUDIT --type=drop ?)
- LOG in a netns disabled by default to prevent host klog spam/rotation. 'echo 1 > /proc/sys/net/netfilter/nf_log_all_netns'  (https://serverfault.com/a/863074/206924). If enabling, consider adding rate limiting to 

---

## Motivations

Every application you run has implicit access to far more than it needs. So assume that your workload is compromised. What might they be able to do?

- Read web-application configuration, environment
- Connect to local, remote (backend) services (eg. Key-value store / Databases / Mail etc.)
- Consume resources
- Connect to local services via IPC (eg. Unix sockets, shared memory)
- Write database and filesystem
- Exfiltrate data
- Escalate to root privileges
- Move laterally in your network
- Gain persistence

### Report generation (my use-case)

Reports that are generated via HTML / Javascript to render a DOM and then exported to PDF can be a vector for compromise, and Javascript XSS vulnerabilities can become server-side remote-execution exploits, allowing the attacker access to the host... eg. web-app configuration, database sockets, key-value stores, other backend APIs, filesystem objects (eg. other customers data), network.

### LLM Agents and Autonomous Code Execution

Large Language Model (LLM) agents are increasingly used to automate tasks, generate code, and even execute code on demand, with OpenClaw being an extreme example. Running LLM agents in a jail ensures that any code they generate or execute is strictly contained, preventing accidental or malicious access to sensitive files, credentials, or network resources. This is especially important as LLMs may be prompted or allowed to fetch URLs, install packages, or run arbitrary scripts.

(Insert image of a drinking bird toy tapping a Y key on a keyboard, with the text '--dangerously-skip-permissions')

### Supply-Chain Attacks

Modern software relies on thousands of third-party dependencies. A single compromised package (e.g., via npm, PyPI, or a container registry) can introduce malware into your environment. By running dependency installation, build, and test steps in a jail, you reduce the risk that a supply-chain attack can access secrets, credentials, or the broader network.

### CI/CD Workloads

Continuous Integration and Continuous Deployment (CI/CD) systems routinely execute untrusted code: build scripts, test suites, and deployment hooks. A compromise in any of these steps can lead to lateral movement or data exfiltration. Jailing each build or test run ensures that even if a malicious script is executed, its impact is limited to the sandbox.

---

## High-level Patterns

To create a sandbox environment, you might send the workload:

- off-machine and run it in an isolated environment
- into a VM, perhaps in the same machine
- **into a container**, which is basically \namespaces with configured isolation properties
- optionally lean on advanced security for isolation (eg. SELinux MCS)
- intercept and emulate syscalls (eg. fakeroot, seccomp)
- use a chroot (old, limited isolation)

You can compare these against isolation, encapsulation, immutability, performance and availability. Not all technologies will be available too (eg. nested virtualisation), and some may be a more natural fit (eg. running in a Lambda conntainer would fit well into AWS cloud environment).

This talk will focus on containerisation that is suitable for monolithic servers.

---

## Namespaces

Limux processes currently see in 8 dimensions, which we call namespaces(7).

In order of appearance: (v2.4) mount, (v2.6) UTS, IPC, PID, network, (v3.8) user, (v4.6) cgroup, (5.6) time

Can you find the one that is least critical?

Container solutions like Docker add to this, orchestrating filesystem, networking, resource limits, etc.

Creating all kinds of namespace, except user namespaces, requires the CAP_SYS_ADMIN capability.

Joining an existing namespace requires CAP_SYS_ADMIN... but there are nuances.

> In order to reassociate itself with a new **network**, [...] namespace, the caller must have the CAP_SYS_ADMIN capability both in its own **user** namespace and in the **user** name‐space that owns the target namespace.

Also, there is a notion of rootless containers, as used by Podman:

- How this is enabled varies, as `kernel.unprivileged_userns_clone` is a Debian patch, defaulting to enabled from Debian 11.
- Mainline kernels (and Redhat based kernels) use `user.max_user_namespaces`. Defaults to enabled from RHEL 8.

cf: unshare(1), namespaces(7), setns(2)

---

## Ballance or Surety

Many applications are already run in a sandbox, and perhaps you don't even recognise it. Containerised workloads running as Snap or Flatpack packages generally add some value by denying things it shouldn't need.

The user may still want to point the application to anywhere in their home directory, etc. But it likely doesn't need access to the likes of ~/.ssh/

Desktop sandboxes work to achieve a ballance; don't inconvenience the user, but prevent an application from going AWOL. This tends to err on the side of allowing access.

Tools such as Firejail aim to fence off parts of the system that an application generally doesn't need, according to some profile. But not hard to fund surprises:

- /data  <-- ah, didn't know about that
- /var/run/redis.sock  <-- thought I asked for no sockets

On the server-side, you typically can have a much more closed view of what a workload may do.

- "I'll give you a minimal filesystem with only what [I know] you need to do the task"
- "It failed because I didn't know it was looking for this _other_ file too"

---

## Transition Escalate

Containment uses namespaces. Namespaces may be created by non-root users if the `/proc/sys/kernel/unprivileged_userns_clone` is 1 (may be 1 in newer systems)

TODO: Survey needed

However, there are two significant limitations:

- Network settings, such as interface management and firewalls, still require CAP_NET_ADMIN.
- If you pre-create a configured network namespace, you still need 

- You must be god-like (CAP_NET_ADMIN) to create a usefully filtered network namespace
- You must be god-like to nsenter an existing sandpit
- Quickly leads to sudo swiss cheese

cf: network_namespaces(7), nsenter(1), namespaces(7), ip-netns(8)

---

## The Challenge of Egress Filtering

One of the hardest problems in sandboxing is controlling **where** a jailed process can connect on the network. For example, you may want to allow access to public websites but block internal services, or restrict a process to a specific API endpoint.

### Why is Egress Filtering Hard?
- **IP address churn:** Many services (e.g., cloud APIs, CDNs) use dynamic IPs or large address ranges.
- **DNS leaks:** A process may resolve a hostname to an IP outside the jail, then connect directly.
- **Bypassing local firewalls:** If the jail has any way to run its own networking stack (e.g., slirp4netns), it may bypass host-level iptables rules.
- **Encrypted traffic:** It's hard to inspect or block HTTPS traffic without a proxy.

### Approaches
- **Host firewall rules (iptables/nftables):** Block or allow specific IPs/ports at the host level. Effective but brittle for dynamic targets.
- **Network namespaces:** Give each jail its own network stack, then tightly control routing and NAT.
- **Application-layer proxies:** Force all outbound traffic through an HTTP/SOCKS proxy. The proxy enforces allow/block policies at the hostname or URL level.
- **DNS filtering:** Use a jailed DNS resolver to block or redirect forbidden domains.
- **Egress API:** The jailed workload is disallowed direct access to the resources such as the network. Instead, it must use a bespoke API (provided by the host or a broker) to request access to outside resources. The API can enforce strict allow/deny policies, log requests, and mediate all egress. This is an example of an ambassador pattern.

### Example: Forcing Proxy Use
To ensure a jail can only access allowed sites, you can:
1. Block all direct outbound traffic from the jail (except to the proxy).
2. Require all HTTP/HTTPS traffic to go through a proxy (e.g., Squid, mitmproxy).
3. Configure the proxy with an allowlist of permitted domains or URLs.

**Caveat:** Some tools (e.g., browsers, curl) may try to bypass proxies or use direct connections. You must enforce proxy use at the network level, not just via environment variables.

---

## Running the Demo: Lima

This project works on Linux x86_64 and Mac with Apple Silicon (ARM64), although not all functionality is available on ARM64 or for some OS versions. CPU emulation is avoided in favour of virtualisation whereever possible.

### Quickstart with Lima (Apple Silicon/ARM64)

1. Install Lima: `brew install lima lima-additional-guestagents`
2. In the `lima/` directory, run:

```sh
cd lima
make create-ubuntu-2404
make start-ubuntu-2404
make provision-ubuntu-2404
make shell-ubuntu-2404
```

3. The app runs inside the VM at `/var/www/sandbox_app`.

3. Open http://localhost:8080 in your browser.

---

## The Contenders

### 1. Firejail

**What it is:** A SUID sandbox that uses Linux namespaces and seccomp-bpf to restrict processes. Designed to be user-friendly; the most "batteries included" option.

**Strengths:**
- Single command to sandbox any application
- Built-in network filtering (`--netfilter`)
- Built-in bridge networking (`--net=br0`)
- Profiles for hundreds of common applications
- Seccomp and capability dropping out of the box

**Trade-offs:**
- SUID root binary (larger attack surface)
- Less granular control than lower-level tools
- Configuration via CLI flags can get unwieldy

**Best for:** Quick deployment, sandboxing desktop applications, environments where simplicity matters more than fine-grained control.

### 2. Bubblewrap + Network Namespace (bwrap + netns)

**What it is:** A minimal, unprivileged sandbox tool originally built for Flatpak. We pair it with a dedicated network namespace (veth pair + iptables) for network isolation.

**Strengths:**
- Very small attack surface (minimal code, no SUID needed for basic use)
- Explicit bind-mount model: nothing is visible unless you allow it
- Composable with standard Linux networking tools

**Trade-offs:**
- No built-in networking -- you must create network namespaces and veth pairs yourself
- Network setup requires root (privileged helper scripts)
- More setup code than firejail

**Best for:** Production deployments where you need fine-grained filesystem control and are willing to manage network plumbing.

### 3. Bubblewrap + slirp4netns (bwrap + slirp)

**What it is:** The same bubblewrap sandbox, but using `slirp4netns` for userspace networking instead of kernel-level veth pairs. This is the same approach used by rootless Podman/Docker.

**Strengths:**
- **Fully unprivileged** -- no root needed for namespace creation or networking
- Uses user namespaces + slirp4netns for NAT without kernel network device creation
- `--disable-host-loopback` blocks direct access to host services by default

**Trade-offs:**
- Userspace networking adds latency (~10-20% for TCP)
- slirp4netns has a smaller feature set than kernel networking
- Still need a privileged helper for iptables port blocking rules
- Slightly more complex orchestration (unshare → slirp4netns → nsenter → bwrap)

**Best for:** Environments where you cannot run as root at all, rootless container workflows, development machines.

### 4. nsjail

**What it is:** A process isolation tool from Google, designed specifically for sandboxing untrusted code. Uses a protobuf configuration format.

**Strengths:**
- Purpose-built for security isolation
- Protobuf config files are expressive and version-controllable
- Built-in cgroup limits (memory, PIDs, CPU)
- Designed for automated/batch use cases
- Comes from Google's security team (battle-tested in their infrastructure)

**Trade-offs:**
- Must be built from source (not in most distro repos)
- Requires root or specific capabilities for full functionality
- Steeper learning curve (protobuf config)
- Smaller community than firejail

**Best for:** Automated sandboxing of untrusted code execution (online judges, CI systems, serverless functions), environments where resource limits are as important as isolation.

---

## Architecture of the Demo

```
                        +-----------------+
                        |   Your Browser  |
                        |  localhost:8080  |
                        +--------+--------+
                                 |
                    +------------+------------+
                    |    Apache httpd (:80)   |
                    |    reverse proxy        |
                    +------------+------------+
                                 |
                    +------------+------------+
                    |  gunicorn → Flask app   |
                    |     (:8000 internal)    |
                    +------------+------------+
                                 |
               +-----------------+-----------------+
               |                                   |
    +----------+----------+             +----------+----------+
    |     PostgreSQL      |             |       Redis         |
    |  (job metadata,     |             |   (Celery broker)   |
    |   result tracking)  |             |                     |
    +---------------------+             +----------+----------+
                                                   |
                                        +----------+----------+
                                        |   Celery Workers    |
                                        |   (concurrency=4)   |
                                        +----------+----------+
                                                   |
                    +----------+----------+--------+--------+
                    |          |          |                  |
               +----+----+  +-+------+  ++--------+  +-----+---+
               | firejail|  | bwrap  |  | bwrap   |  | nsjail  |
               |         |  | +netns |  | +slirp  |  |         |
               +---------+  +--------+  +---------+  +---------+
                    |          |          |                  |
              [bats tests + PhantomJS screenshot capture]
                    |          |          |                  |
              Results saved to /data/<uuid>/
```

### The flow

1. User enters a URL and clicks **Go**
2. Flask creates a job group with 4 sandbox jobs, dispatches to Celery
3. Each Celery worker:
   - Creates temporary I/O directories
   - Renders the bats test file and PhantomJS capture script with the target URL
   - Launches the sandbox with the appropriate tool
   - Inside the sandbox: runs confinement tests, then captures a screenshot
   - Collects results to `/data/<uuid>/`
   - Updates PostgreSQL with pass/fail counts and file paths
4. Frontend polls every 2 seconds, updating each column as results arrive

---

## What the Confinement Tests Prove

Each sandbox runs the same 20+ bats tests. Here's what they verify and why it matters:

### Filesystem isolation

| Test | What it proves |
|------|---------------|
| Cannot read `/data/private.txt` | Host directories not explicitly mounted are invisible |
| Cannot list `/data/` | Even directory enumeration is blocked |
| Cannot read `/etc/shadow` | Sensitive host files are inaccessible |
| Can read from input directory | The sandbox can access its designated input |
| Can write to output directory | The sandbox can produce output |
| Static directory is read-only | Read-only mounts are enforced (no write-through) |
| Cannot write to `/usr` or `/bin` | System directories are protected |

### Network isolation

| Test | What it proves |
|------|---------------|
| Can connect to host port 80 | Explicitly allowed connections work |
| Can reach the internet (HTTP/HTTPS) | Outbound web access works |
| Cannot connect to Redis (6379) | Service-level port blocking is effective |
| Cannot connect to PostgreSQL (5432) | Same for database access |
| Cannot use IPv6 | IPv6 bypass is prevented |
| Cannot access Redis Unix socket | Unix socket access is blocked by filesystem isolation |
| Cannot access PostgreSQL Unix socket | Same for database sockets |

### Process isolation

| Test | What it proves |
|------|---------------|
| Few PIDs visible in `/proc` | PID namespace is active -- cannot enumerate host processes |
| PID 1 is not systemd | The sandbox has its own init, not the host's (unless using systemd-nspawn or similar) |

### Capability restriction

| Test | What it proves |
|------|---------------|
| Cannot mount filesystems | Capabilities are dropped |
| Hostname is different from host | UTS namespace provides hostname isolation |

---

## Network Isolation Strategies Compared

This is where the four tools diverge the most:

### Firejail: Bridge + netfilter

```
Host                          Sandbox
  br0 (10.10.10.1) ←--veth--→ eth0 (10.10.10.2)
       |
  iptables MASQUERADE → eth0 → internet
```

Firejail creates the bridge, assigns the IP, and applies iptables rules from a netfilter file -- all with `--net=br0 --netfilter=rules.net`. One command.

### Bubblewrap + netns: Veth + iptables

```
Host                          Sandbox (network namespace)
  veth-host (10.20.20.1) ←--→ veth-ns (10.20.20.2)
       |
  iptables MASQUERADE → eth0 → internet
  iptables (inside ns): DROP 6379, DROP 5432
```

Requires a privileged helper script to create the namespace and veth pair. More control, more code.

### Bubblewrap + slirp4netns: Userspace NAT

```
Host                          Sandbox (user namespace)
  slirp4netns process ←------→ tap0 (10.0.2.15)
  (userspace TCP/IP stack)       gateway: 10.0.2.2
       |
  slirp4netns handles NAT → internet
  --disable-host-loopback blocks host services
```

No kernel networking at all. slirp4netns runs a userspace TCP/IP stack. This is how rootless containers work. The trade-off is ~10-20% latency overhead.

### nsjail: clone_newnet + veth

```
Host                          Sandbox (nsjail-managed netns)
  veth-host (10.30.30.1) ←--→ veth-ns (10.30.30.2)
       |
  iptables MASQUERADE → eth0 → internet
  iptables (inside ns): DROP 6379, DROP 5432
```

Similar to the bwrap+netns approach, but nsjail's protobuf config makes it declarative. The network namespace is created by a helper script; nsjail handles PID/mount/IPC/UTS namespaces.

### Comparison matrix

| | firejail | bwrap+netns | bwrap+slirp | nsjail |
|---|---|---|---|---|
| Root needed for networking | No (SUID) | Yes (helper) | No* | Yes (helper) |
| Kernel networking | Yes | Yes | No (userspace) | Yes |
| Lines of setup code | ~1 | ~40 | ~30 | ~40 |
| Network latency overhead | None | None | ~10-20% | None |
| Port-level blocking | netfilter file | iptables in ns | iptables + slirp | iptables in ns |
| IPv6 blocking | In netfilter | ip6tables | ip6tables | ip6tables |

*slirp4netns needs a privileged helper only for port-blocking iptables rules

---


## Systemd and Service Supervision

All services inside the VM (gunicorn, Celery, PostgreSQL, Redis, Apache) are managed by **systemd**. This ensures reliable startup, logging, and recovery. You can inspect and control services with `systemctl status <service>` inside the VM.

---

## Privileged vs. Unprivileged Sandboxing

A fundamental tension in sandboxing: **to restrict a process, you often need elevated privileges to set up the restriction.**

### What needs root and why

| Operation | Why root? | Alternatives |
|-----------|-----------|-------------|
| Creating a network namespace with veth | Kernel requires `CAP_NET_ADMIN` | slirp4netns (userspace), firejail SUID |
| Applying iptables rules | Kernel requires `CAP_NET_ADMIN` | Network policy at a higher level (e.g., firewall on the host) |
| Mounting proc/dev inside namespace | Kernel restriction | User namespaces (with `unprivileged_userns_clone=1`) |
| Setting cgroup limits | Kernel requires cgroup write access | cgroupv2 delegation |
| Running nsjail with full features | Needs namespace capabilities | Running nsjail as root, then dropping to unprivileged user inside |


### Two Patterns: Client-Server vs. In-Path Elevation

**Client-Server (Daemon) Model:**
- A privileged daemon (e.g., containerd, dockerd) listens for requests from unprivileged clients.
- All privileged operations (namespace creation, cgroups, networking) are handled by the daemon.
- The app communicates via a socket or API.
- **Pros:** Centralized privilege, easier auditing, robust error handling.
- **Cons:** More moving parts, potential for privilege escalation if the API is not tightly controlled.

**In-Path Elevation (Helper Script) Model:**
- The main app runs unprivileged, but calls out to narrowly-scoped `sudo` helpers for specific tasks (e.g., create veth pair, set iptables rule).
- Each helper validates its arguments and drops privileges as soon as possible.
- **Pros:** Minimal trusted code, easy to audit, no long-lived privileged process.
- **Cons:** More complex orchestration, risk if helpers are too permissive.

**This project uses the in-path elevation model:**
- Celery workers run as the `sandboxer` user.
- Sudo access is granted only to specific, tightly-audited helper scripts.
- All privilege boundaries are explicit and minimal.

---

## Live Demo: What to Try

1. **Basic test:** Enter `https://example.com` and click Go. Watch all four sandboxes run their tests and capture screenshots.
2. **Check confinement:** Look at the bats test output for each sandbox. All filesystem and network isolation tests should pass.
3. **Compare screenshots:** All four sandboxes should produce identical screenshots of the same URL (proving the browser works inside the sandbox).
4. **Try a complex page:** Enter a URL with JavaScript-heavy content. PhantomJS or Playwright will attempt to render it -- some pages may partially load.
5. **SSH in and inspect:**
      - For Vagrant: `vagrant ssh`
      - For Lima: `make shell-ubuntu-2404` (or `limactl shell sandbox-ubuntu-2404`)
      - Then:
           ```bash
           # Check services
           systemctl status sandbox-gunicorn sandbox-celery redis-server postgresql apache2

           # Check the firejail bridge
           ip addr show br0

           # Look at results
           ls -la /data/

           # Try running firejail manually
           firejail --net=br0 --ip=10.10.10.2 --netfilter=/etc/firejail/sandbox-filter.net -- curl http://example.com
           ```

### Tearing down and rebuilding

- For Vagrant:
     ```bash
     vagrant destroy -f && vagrant up   # Complete rebuild from scratch
     vagrant provision                  # Re-run Ansible without rebuilding VM
     ```
- For Lima:
     ```bash
     limactl stop sandbox-ubuntu-2404 && limactl delete sandbox-ubuntu-2404
     make create-ubuntu-2404 start-ubuntu-2404 provision-ubuntu-2404
     ```
vagrant destroy -f && vagrant up   # Complete rebuild from scratch
vagrant provision                   # Re-run Ansible without rebuilding VM
```

---

## Key Takeaways

1. **There is no single best sandbox tool.** Each has trade-offs between ease of use, security surface, privilege requirements, and flexibility.

2. **Filesystem isolation is the foundation.** All four tools enforce it well. The differences are mainly in networking and ergonomics.

3. **Network isolation is where complexity lives.** Simple PID/mount namespaces are easy. Network namespaces with proper routing, NAT, and port-level filtering require real engineering.

4. **Unprivileged sandboxing is possible but has limits.** slirp4netns proves you can sandbox without root, but you trade performance and need workarounds for port blocking.

5. **The privilege escalation pattern matters.** If your sandbox tool needs root, design narrow helper scripts rather than running your application as root.

6. **Test your confinement.** Don't assume your sandbox works -- write tests that verify each isolation property. This demo's bats suite is a starting point.

7. **Defense in depth.** Sandboxing is one layer. Combine it with AppArmor/SELinux profiles, seccomp filters, read-only filesystems, and network policies for robust isolation.

---

## Recommendations by Use Case

| Use case | Recommended tool | Why |
|----------|-----------------|-----|
| Quick desktop app sandboxing | **firejail** | One command, built-in profiles |
| Production web scraping/rendering | **bwrap + netns** | Fine-grained control, proven in Flatpak |
| Rootless environments (CI, dev) | **bwrap + slirp4netns** | No root needed |
| Untrusted code execution (judges, serverless) | **nsjail** | Purpose-built, cgroup limits, Google-proven |
| Flatpak/container runtime | **bubblewrap** | It's what Flatpak uses |

---

## Further Reading

- [Firejail documentation](https://firejail.wordpress.com/)
- [Bubblewrap README](https://github.com/containers/bubblewrap)
- [slirp4netns: scalable rootless networking](https://github.com/rootless-containers/slirp4netns)
- [nsjail: light-weight process isolation](https://github.com/google/nsjail)
- [Linux namespaces(7) man page](https://man7.org/linux/man-pages/man7/namespaces.7.html)
- [seccomp(2) man page](https://man7.org/linux/man-pages/man2/seccomp.2.html)

---

*This demo was built for a developer meetup talk. The source code is a working Vagrant environment you can run yourself.*
