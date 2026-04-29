import json
import os
from flask import request, jsonify, render_template
from sandbox_app.api import bp
from sandbox_app import db
from sandbox_app.models import JobGroup, SandboxJob
from sandbox_app.celery_app import celery

SANDBOX_TYPES = ['firejail', 'bwrap_netns', 'bwrap_slirp', 'nsjail', 'docker', 'systemd_socket']
RENDERERS_CONFIG_PATH = '/etc/sandbox-renderers.json'


def _load_renderers_config():
    """Load renderer availability from provisioning-time config."""
    try:
        with open(RENDERERS_CONFIG_PATH) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {'available': ['phantomjs'], 'default': 'phantomjs'}

COMMENTARY_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'commentary')

SANDBOX_INFO = {
    'firejail': {
        'label': 'Firejail',
        'pros_cons': {
            'pros': [
                'Single command to sandbox any application -- lowest friction to get started',
                'Built-in network filtering (--netfilter), bridge networking, seccomp, and capability dropping',
                'Hundreds of pre-built profiles for common applications (Firefox, VLC, etc.)',
                'Filesystem whitelisting and blacklisting without writing mount specs',
                'Active community with regular releases',
            ],
            'cons': [
                'SUID root binary -- larger attack surface than unprivileged tools',
                'Blacklist model by default (must explicitly block paths vs. bwrap\'s whitelist model)',
                'Less granular control over mount propagation and namespace options',
                'Complex CLI flags for advanced setups; no declarative config file format',
                'Relies on host kernel namespace support; no userspace fallback',
            ],
            'best_for': 'Quick deployment, sandboxing desktop applications, teams that value simplicity over fine-grained control.',
            'permissions': (
                'Runs as a SUID root binary -- no sudo needed by the calling user. '
                'The firejail binary itself performs all privilege operations (namespace '
                'creation, bridge attachment, netfilter application). This is convenient '
                'but means any vulnerability in firejail runs with root privileges. '
                'Historical CVEs exist (e.g. CVE-2022-31214).'
            ),
        },
        'availability': {
            'debian': 'Debian 9 (Stretch) to Debian 13 (Trixie); Ubuntu 16.04+',
            'redhat': 'EPEL for RHEL 7/8/9; Fedora 24+',
            'notes': 'In most distro repos via "apt install firejail" or "dnf install firejail". Also installable from source on any Linux with kernel 3.x+.',
        },
        'description': (
            'Firejail is a SUID sandbox that uses Linux namespaces (PID, mount, '
            'UTS, IPC, net) and seccomp-bpf to confine processes. In this demo we '
            'use --chroot to point firejail at a minimal chroot (/opt/sandbox-chroot/) '
            'containing only the binaries and libraries needed by the tests. The host '
            'filesystem is completely invisible -- no /run, no /data, no /etc/shadow, '
            'no Unix domain sockets.\n\n'
            'The chroot is built by a script (build-sandbox-chroot.sh) that copies '
            'binaries and resolves their shared library dependencies via ldd. To add '
            'a new tool to the sandbox, add it to the BINARIES list and re-run the '
            'script.\n\n'
            'Network isolation uses --net=br0 to attach the sandbox to a pre-created '
            'bridge (10.10.10.0/24). The bridge has NAT masquerade to enp0s3 for '
            'internet access. A netfilter rules file (--netfilter) is applied inside '
            'the sandbox\'s network namespace, allowing only outbound TCP to ports '
            '80/443 and DNS (UDP 53), while dropping connections to Redis (6379) '
            'and PostgreSQL (5432) on the host.'
        ),
        'run_command': (
            'firejail \\\n'
            '  --noprofile \\\n'
            '  --chroot=/opt/sandbox-chroot \\\n'
            '  --net=br0 --ip=10.10.10.2 --defaultgw=10.10.10.1 --dns=8.8.8.8 \\\n'
            '  --netfilter=/etc/firejail/sandbox-filter.net \\\n'
            '  --hostname=sandbox \\\n'
            '  --seccomp --caps.drop=all \\\n'
            '  --private-dev --private-tmp \\\n'
            '  -- /bin/bash -c \'bats tests.bats; phantomjs capture.js\''
        ),
        'shell_command': (
            'firejail \\\n'
            '  --noprofile \\\n'
            '  --chroot=/opt/sandbox-chroot \\\n'
            '  --net=br0 --ip=10.10.10.2 --defaultgw=10.10.10.1 --dns=8.8.8.8 \\\n'
            '  --netfilter=/etc/firejail/sandbox-filter.net \\\n'
            '  --hostname=sandbox \\\n'
            '  --seccomp --caps.drop=all \\\n'
            '  --private-dev --private-tmp \\\n'
            '  -- /bin/bash'
        ),
    },
    'bwrap_netns': {
        'label': 'Bubblewrap + NetNS',
        'pros_cons': {
            'pros': [
                'Minimal codebase (~1000 lines of C) -- very small attack surface',
                'Whitelist model: nothing is visible unless explicitly mounted',
                'No SUID needed for basic use (uses unprivileged user namespaces)',
                'Battle-tested as the Flatpak sandbox runtime',
                'Composable with standard Linux networking tools (ip, iptables)',
            ],
            'cons': [
                'No built-in networking -- must create network namespaces and veth pairs manually',
                'Network namespace setup requires root (privileged helper scripts)',
                'More boilerplate than firejail for equivalent isolation',
                'No built-in seccomp or capability management (must layer separately)',
                'No application profiles; every sandbox must be explicitly configured',
            ],
            'best_for': 'Production workloads requiring fine-grained filesystem control, Flatpak-based deployments, environments where minimal trusted code matters.',
            'permissions': (
                'bwrap itself runs unprivileged (user namespaces). Network namespace '
                'creation requires root via a privileged helper script '
                '(bwrap-netns-setup.sh) invoked through a tightly-scoped sudoers rule. '
                'The helper validates arguments and only creates veth pairs + iptables rules. '
                'The sandbox process runs as the unprivileged sandboxer user inside the '
                'pre-created namespace via "ip netns exec ... runuser".'
            ),
        },
        'availability': {
            'debian': 'Debian 9 (Stretch) to Debian 13 (Trixie); Ubuntu 18.04+',
            'redhat': 'RHEL 7+ (via EPEL or Flatpak dependency); Fedora 25+',
            'notes': 'Available as "bubblewrap" package. Requires kernel.unprivileged_userns_clone=1 sysctl for unprivileged use. Older RHEL/CentOS may need manual sysctl or kernel rebuild.',
        },
        'description': (
            'Bubblewrap (bwrap) is a minimal, low-level sandbox originally built for '
            'Flatpak. It uses an explicit bind-mount model: nothing is visible inside '
            'the sandbox unless you mount it. It creates PID, IPC, UTS, and cgroup '
            'namespaces but does not handle networking on its own.\n\n'
            'Network isolation is achieved by first creating a dedicated network '
            'namespace with a veth pair (10.20.20.0/24) using a privileged helper '
            'script (bwrap-netns-setup.sh). The host end gets NAT masquerade to '
            'enp0s3. Inside the namespace, iptables rules allow port 80 to the '
            'host and ports 80/443/53 outbound, while dropping Redis (6379), '
            'PostgreSQL (5432), and all IPv6. Bwrap then runs inside this namespace '
            'via "ip netns exec".'
        ),
        'run_command': (
            '# Phase 1: Create network namespace with veth + iptables\n'
            'sudo /usr/local/sbin/bwrap-netns-setup.sh bwrap-XXXX\n\n'
            '# Phase 2: Run bwrap inside the namespace\n'
            'sudo ip netns exec bwrap-XXXX runuser -u sandboxer -- \\\n'
            '  bwrap \\\n'
            '    --unshare-pid --unshare-uts --unshare-ipc --unshare-cgroup-try \\\n'
            '    --hostname sandbox \\\n'
            '    --proc /proc --dev /dev --tmpfs /tmp \\\n'
            '    --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind /lib64 /lib64 \\\n'
            '    --ro-bind /bin /bin --ro-bind /sbin /sbin \\\n'
            '    --ro-bind /etc/resolv.conf /etc/resolv.conf \\\n'
            '    --ro-bind /var/www/sandbox_app/sandbox_app/static /var/www/sandbox_app/sandbox_app/static \\\n'
            '    --bind /tmp/input /sandbox_tests --bind /tmp/output /sandbox_output \\\n'
            '    /bin/bash -c \'bats /sandbox_tests/tests.bats; phantomjs /sandbox_tests/capture.js\'\n\n'
            '# Phase 3: Teardown\n'
            'sudo /usr/local/sbin/bwrap-netns-teardown.sh bwrap-XXXX'
        ),
        'shell_command': (
            '# Create the namespace\n'
            'sudo /usr/local/sbin/bwrap-netns-setup.sh bwrap-shell\n\n'
            '# Get a shell inside it\n'
            'sudo ip netns exec bwrap-shell \\\n'
            '  bwrap \\\n'
            '    --unshare-pid --unshare-uts --unshare-ipc \\\n'
            '    --hostname sandbox \\\n'
            '    --proc /proc --dev /dev --tmpfs /tmp \\\n'
            '    --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind /lib64 /lib64 \\\n'
            '    --ro-bind /bin /bin --ro-bind /sbin /sbin \\\n'
            '    --ro-bind /etc/resolv.conf /etc/resolv.conf \\\n'
            '    --ro-bind /usr/local/bin /usr/local/bin \\\n'
            '    --ro-bind /usr/local/share /usr/local/share \\\n'
            '    --ro-bind /usr/local/libexec /usr/local/libexec \\\n'
            '    /bin/bash\n\n'
            '# When done:\n'
            'sudo /usr/local/sbin/bwrap-netns-teardown.sh bwrap-shell'
        ),
    },
    'bwrap_slirp': {
        'label': 'Bubblewrap + slirp4netns',
        'pros_cons': {
            'pros': [
                'Fully unprivileged -- no root needed for namespace creation or networking',
                'Same approach used by rootless Podman/Docker (proven at scale)',
                '--disable-host-loopback blocks host service access by default',
                'Works on systems where kernel veth creation requires CAP_NET_ADMIN',
                'No privileged helper scripts needed for basic operation',
            ],
            'cons': [
                '~10-20% TCP latency overhead due to userspace packet translation',
                'slirp4netns has a smaller networking feature set than kernel networking',
                'Port-level blocking (e.g. Redis/PostgreSQL) still requires iptables inside the namespace',
                'More complex orchestration: unshare -> slirp4netns -> nsenter -> bwrap',
                'Debugging network issues is harder (userspace stack has its own quirks)',
            ],
            'best_for': 'Rootless environments (CI runners, shared dev machines), container-like workflows without Docker, situations where you cannot get root access.',
            'permissions': (
                'Designed to be fully unprivileged: unshare --user --net creates namespaces '
                'without root, slirp4netns provides networking in userspace. In practice, '
                'the orchestrator script runs as root (via sudo) because nsenter into a '
                'user namespace created by another process requires root. Port-blocking '
                'iptables rules also require root inside the namespace. A production '
                'deployment (like Podman) avoids this by running the entire chain in a '
                'single process tree.'
            ),
        },
        'availability': {
            'debian': 'Debian 10 (Buster) to Debian 13 (Trixie); Ubuntu 19.04+ (slirp4netns package); 18.04 via binary download',
            'redhat': 'RHEL 8+ (ships with Podman); Fedora 30+',
            'notes': 'slirp4netns is available as a standalone package or bundled with Podman. Requires kernel.unprivileged_userns_clone=1. Pre-built binaries available from GitHub releases for older distros.',
        },
        'description': (
            'This sandbox uses the same bubblewrap confinement as bwrap+netns, but '
            'replaces kernel-level veth networking with slirp4netns -- a userspace '
            'TCP/IP stack. This is the same approach used by rootless Podman and Docker.\n\n'
            'slirp4netns runs entirely in userspace: it creates a TAP device inside '
            'a user+net namespace and translates packets via its own TCP/IP stack. '
            'The sandbox sees a gateway at 10.0.2.2 (the host) and gets DHCP-like '
            'configuration automatically. --disable-host-loopback blocks direct access '
            'to host services on 127.0.0.1. Additional iptables rules inside the '
            'namespace block ports 6379 (Redis) and 5432 (PostgreSQL) via the gateway '
            'IP. The trade-off is ~10-20% TCP latency overhead vs kernel networking.'
        ),
        'run_command': (
            '# This runs as root via sudo\n'
            '# Phase 1: Create user+net namespace\n'
            'unshare --user --map-root-user --net -- sleep 3600 &\n'
            'CHILD=$!\n\n'
            '# Phase 2: Attach slirp4netns\n'
            'slirp4netns --configure --mtu=1500 --disable-host-loopback $CHILD tap0 &\n\n'
            '# Phase 3: Block Redis/PostgreSQL ports inside the namespace\n'
            'nsenter --user --net --target $CHILD -- \\\n'
            '  iptables -A OUTPUT -d 10.0.2.2 -p tcp --dport 6379 -j DROP\n'
            'nsenter --user --net --target $CHILD -- \\\n'
            '  iptables -A OUTPUT -d 10.0.2.2 -p tcp --dport 5432 -j DROP\n\n'
            '# Phase 4: Run bwrap inside the namespace\n'
            'nsenter --user --net --target $CHILD -- \\\n'
            '  bwrap --unshare-pid --unshare-uts --unshare-ipc \\\n'
            '    --proc /proc --dev /dev --tmpfs /tmp \\\n'
            '    --ro-bind /usr /usr --ro-bind /lib /lib ... \\\n'
            '    /bin/bash -c \'bats tests.bats; phantomjs capture.js\''
        ),
        'shell_command': (
            '# Run as root:\n'
            'unshare --user --map-root-user --net -- sleep 3600 &\n'
            'CHILD=$!\n'
            'slirp4netns --configure --mtu=1500 --disable-host-loopback $CHILD tap0 &\n'
            'sleep 2\n\n'
            '# Get a shell inside the namespace:\n'
            'nsenter --user --net --target $CHILD -- \\\n'
            '  bwrap \\\n'
            '    --unshare-pid --unshare-uts --unshare-ipc \\\n'
            '    --hostname sandbox \\\n'
            '    --proc /proc --dev /dev --tmpfs /tmp \\\n'
            '    --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind /lib64 /lib64 \\\n'
            '    --ro-bind /bin /bin --ro-bind /sbin /sbin \\\n'
            '    --ro-bind /etc/resolv.conf /etc/resolv.conf \\\n'
            '    --ro-bind /usr/local/bin /usr/local/bin \\\n'
            '    --ro-bind /usr/local/share /usr/local/share \\\n'
            '    --ro-bind /usr/local/libexec /usr/local/libexec \\\n'
            '    /bin/bash\n\n'
            '# When done:\n'
            'kill $CHILD'
        ),
    },
    'nsjail': {
        'label': 'nsjail',
        'pros_cons': {
            'pros': [
                'Purpose-built for security isolation by Google\'s security team',
                'Declarative protobuf config: version-controllable, auditable, reproducible',
                'Built-in cgroup limits (memory, PIDs, CPU) -- not just namespaces',
                'Resource limit enforcement (file size, process count, wall-clock time)',
                'Designed for automated/batch sandboxing (online judges, CI, serverless)',
            ],
            'cons': [
                'Must be built from source (not in standard distro repos)',
                'Requires root or specific capabilities for full namespace functionality',
                'Steeper learning curve (protobuf config syntax)',
                'Smaller community and ecosystem compared to firejail',
                'No built-in networking helpers -- requires external network namespace setup',
            ],
            'best_for': 'Automated sandboxing of untrusted code (online judges, CI pipelines, serverless), environments where resource limits are as important as isolation.',
            'permissions': (
                'Requires root for full functionality (PID namespace, proc mount, cgroups). '
                'In this demo, nsjail runs via two layers of sudo: "sudo ip netns exec" to '
                'enter the pre-created network namespace, then "sudo nsjail --config" to '
                'run the jail. The --user/--group flags map the jailed process to nobody '
                '(UID 65534). The network namespace uses a helper script '
                '(nsjail-netns-setup.sh) with the same veth+iptables pattern as bwrap_netns.'
            ),
        },
        'availability': {
            'debian': 'Build from source on Debian 9+ / Ubuntu 16.04+ (requires protobuf, libnl-route-3)',
            'redhat': 'Build from source on RHEL 7+ / Fedora 25+ (requires protobuf-devel, libnl3-devel)',
            'notes': 'Not packaged in any major distro repository. Must be cloned from github.com/google/nsjail and compiled. Build deps are straightforward on any modern Linux.',
        },
        'description': (
            'nsjail is a process isolation tool from Google, purpose-built for '
            'sandboxing untrusted code. It uses a protobuf configuration file that '
            'declaratively specifies mount points, namespace options, UID/GID mappings, '
            'cgroup limits, and resource restrictions. It creates PID, IPC, UTS, '
            'cgroup, and (optionally) net namespaces.\n\n'
            'Network isolation uses a dedicated network namespace created by a helper '
            'script (nsjail-netns-setup.sh) with a veth pair (10.30.30.0/24). The '
            'host end gets NAT masquerade. iptables rules inside the namespace allow '
            'port 80 to the host and 80/443/53 outbound, blocking Redis (6379), '
            'PostgreSQL (5432), and all IPv6. nsjail runs inside this namespace via '
            '"ip netns exec" with clone_newnet: false (since the netns already exists).'
        ),
        'run_command': (
            '# Phase 1: Create network namespace\n'
            'sudo /usr/local/sbin/nsjail-netns-setup.sh setup XXXX\n\n'
            '# Phase 2: Run nsjail inside the namespace\n'
            'sudo ip netns exec nj-XXXX \\\n'
            '  sudo nsjail --config /tmp/sandbox-in-XXXX/nsjail.cfg \\\n'
            '    --user 65534 --group 65534\n\n'
            '# The nsjail.cfg protobuf config specifies:\n'
            '#   - Bind mounts for /usr, /lib, /bin, /sbin (read-only)\n'
            '#   - tmpfs for /tmp, /dev, /dev/shm\n'
            '#   - proc filesystem at /proc\n'
            '#   - Device nodes: /dev/null, /dev/zero, /dev/urandom, /dev/random\n'
            '#   - Bind mounts for input/output dirs, static dir\n'
            '#   - PID, IPC, UTS, cgroup namespace isolation\n'
            '#   - 120s time limit, 100MB file size limit\n\n'
            '# Phase 3: Teardown\n'
            'sudo /usr/local/sbin/nsjail-netns-setup.sh teardown XXXX'
        ),
        'shell_command': (
            '# Create a minimal nsjail config for interactive use:\n'
            'cat > /tmp/nsjail-shell.cfg << \'PROTO\'\n'
            'name: "shell"\n'
            'mode: ONCE\n'
            'hostname: "sandbox"\n'
            'time_limit: 0\n'
            'clone_newpid: true\n'
            'clone_newipc: true\n'
            'clone_newuts: true\n'
            'clone_newnet: false\n'
            'envar: "PATH=/usr/local/bin:/usr/bin:/bin"\n'
            'envar: "TERM=xterm"\n'
            'mount { src: "/usr" dst: "/usr" is_bind: true rw: false }\n'
            'mount { src: "/lib" dst: "/lib" is_bind: true rw: false }\n'
            'mount { src: "/lib64" dst: "/lib64" is_bind: true rw: false mandatory: false }\n'
            'mount { src: "/bin" dst: "/bin" is_bind: true rw: false }\n'
            'mount { src: "/sbin" dst: "/sbin" is_bind: true rw: false }\n'
            'mount { src: "/usr/local/share" dst: "/usr/local/share" is_bind: true rw: false }\n'
            'mount { dst: "/tmp" fstype: "tmpfs" rw: true }\n'
            'mount { dst: "/dev" fstype: "tmpfs" rw: true }\n'
            'mount { src: "/dev/null" dst: "/dev/null" is_bind: true rw: false }\n'
            'mount { src: "/dev/urandom" dst: "/dev/urandom" is_bind: true rw: false }\n'
            'mount { dst: "/proc" fstype: "proc" rw: false }\n'
            'mount { src: "/etc/resolv.conf" dst: "/etc/resolv.conf" is_bind: true rw: false }\n'
            'exec_bin { path: "/bin/bash" }\n'
            'PROTO\n\n'
            '# Create netns and run:\n'
            'sudo /usr/local/sbin/nsjail-netns-setup.sh setup shell\n'
            'sudo ip netns exec nj-shell \\\n'
            '  sudo nsjail --config /tmp/nsjail-shell.cfg\n\n'
            '# When done:\n'
            'sudo /usr/local/sbin/nsjail-netns-setup.sh teardown shell'
        ),
    },
    'docker': {
        'label': 'Docker',
        'pros_cons': {
            'pros': [
                'Industry-standard container runtime with vast ecosystem and tooling',
                'Dockerfile provides reproducible, layered image builds',
                'Built-in resource limits (--memory, --pids-limit, --cpus)',
                'DOCKER-USER iptables chain provides host-level network filtering',
                'Read-only filesystem (--read-only) with tmpfs overlays is trivial',
                'Per-container networking with bridge isolation by default',
                'Familiar to most developers -- lowest learning curve for container-native teams',
            ],
            'cons': [
                'Docker daemon runs as root -- large trusted computing base',
                'Heavier than direct namespace tools (daemon overhead, image layers, overlay filesystem)',
                'Image build adds provisioning time (~1-2 min for base image pull + build)',
                'Container escape vulnerabilities have existed (e.g. CVE-2019-5736 in runc)',
                'DOCKER-USER chain rules are global, not per-container (all containers on the network see the same rules)',
                'Requires Docker daemon running -- not suitable for environments where Docker is disallowed',
            ],
            'best_for': 'Production workloads where the team already uses Docker, CI/CD pipelines with container support, environments where image reproducibility matters.',
            'permissions': (
                'The Docker daemon runs as root. The sandboxer user is added to the '
                '"docker" group, which effectively grants root-equivalent access to the '
                'host via the Docker API. This is a known security trade-off: any user '
                'in the docker group can mount the host filesystem into a container. '
                'In production, consider rootless Docker or Podman as alternatives. '
                'Inside the container, --cap-drop ALL and --security-opt no-new-privileges '
                'restrict the process to minimal capabilities.'
            ),
        },
        'availability': {
            'debian': 'Debian 9+ / Ubuntu 16.04+ via docker.io package or Docker CE repo',
            'redhat': 'RHEL 7+ / CentOS 7+ via Docker CE repo; RHEL 8+ also has Podman as drop-in alternative',
            'notes': 'Docker CE is available on virtually all modern Linux distributions. Rootless mode available in Docker 20.10+. Podman provides a Docker-compatible CLI without a daemon.',
        },
        'description': (
            'Docker uses a container runtime (runc) built on Linux namespaces (PID, '
            'mount, network, UTS, IPC, user) and cgroups. A pre-built image '
            '(sandbox-runner) contains bash, curl, bats, and PhantomJS.\n\n'
            'The container runs on a dedicated Docker bridge network (sandbox-net, '
            '10.40.40.0/24). Network isolation is provided at two levels: Docker\'s '
            'bridge gives the container its own network namespace with NAT to the '
            'host, and DOCKER-USER iptables rules block traffic from the sandbox '
            'network to Redis (6379) and PostgreSQL (5432) while allowing port 80 '
            '(Apache).\n\n'
            'The container runs with --read-only (immutable root filesystem), '
            '--cap-drop ALL (no Linux capabilities), --security-opt no-new-privileges, '
            'and resource limits (512MB memory, 256 PIDs). The test input/output '
            'directories are bind-mounted from the host.'
        ),
        'run_command': (
            'docker run --rm \\\n'
            '  --network sandbox-net \\\n'
            '  --hostname sandbox \\\n'
            '  --dns 8.8.8.8 \\\n'
            '  --cap-drop ALL \\\n'
            '  --security-opt no-new-privileges \\\n'
            '  --pids-limit 256 \\\n'
            '  --memory 512m \\\n'
            '  --read-only \\\n'
            '  --tmpfs /tmp:size=64m \\\n'
            '  --tmpfs /run:size=1m \\\n'
            '  -v /tmp/input:/sandbox_tests:ro \\\n'
            '  -v /tmp/output:/sandbox_output:rw \\\n'
            '  -v /var/www/sandbox_app/sandbox_app/static:/var/www/sandbox_app/sandbox_app/static:ro \\\n'
            '  sandbox-runner \\\n'
            '  /bin/bash -c \'bats /sandbox_tests/tests.bats; phantomjs /sandbox_tests/capture.js\''
        ),
        'shell_command': (
            'docker run --rm -it \\\n'
            '  --network sandbox-net \\\n'
            '  --hostname sandbox \\\n'
            '  --dns 8.8.8.8 \\\n'
            '  --cap-drop ALL \\\n'
            '  --security-opt no-new-privileges \\\n'
            '  --read-only \\\n'
            '  --tmpfs /tmp:size=64m \\\n'
            '  --tmpfs /run:size=1m \\\n'
            '  sandbox-runner \\\n'
            '  /bin/bash'
        ),
    },
    'systemd_socket': {
        'label': 'systemd socket',
        'pros_cons': {
            'pros': [
                'Client-server model: Celery worker just sends HTTP over a Unix socket, no sudo needed',
                'Socket activation = automatic scaling: instances spawn on demand, exit when done',
                'systemd provides cgroup resource limits (memory, tasks) per instance',
                'bubblewrap provides whitelist filesystem model -- nothing visible unless mounted',
                'Clean separation: systemd manages lifecycle + cgroups, bwrap manages namespaces + mounts',
                'Each concurrent instance gets its own PID/UTS/IPC/mount namespaces via bwrap',
                'Pre-created persistent network namespace -- zero per-request network setup cost',
            ],
            'cons': [
                'systemd 237 (Ubuntu 18.04) lacks NetworkNamespacePath -- requires nsenter in wrapper',
                'inetd model means cold-start latency per request (process spawn + bwrap setup)',
                'Two layers of orchestration (systemd + bwrap) adds complexity vs single-tool approaches',
                'Debugging is harder: per-instance journalctl, no single log stream',
                'Wrapper starts as root (for nsenter); drops to unprivileged user before bwrap',
            ],
            'best_for': 'Environments where installing sandbox tools is undesirable, FaaS-style ephemeral workloads, teams already managing everything through systemd.',
            'permissions': (
                'The wrapper starts as root to perform nsenter into the pre-created '
                'network namespace, then drops to the unprivileged sandboxer user via '
                'runuser before invoking bwrap. bwrap runs unprivileged and provides '
                'filesystem/PID/UTS isolation. systemd provides cgroup limits. '
                'The Celery worker connects to the Unix socket as sandboxer -- no sudo '
                'needed on the client side. On systemd 243+ (Ubuntu 20.04+), '
                'NetworkNamespacePath= would eliminate the need for root entirely.'
            ),
        },
        'availability': {
            'debian': 'systemd 232+ (Debian 9+ / Ubuntu 18.04+); bubblewrap in repos',
            'redhat': 'RHEL 7+ (systemd 219); RHEL 8+ (systemd 239, full support); bubblewrap via EPEL/Flatpak',
            'notes': 'Requires systemd (any modern distro) + bubblewrap. NetworkNamespacePath requires systemd 243+ (Ubuntu 20.04+, Debian 11+). This demo uses nsenter in the wrapper for 18.04 compatibility.',
        },
        'description': (
            'This sandbox combines systemd socket activation with bubblewrap for a '
            'clean separation of concerns:\n'
            '- systemd manages the socket, process lifecycle, and cgroup resource limits\n'
            '- bubblewrap provides filesystem isolation (whitelist mount model), PID '
            'namespace, UTS namespace, and hostname isolation\n'
            '- A pre-created network namespace provides network confinement\n\n'
            'The socket unit (sandbox-report.socket) listens on a Unix domain socket. '
            'When the Celery worker sends an HTTP request, systemd spawns a new '
            'sandbox-report@.service instance. The wrapper script enters the network '
            'namespace via nsenter, drops to the sandboxer user, then invokes bwrap '
            'which creates a locked-down mount namespace with only the required '
            'binaries and libraries visible.\n\n'
            'Each instance gets:\n'
            '- bwrap whitelist filesystem (only /usr, /lib, /bin, /sbin, /etc/ssl mounted)\n'
            '- PID, UTS, IPC namespace isolation via bwrap\n'
            '- 512MB memory limit + 256 max tasks (systemd cgroup enforcement)\n'
            '- Network namespace (10.50.50.0/24) with port-level iptables filtering\n\n'
            'The HTTP protocol is: POST a tar of input files, receive a tar of output '
            'files. stdin/stdout are the socket fd -- the classic inetd model.'
        ),
        'run_command': (
            '# The socket is always listening (systemd manages it):\n'
            'systemctl status sandbox-report.socket\n\n'
            '# Send a request using curl over the Unix socket:\n'
            '# (prepare a tar of input files first)\n'
            'tar czf /tmp/input.tar.gz -C /path/to/input tests.bats capture.js resolv.conf\n\n'
            'curl --unix-socket /run/sandbox-report.sock \\\n'
            '  -X POST \\\n'
            '  -H "Content-Type: application/x-tar+gzip" \\\n'
            '  -H "X-Target-URL: https://example.com" \\\n'
            '  --data-binary @/tmp/input.tar.gz \\\n'
            '  -o /tmp/output.tar.gz \\\n'
            '  http://localhost/run\n\n'
            '# Extract the output:\n'
            'tar xzf /tmp/output.tar.gz -C /tmp/output/\n\n'
            '# View handler instance logs:\n'
            'journalctl -u "sandbox-report@*" --since "5 min ago"\n\n'
            '# See the service template:\n'
            'systemctl cat sandbox-report@.service'
        ),
        'shell_command': (
            '# Socket-activated services have no interactive mode.\n'
            '# To get a shell with equivalent isolation, enter the namespace using the wrapper:\n\n'
            '/usr/local/sbin/sandbox-report-wrapper.sh /bin/bash -l\\\n'
        ),
    },
}


