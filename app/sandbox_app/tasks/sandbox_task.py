import os
import re
import shutil
import subprocess
import tempfile
import traceback
import uuid
import shlex
from datetime import datetime

from jinja2 import Environment, FileSystemLoader
from sandbox_app.celery_app import celery

APP_DIR = os.environ.get('APP_DIR', '/var/www/sandbox_app')
DATA_DIR = os.environ.get('DATA_DIR', '/data')
HOST_IP = os.environ.get('HOST_IP', '192.168.56.10')
STATIC_DIR = os.path.join(APP_DIR, 'sandbox_app', 'static')
PAYLOAD_DIR = os.path.join(APP_DIR, 'sandbox_payload')
CHROOT_DIR = os.environ.get('CHROOT_DIR', '/opt/sandbox-chroot')
SANDBOX_TIMEOUT = 180  # 3 minutes max per sandbox run
PLAYWRIGHT_BROWSERS_PATH = '/opt/playwright-browsers'


def _capture_command(renderer, script_dir):
    """Return the shell command to run the capture script for the given renderer."""
    if renderer == 'playwright':
        return (
            f"NODE_PATH=$(npm root -g 2>/dev/null || echo /usr/lib/node_modules)"
            f" PLAYWRIGHT_BROWSERS_PATH={PLAYWRIGHT_BROWSERS_PATH}"
            f" node {script_dir}/capture.js"
        )
    else:
        return f"phantomjs {script_dir}/capture.js"


def get_db_connection():
    """Get a direct psycopg2 connection for use in Celery tasks."""
    import psycopg2
    db_url = os.environ.get(
        'DATABASE_URL',
        'postgresql://sandbox:S4ndb0x_Secr3t!@127.0.0.1/sandbox_app'
    )
    return psycopg2.connect(db_url)


def update_job(job_id, **kwargs):
    """Update a SandboxJob row directly via psycopg2."""
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        sets = []
        vals = []
        for k, v in kwargs.items():
            sets.append(f"{k} = %s")
            vals.append(v)
        vals.append(job_id)
        cur.execute(
            f"UPDATE sandbox_jobs SET {', '.join(sets)} WHERE id = %s",
            vals
        )
        conn.commit()
    finally:
        conn.close()


def render_template(template_name, **context):
    """Render a Jinja2 template from the sandbox_payload directory."""
    env = Environment(loader=FileSystemLoader(PAYLOAD_DIR))
    tmpl = env.get_template(template_name)
    return tmpl.render(**context)


def parse_tap_output(tap_text):
    """Parse TAP (Test Anything Protocol) output from bats."""
    passed = 0
    failed = 0
    for line in tap_text.split('\n'):
        if line.startswith('ok '):
            passed += 1
        elif line.startswith('not ok '):
            failed += 1
    return passed, failed


def run_command(cmd, timeout=SANDBOX_TIMEOUT, env=None):
    """Run a shell command and return (returncode, stdout, stderr)."""
    result = subprocess.run(
        cmd, shell=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=timeout, env=env
    )
    return result.returncode, result.stdout.decode('utf-8', errors='replace'), result.stderr.decode('utf-8', errors='replace')


# ---------------------------------------------------------------------------
# Sandbox runner functions
# ---------------------------------------------------------------------------

