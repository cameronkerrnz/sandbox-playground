#!/bin/bash
# Provision script for AlmaLinux 9.
# Expects files already copied to /opt/provision and /var/www/sandbox_app by Makefile.
set -eux
export PATH="/usr/local/bin:$PATH"

dnf install -y epel-release
dnf install -y ansible-core python3-pip python3-psycopg2
ansible-galaxy collection install ansible.posix community.postgresql community.general 2>/dev/null || true

cd /opt/provision
exec ansible-playbook ansible/playbook.yml \
  -i ansible/inventory \
  --extra-vars "host_ip=0.0.0.0" \
  --connection=local
