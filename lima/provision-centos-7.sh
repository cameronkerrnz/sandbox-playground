#!/bin/bash
# Provision script for CentOS 7.
# Expects files already copied to /opt/provision and /var/www/sandbox_app by Makefile.
# CentOS 7 is EOL; repos are archived at vault.centos.org.
# Ships Python 2.7 by default; Python 3.6 available via base repos.
set -eux
export PATH="/usr/local/bin:$PATH"

# Point repos at vault (mirrors are offline)
sed -i 's|^mirrorlist=|#mirrorlist=|g; s|^#baseurl=http://mirror.centos.org|baseurl=http://vault.centos.org|g' \
    /etc/yum.repos.d/CentOS-*.repo 2>/dev/null || true

yum install -y epel-release
yum install -y python3 python3-pip python3-devel gcc python-psycopg2

# Upgrade pip — the system pip (9.x) can't handle modern wheels
python3 -m pip install --upgrade 'pip<22' setuptools

# Pin cryptography to last version without Rust build requirement
python3 -m pip install 'cryptography<3.5'

# Install Ansible (repo version is 2.4, far too old)
python3 -m pip install ansible==2.9.27

# psycopg2 for Ansible postgresql modules — pin to version with cp36 wheel
python3 -m pip install 'psycopg2-binary<2.9.6'

# Install Ansible collections needed by roles
ansible-galaxy collection install ansible.posix community.postgresql community.general 2>/dev/null || true

cd /opt/provision
exec ansible-playbook ansible/playbook.yml \
  -i ansible/inventory \
  --extra-vars "host_ip=0.0.0.0 ansible_python_interpreter=/usr/bin/python2" \
  --connection=local