def run_firejail(input_dir, output_dir, renderer='playwright'):
    """Run tests inside a firejail sandbox using a chroot.

    The chroot at /opt/sandbox-chroot/ contains only the binaries and
    libraries needed by the sandbox (bash, curl, bats, phantomjs, etc.).
    No host filesystem is visible — no /run, no /data, no /etc/shadow.
    The input and output directories are bind-mounted into the chroot.
    """
    # Use fixed I/O dirs inside the chroot, owned by sandboxer.
    # Note: firejail uses a shared bridge IP (10.10.10.2) so only one
    # firejail job can run at a time anyway.
    chroot_in = os.path.join(CHROOT_DIR, 'sandbox_input')
    chroot_out = os.path.join(CHROOT_DIR, 'sandbox_output')

    # Clean from previous runs
    for d in (chroot_in, chroot_out):
        for f in os.listdir(d):
            fpath = os.path.join(d, f)
            try:
                os.unlink(fpath) if os.path.isfile(fpath) else shutil.rmtree(fpath)
            except OSError:
                pass

    # Copy input files into the chroot
    for f in os.listdir(input_dir):
        src = os.path.join(input_dir, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(chroot_in, f))

    cmd = (
        f"firejail"
        f" --noprofile"
        f" --chroot={CHROOT_DIR}"
        f" --net=br0"
        f" --ip=10.10.10.2"
        f" --defaultgw=10.10.10.1"
        f" --dns=8.8.8.8"
        f" --netfilter=/etc/firejail/sandbox-filter.net"
        f" --hostname=sandbox"
        f" --seccomp"
        f" --caps.drop=all"
        f" --rlimit-fsize=104857600"
        f" --timeout=00:02:00"
        f" -- /bin/bash -c '"
        f"   bats /sandbox_input/tests.bats > /sandbox_output/bats_results.tap 2>&1;"
        f"   {_capture_command(renderer, '/sandbox_input')};"
        f"   exit 0"
        f" '"
    )
    rc, stdout, stderr = run_command(cmd)

    # Copy output files back to the host output dir
    for f in os.listdir(chroot_out):
        src = os.path.join(chroot_out, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(output_dir, f))

    return rc, stdout, stderr


def _write_bwrap_script(script_path, input_dir, output_dir, renderer='playwright'):
    """Write a bwrap invocation script with proper quoting."""
    import shlex
    capture_cmd = _capture_command(renderer, '/sandbox_tests')
    bwrap_args = [
        "bwrap",
        "--unshare-pid",
        "--unshare-uts",
        "--unshare-ipc",
        "--unshare-cgroup-try",
        "--hostname", "sandbox",
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--ro-bind", "/usr", "/usr",
        "--ro-bind", "/lib", "/lib",
        *( ["--ro-bind", "/lib64", "/lib64"] if os.path.exists("/lib64") else [] ),
        "--ro-bind", "/bin", "/bin",
        "--ro-bind", "/sbin", "/sbin",
        "--ro-bind", f"{input_dir}/resolv.conf", "/etc/resolv.conf",
        "--ro-bind", "/etc/ssl", "/etc/ssl",
        "--ro-bind", "/etc/nsswitch.conf", "/etc/nsswitch.conf",
        "--ro-bind", "/etc/hosts", "/etc/hosts",
        "--ro-bind", "/etc/fonts", "/etc/fonts",
        "--ro-bind", "/usr/local/share", "/usr/local/share",
        "--ro-bind", "/usr/local/bin", "/usr/local/bin",
        "--ro-bind", "/usr/local/libexec", "/usr/local/libexec",
        "--ro-bind", f"{STATIC_DIR}", f"{STATIC_DIR}",
        "--ro-bind", "/opt/playwright-browsers", "/opt/playwright-browsers",
        "--bind", f"{input_dir}", "/sandbox_tests",
        "--bind", f"{output_dir}", "/sandbox_output",
        "--die-with-parent",
        "/bin/bash", "-c",
        f"bats /sandbox_tests/tests.bats > /sandbox_output/bats_results.tap 2>&1; {capture_cmd}; exit 0"
    ]
    bwrap_cmd = shlex.join(bwrap_args)
    content = f"""#!/bin/bash
exec {bwrap_cmd}
"""
    with open(script_path, 'w') as f:
        f.write(content)
    os.chmod(script_path, 0o755)


def run_bwrap_netns(input_dir, output_dir, renderer='playwright'):
    """Run tests inside bubblewrap with a dedicated network namespace."""
    ns_name = f"bwrap-{uuid.uuid4().hex[:12]}"
    bwrap_script = os.path.join(input_dir, '_run_bwrap.sh')
    _write_bwrap_script(bwrap_script, input_dir, output_dir, renderer)

    try:
        # Phase 1: Create netns
        rc, _, err = run_command(
            f"sudo /usr/local/sbin/bwrap-netns-setup.sh {ns_name}"
        )
        if rc != 0:
            raise RuntimeError(f"netns setup failed: {err}")

        # Phase 2: Run bwrap inside the netns
        cmd = f"sudo /sbin/ip netns exec {ns_name} runuser -u sandboxer -- bash {bwrap_script}"
        return run_command(cmd)
    finally:
        # Phase 3: Teardown
        run_command(f"sudo /usr/local/sbin/bwrap-netns-teardown.sh {ns_name}")


