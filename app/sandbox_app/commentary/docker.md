# Docker Commentary

## First Impressions

Docker is the outlier in this comparison. The other tools (firejail, bwrap,
nsjail) are direct namespace manipulation tools -- you invoke them and they
set up namespaces around your process. Docker is a full container runtime
with a daemon, image registry, layered filesystem, and networking stack.

The upside is that Docker feels immediately familiar to anyone who's used
containers. `docker run --rm sandbox-runner /bin/bash` gives you an
isolated environment with no namespace plumbing to think about.

## How It Compares

Docker provides roughly the same isolation primitives as the other tools
(PID, mount, net, UTS, IPC namespaces + cgroups + seccomp), but wraps
them in a much higher-level abstraction. The Dockerfile defines the
filesystem contents (similar to firejail's chroot or bwrap's bind mounts),
and `docker run` flags control the isolation.

**Key differences from the other tools:**
- **Image-based filesystem**: The sandbox root filesystem is a Docker image,
  built from a Dockerfile. Changes are layered. This is more reproducible
  than a chroot built by a shell script.
- **Daemon-based**: Docker requires a running daemon (dockerd). The other
  tools are standalone binaries.
- **Network model**: Docker creates bridge networks with their own IP ranges
  and iptables NAT. Port filtering uses the DOCKER-USER chain, which applies
  to all containers on a network (not per-container).
- **Resource limits**: `--memory`, `--pids-limit`, `--cpus` are first-class
  flags. nsjail has cgroup support too, but firejail and bwrap don't.

## Permissions Model

The Docker daemon runs as **root**. The `sandboxer` user is added to the
`docker` group, which is effectively root-equivalent: anyone in the docker
group can mount the host filesystem into a container via `-v /:/host`.

This is Docker's biggest security concern. It's well-known and documented,
but it means you must trust anyone with docker group access.

Inside the container, we use:
- `--cap-drop ALL` -- no Linux capabilities
- `--security-opt no-new-privileges` -- can't escalate
- `--read-only` -- immutable root filesystem
- `--tmpfs /tmp` and `--tmpfs /run` -- writable scratch space only where needed

## Network Isolation

Docker's network isolation is fundamentally different from the other tools.
Instead of creating a veth pair and writing iptables rules per invocation,
we:

1. Create a dedicated Docker network (`sandbox-net`, 10.40.40.0/24) once
   during provisioning
2. Add DOCKER-USER iptables rules (also once) to block Redis/PostgreSQL
3. Every container on `sandbox-net` inherits these rules

This is simpler to set up but less granular. All containers on `sandbox-net`
see the same port restrictions. The other tools apply rules per sandbox
invocation.

## What Surprised Me

- Docker's DOCKER-USER chain is the *only* way to reliably filter container
  traffic to the host. Docker manages the FORWARD chain itself and will
  overwrite manual rules on daemon restart.
- `--read-only` with `--tmpfs` overlays is a clean pattern. The container
  can't modify its own filesystem except in designated tmpfs areas.
- The image build adds ~1-2 minutes to provisioning (pulling ubuntu:18.04
  base + installing packages). The other tools use the host's existing
  binaries.
- Container startup is ~0.5-1s overhead vs near-zero for firejail/bwrap.
  Negligible for batch workloads.

## When I'd Choose This

When the team already uses Docker and wants sandboxing to fit into their
existing container workflow. Also good when image reproducibility matters
more than startup latency -- the Dockerfile guarantees the same environment
regardless of host state. Not ideal when Docker daemon access is a
non-starter (security-sensitive environments, shared hosts).