@bp.route('/')
def index():
    return render_template('index.html')


def _load_commentary(sandbox_key):
    """Load a markdown commentary file for a sandbox."""
    path = os.path.join(COMMENTARY_DIR, sandbox_key + '.md')
    if os.path.exists(path):
        with open(path) as f:
            return f.read()
    return None


@bp.route('/api/sandbox-info')
def sandbox_info():
    """Return metadata about all sandbox types, including commentary."""
    result = {}
    for key, info in SANDBOX_INFO.items():
        entry = dict(info)
        entry['commentary'] = _load_commentary(key)
        result[key] = entry
    return jsonify(result)


@bp.route('/api/renderers')
def renderers():
    """Return available renderers and the default choice."""
    return jsonify(_load_renderers_config())


@bp.route('/api/submit', methods=['POST'])
def submit():
    data = request.get_json()
    if not data or 'url' not in data:
        return jsonify({'error': 'Missing "url" field'}), 400

    target_url = data['url'].strip()
    if not target_url.startswith(('http://', 'https://')):
        return jsonify({'error': 'URL must start with http:// or https://'}), 400

    # Allow client to select which sandboxes to run
    selected = data.get('sandboxes', SANDBOX_TYPES)
    selected = [s for s in selected if s in SANDBOX_TYPES]
    if not selected:
        return jsonify({'error': 'No valid sandbox types selected'}), 400

    # Renderer selection (default from config)
    renderers_cfg = _load_renderers_config()
    renderer = data.get('renderer', renderers_cfg['default'])
    if renderer not in renderers_cfg['available']:
        return jsonify({'error': f'Renderer "{renderer}" is not available on this system'}), 400

    # Create job group
    group = JobGroup(target_url=target_url, status='running')
    db.session.add(group)
    db.session.flush()

    for stype in selected:
        job = SandboxJob(
            group_id=group.id,
            sandbox_type=stype,
            renderer_type=renderer,
            status='pending',
        )
        db.session.add(job)
        db.session.flush()

        task = celery.send_task(
            'sandbox_app.tasks.sandbox_task.run_sandbox',
            args=[job.id, stype, target_url, renderer],
            queue='sandbox_jobs',
        )
        job.celery_task_id = task.id

    db.session.commit()

    return jsonify({'job_id': group.id, 'status': 'running'}), 202


@bp.route('/api/status/<job_id>')
def status(job_id):
    group = JobGroup.query.get(job_id)
    if not group:
        return jsonify({'error': 'Job not found'}), 404

    all_done = all(
        j.status in ('completed', 'failed') for j in group.jobs
    )
    if all_done and group.status == 'running':
        group.status = 'completed'
        db.session.commit()

    return jsonify(group.to_dict())