def run_bwrap_slirp(input_dir, output_dir, renderer='playwright'):
    """Run tests inside bubblewrap with slirp4netns (unprivileged networking).

    Uses unshare --user --net to create an unprivileged network namespace,
    then slirp4netns for userspace networking. Everything runs in a single
    process tree so namespace access is inherited.
    """
    bwrap_script = os.path.join(input_dir, '_run_bwrap.sh')
    _write_bwrap_script(bwrap_script, input_dir, output_dir, renderer)

    # The orchestration script handles the full lifecycle
    orch_script = os.path.join(input_dir, '_run_slirp.sh')
    with open(orch_script, 'w') as f:
        f.write(f"""#!/bin/bash
# Orchestrator: creates user+net namespace, starts slirp4netns, runs bwrap
# This script must run as root so nsenter can access the namespace.
set -uo pipefail
set -x

# Phase 1: Create a process in a new user+net namespace
unshare --user --map-root-user --net -- sleep 3600 &
CHILD=$!
sleep 1

# Phase 2: Attach slirp4netns for networking
slirp4netns --configure --mtu=1500 --disable-host-loopback $CHILD tap0 &
SLIRP=$!
sleep 2

# Phase 3: Apply port blocking (we can nsenter because we're root)
nsenter --user --net --target $CHILD -- iptables -A OUTPUT -d 10.0.2.2 -p tcp --dport 6379 -j DROP 2>/dev/null || true
nsenter --user --net --target $CHILD -- iptables -A OUTPUT -d 10.0.2.2 -p tcp --dport 5432 -j DROP 2>/dev/null || true
nsenter --user --net --target $CHILD -- ip6tables -A OUTPUT -j DROP 2>/dev/null || true

# Phase 4: Run bwrap inside the namespace
nsenter --user --net --target $CHILD -- bash {bwrap_script}
RC=$?

# Phase 5: Cleanup
kill $SLIRP 2>/dev/null || true
kill $CHILD 2>/dev/null || true
wait 2>/dev/null || true

exit $RC
""")
    os.chmod(orch_script, 0o755)
    # Must run as root for unshare/nsenter to work
    return run_command(f"sudo bash {orch_script}")


