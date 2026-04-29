#!/bin/bash
# Provision script for Ubuntu 18.04 (Bionic).
# Expects files already copied to /opt/provision and /var/www/sandbox_app by Makefile.
set -eux
export PATH="/usr/local/bin:$PATH"
export DEBIAN_FRONTEND=noninteractive

apt-get update -qq
apt-get install -y -qq software-properties-common python3-pip python3-setuptools python3-psycopg2 >/dev/null

# Ubuntu 18.04 repos have Ansible 2.5 which is too old; use pip.
pip3 install ansible==2.9.27
ansible-galaxy collection install ansible.posix community.postgresql community.general 2>/dev/null || true

cd /opt/provision
exec ansible-playbook ansible/playbook.yml \
  -i ansible/inventory \
  --extra-vars "host_ip=0.0.0.0" \
  --connection=local
