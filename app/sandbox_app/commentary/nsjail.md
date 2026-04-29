# nsjail Commentary

## First Impressions

nsjail feels like it was designed by someone who'd been burned by ad-hoc
sandboxing. The protobuf configuration file is verbose but unambiguous:
every mount, every namespace, every resource limit is explicitly declared.
This is configuration you can code-review and version-control.

The cgroup integration is unique among these tools. You can limit memory,
PIDs, and CPU at the sandbox level, not just at the namespace level. This
matters for defending against fork bombs and memory exhaustion.

## Permissions Model

nsjail needs **root or specific capabilities** for full functionality.
Creating PID namespaces, mounting proc, and setting up cgroups all require
elevated privileges.

In this demo, nsjail runs via:
```
sudo ip netns exec nj-XXXX sudo nsjail --config nsjail.cfg --user 65534 --group 65534
```

Two layers of sudo: one to enter the pre-created network namespace, one to
run nsjail itself. The `--user 65534 --group 65534` flags map the sandboxed
process to the `nobody` UID inside the jail. nsjail's own `uidmap`/`gidmap`
config handles the user namespace mapping.

The sudoers rules allow:
```
sandboxer ALL=(root) NOPASSWD: /usr/local/bin/nsjail --config *
sandboxer ALL=(root) NOPASSWD: /usr/local/sbin/nsjail-netns-setup.sh *
sandboxer ALL=(root) NOPASSWD: /sbin/ip netns *
```

The network namespace uses the same veth+iptables pattern as bwrap_netns,
with its own helper script. nsjail's `clone_newnet: false` tells it to
inherit the pre-existing network namespace rather than creating its own.

## What Surprised Me

- The `/dev` tmpfs mount does NOT create device nodes. PhantomJS segfaulted
  until we added explicit bind mounts for `/dev/null`, `/dev/zero`,
  `/dev/urandom`, `/dev/random`, and a `/dev/shm` tmpfs. bwrap's `--dev`
  flag handles this automatically.
- The `/dev/fd` symlink also needs manual creation (`ln -sf /proc/self/fd /dev/fd`)
  since bats relies on it. We inject this into the exec command.
- Building nsjail from source is straightforward but adds ~5 minutes to
  provisioning. It's the only tool here not available in any distro repo.
- The protobuf config format, while powerful, has a learning curve. Errors
  in the config produce cryptic protobuf parse failures.

## When I'd Choose This

For automated execution of untrusted code where resource limits matter as
much as isolation: online judges, serverless functions, CI pipelines running
arbitrary user code. Google uses nsjail internally for this exact use case.
The declarative config is also a good fit for infrastructure-as-code
workflows where sandbox configs live alongside Terraform and Ansible.