def run_nsjail(input_dir, output_dir, renderer='playwright'):
    """Run tests inside nsjail with network namespace."""
    job_id = uuid.uuid4().hex[:12]
    nsjail_cfg = os.path.join(input_dir, 'nsjail.cfg')

    # Generate nsjail protobuf config
    config_content = f"""
name: "sandbox-{job_id}"
mode: ONCE
hostname: "sandbox"
time_limit: 120

rlimit_as_type: SOFT
rlimit_cpu_type: SOFT
rlimit_fsize: 104857600

envar: "HOME=/tmp"
envar: "PATH=/usr/local/bin:/usr/bin:/bin"
envar: "TERM=xterm"

clone_newpid: true
clone_newipc: true
clone_newuts: true
clone_newcgroup: true
clone_newnet: false

mount {{
    src: "/usr"
    dst: "/usr"
    is_bind: true
    rw: false
}}
mount {{
    src: "/lib"
    dst: "/lib"
    is_bind: true
    rw: false
}}
mount {{
    src: "/lib64"
    dst: "/lib64"
    is_bind: true
    rw: false
    mandatory: false
}}
mount {{
    src: "/bin"
    dst: "/bin"
    is_bind: true
    rw: false
}}
mount {{
    src: "/sbin"
    dst: "/sbin"
    is_bind: true
    rw: false
}}
mount {{
    dst: "/tmp"
    fstype: "tmpfs"
    rw: true
}}
mount {{
    dst: "/dev"
    fstype: "tmpfs"
    rw: true
}}
mount {{
    src: "/dev/null"
    dst: "/dev/null"
    is_bind: true
    rw: false
}}
mount {{
    src: "/dev/zero"
    dst: "/dev/zero"
    is_bind: true
    rw: false
}}
mount {{
    src: "/dev/urandom"
    dst: "/dev/urandom"
    is_bind: true
    rw: false
}}
mount {{
    src: "/dev/random"
    dst: "/dev/random"
    is_bind: true
    rw: false
}}
mount {{
    dst: "/dev/shm"
    fstype: "tmpfs"
    rw: true
}}
mount {{
    dst: "/proc"
    fstype: "proc"
    rw: false
}}
mount {{
    src: "{input_dir}/resolv.conf"
    dst: "/etc/resolv.conf"
    is_bind: true
    rw: false
}}
mount {{
    src: "/etc/ssl"
    dst: "/etc/ssl"
    is_bind: true
    rw: false
}}
mount {{
    src: "/etc/nsswitch.conf"
    dst: "/etc/nsswitch.conf"
    is_bind: true
    rw: false
}}
mount {{
    src: "/etc/hosts"
    dst: "/etc/hosts"
    is_bind: true
    rw: false
}}
mount {{
    src: "{input_dir}"
    dst: "/sandbox_tests"
    is_bind: true
    rw: false
}}
mount {{
    src: "{output_dir}"
    dst: "/sandbox_output"
    is_bind: true
    rw: true
}}
mount {{
    src: "{STATIC_DIR}"
    dst: "{STATIC_DIR}"
    is_bind: true
    rw: false
}}
mount {{
    src: "/usr/local/bin/phantomjs"
    dst: "/usr/local/bin/phantomjs"
    is_bind: true
    rw: false
}}
mount {{
    src: "/usr/local/share"
    dst: "/usr/local/share"
    is_bind: true
    rw: false
}}
mount {{
    src: "/etc/fonts"
    dst: "/etc/fonts"
    is_bind: true
    rw: false
    mandatory: false
}}
mount {{
    src: "/usr/local/bin"
    dst: "/usr/local/bin"
    is_bind: true
    rw: false
}}
mount {{
    src: "/usr/local/libexec"
    dst: "/usr/local/libexec"
    is_bind: true
    rw: false
    mandatory: false
}}
mount {{
    src: "/opt/playwright-browsers"
    dst: "/opt/playwright-browsers"
    is_bind: true
    rw: false
    mandatory: false
}}

exec_bin {{
    path: "/bin/bash"
    arg: "-c"
    arg: "ln -sf /proc/self/fd /dev/fd 2>/dev/null; bats /sandbox_tests/tests.bats > /sandbox_output/bats_results.tap 2>&1; {_capture_command(renderer, '/sandbox_tests')}; exit 0"
}}
"""
    with open(nsjail_cfg, 'w') as f:
        f.write(config_content)

    ns_name = None
    try:
        # Setup network namespace
        rc, out, err = run_command(
            f"sudo /usr/local/sbin/nsjail-netns-setup.sh setup {job_id}"
        )
        if rc != 0:
            raise RuntimeError(f"nsjail netns setup failed: {err}")
        ns_name = out.strip()

        # Run nsjail inside the network namespace
        cmd = (
            f"sudo /sbin/ip netns exec {ns_name}"
            f" sudo /usr/local/bin/nsjail --config {nsjail_cfg}"
            f" --user 65534 --group 65534"
        )
        return run_command(cmd)
    finally:
        if ns_name:
            run_command(
                f"sudo /usr/local/sbin/nsjail-netns-setup.sh teardown {job_id}"
            )


def run_docker(input_dir, output_dir, renderer='playwright'):
    """Run tests inside a Docker container.

    Uses the pre-built sandbox-runner image on the sandbox-net network.
    Input/output dirs are bind-mounted into the container. Network isolation
    is provided by Docker's bridge networking + DOCKER-USER iptables chain
    rules that block Redis/PostgreSQL ports.
    """
    container_name = f"sandbox-{uuid.uuid4().hex[:12]}"

    cmd = (
        f"docker run"
        f" --rm"
        f" --name {container_name}"
        f" --network sandbox-net"
        f" --hostname sandbox"
        f" --dns 8.8.8.8"
        f" --cap-drop ALL"
        f" --security-opt no-new-privileges"
        f" --pids-limit 256"
        f" --memory 512m"
        f" --read-only"
        f" --shm-size=256m"
        f" --tmpfs /tmp:size=64m"
        f" --tmpfs /run:size=1m"
        f" -v {input_dir}:/sandbox_tests:ro"
        f" -v {output_dir}:/sandbox_output:rw"
        f" -v {STATIC_DIR}:/var/www/sandbox_app/sandbox_app/static:ro"
        f" sandbox-runner"
        f" /bin/bash -c '"
        f"   bats /sandbox_tests/tests.bats > /sandbox_output/bats_results.tap 2>&1;"
        f"   {_capture_command(renderer, '/sandbox_tests')};"
        f"   exit 0"
        f" '"
    )
    return run_command(cmd)


def run_systemd_socket(input_dir, output_dir, renderer='playwright'):
    """Run tests via the systemd socket-activated sandbox service.

    Sends input files as a tar archive over HTTP to the sandbox-report
    Unix socket. systemd spawns a sandboxed handler instance per connection
    with ProtectSystem=strict, PrivateTmp=yes, InaccessiblePaths, cgroup
    limits, and network namespace isolation.
    """
    import base64
    import io
    import socket as sock_mod
    import tarfile as tf_mod

    SOCKET_PATH = '/run/sandbox-report.sock'

    # Read target URL from the rendered capture.js (it's in the input dir)
    target_url_file = os.path.join(input_dir, '.target_url')
    target_url = ''
    if os.path.exists(target_url_file):
        with open(target_url_file) as f:
            target_url = f.read().strip()

    # Build input tar
    tar_buf = io.BytesIO()
    with tf_mod.open(fileobj=tar_buf, mode='w:gz') as tar:
        for fname in os.listdir(input_dir):
            fpath = os.path.join(input_dir, fname)
            if os.path.isfile(fpath):
                tar.add(fpath, arcname=fname)
    tar_bytes = tar_buf.getvalue()

    # Build HTTP request
    request = (
        'POST /run HTTP/1.0\r\n'
        'Content-Type: application/x-tar+gzip\r\n'
        'Content-Length: {}\r\n'
        'X-Target-URL: {}\r\n'
        '\r\n'
    ).format(len(tar_bytes), target_url).encode() + tar_bytes

    # Connect to Unix socket and send request
    s = sock_mod.socket(sock_mod.AF_UNIX, sock_mod.SOCK_STREAM)
    s.settimeout(SANDBOX_TIMEOUT)
    s.connect(SOCKET_PATH)
    s.sendall(request)
    s.shutdown(sock_mod.SHUT_WR)

    # Read response
    response_data = b''
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        response_data += chunk
    s.close()

    # Parse HTTP response
    header_end = response_data.find(b'\r\n\r\n')
    if header_end < 0:
        return 1, '', 'Invalid response from sandbox service'

    header_bytes = response_data[:header_end]
    body = response_data[header_end + 4:]

    headers = {}
    for line in header_bytes.decode('ascii', errors='replace').split('\r\n')[1:]:
        if ':' in line:
            key, _, value = line.partition(':')
            headers[key.strip().lower()] = value.strip()

    rc = int(headers.get('x-exit-code', '1'))
    stdout = base64.b64decode(headers.get('x-stdout', '')).decode('utf-8', errors='replace')
    stderr = base64.b64decode(headers.get('x-stderr', '')).decode('utf-8', errors='replace')

    # Extract output tar
    if body:
        import tarfile as tf_extract
        tar_out = tf_extract.open(fileobj=io.BytesIO(body), mode='r:*')
        tar_out.extractall(path=output_dir)
        tar_out.close()

    return rc, stdout, stderr


# ---------------------------------------------------------------------------
# Dispatch table
# ---------------------------------------------------------------------------

RUNNERS = {
    'firejail': run_firejail,
    'bwrap_netns': run_bwrap_netns,
    'bwrap_slirp': run_bwrap_slirp,
    'nsjail': run_nsjail,
    'docker': run_docker,
    'systemd_socket': run_systemd_socket,
}


@celery.task(name='sandbox_app.tasks.sandbox_task.run_sandbox', bind=True)
def run_sandbox(self, job_id, sandbox_type, target_url, renderer='playwright'):
    """Main Celery task: run confinement tests + screenshot in a sandbox."""
    input_dir = None
    output_dir = None

    try:
        update_job(job_id, status='running', started_at=datetime.utcnow())

        # Create temp directories
        input_dir = tempfile.mkdtemp(prefix='sandbox-in-')
        output_dir = tempfile.mkdtemp(prefix='sandbox-out-')
        os.chmod(input_dir, 0o755)
        os.chmod(output_dir, 0o777)

        # Paths as seen from inside each sandbox:
        # - firejail+chroot: /sandbox_input and /sandbox_output (bind-mounted)
        # - bwrap/nsjail: /sandbox_tests and /sandbox_output (bind-mounted)
        if sandbox_type == 'firejail':
            sb_input_dir = '/sandbox_input'
            sb_output_dir = '/sandbox_output'
        else:
            sb_input_dir = '/sandbox_tests'
            sb_output_dir = '/sandbox_output'

        # Create a resolv.conf for the sandbox with public DNS
        sandbox_resolv = os.path.join(input_dir, 'resolv.conf')
        with open(sandbox_resolv, 'w') as f:
            f.write("nameserver 8.8.8.8\nnameserver 8.8.4.4\n")

        # Render bats tests
        bats_content = render_template(
            'confinement_tests.bats.j2',
            host_ip=HOST_IP,
            redis_port=6379,
            pg_port=5432,
            static_dir=STATIC_DIR,
            input_dir=sb_input_dir,
            output_dir=sb_output_dir,
            renderer=renderer,
        )
        with open(os.path.join(input_dir, 'tests.bats'), 'w') as f:
            f.write(bats_content)

        # Render capture script (PhantomJS or Playwright)
        if renderer == 'playwright':
            capture_template = 'capture_playwright.js.j2'
        else:
            capture_template = 'capture.js.j2'
        capture_content = render_template(
            capture_template,
            target_url=target_url,
            output_dir=sb_output_dir,
        )
        with open(os.path.join(input_dir, 'capture.js'), 'w') as f:
            f.write(capture_content)

        # Write renderer marker for systemd_socket handler
        with open(os.path.join(input_dir, '.renderer'), 'w') as f:
            f.write(renderer)

        # Write target URL for systemd_socket runner (passed via HTTP header)
        with open(os.path.join(input_dir, '.target_url'), 'w') as f:
            f.write(target_url)

        # Run the sandbox
        runner = RUNNERS.get(sandbox_type)
        if not runner:
            raise ValueError(f"Unknown sandbox type: {sandbox_type}")

        rc, stdout, stderr = runner(input_dir, output_dir, renderer)

        # Collect results
        result_uuid = str(uuid.uuid4())
        result_dir = os.path.join(DATA_DIR, result_uuid)
        os.makedirs(result_dir, exist_ok=True)

        # Copy output files to result dir
        for fname in os.listdir(output_dir):
            src = os.path.join(output_dir, fname)
            dst = os.path.join(result_dir, fname)
            shutil.copy2(src, dst)

        # Build log content from multiple sources
        log_parts = []
        if stdout.strip():
            log_parts.append(f"=== STDOUT ===\n{stdout.strip()}")
        if stderr.strip():
            log_parts.append(f"=== STDERR ===\n{stderr.strip()}")

        # Include capture result JSON if present
        capture_json = os.path.join(output_dir, 'capture_result.json')
        if os.path.exists(capture_json):
            with open(capture_json) as f:
                log_parts.append(f"=== CAPTURE RESULT ===\n{f.read().strip()}")

        log_content = '\n\n'.join(log_parts) if log_parts else '(no output)'
        with open(os.path.join(result_dir, 'sandbox.log'), 'w') as f:
            f.write(log_content)

        # Parse bats TAP output
        tap_path = os.path.join(output_dir, 'bats_results.tap')
        bats_output = ''
        bats_passed = 0
        bats_failed = 0
        if os.path.exists(tap_path):
            with open(tap_path) as f:
                bats_output = f.read()
            bats_passed, bats_failed = parse_tap_output(bats_output)

        # Check for screenshot
        screenshot_path = None
        for candidate in ['screenshot.png', 'capture.png']:
            if os.path.exists(os.path.join(result_dir, candidate)):
                screenshot_path = f"{result_uuid}/{candidate}"
                break

        update_job(
            job_id,
            status='completed',
            finished_at=datetime.utcnow(),
            result_dir=result_dir,
            screenshot_path=screenshot_path,
            bats_output=bats_output,
            bats_passed=bats_passed,
            bats_failed=bats_failed,
            log_output=log_content[:100000],  # Truncate to 100KB for DB
        )

    except Exception as exc:
        error_msg = traceback.format_exc()
        update_job(
            job_id,
            status='failed',
            finished_at=datetime.utcnow(),
            error_message=error_msg,
        )
        raise

    finally:
        # Cleanup temp dirs
        if input_dir and os.path.exists(input_dir):
            shutil.rmtree(input_dir, ignore_errors=True)
        if output_dir and os.path.exists(output_dir):
            shutil.rmtree(output_dir, ignore_errors=True)
