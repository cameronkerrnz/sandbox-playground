#!/bin/bash
# Provision script for Ubuntu 24.04 (Noble).
# Expects files already copied to /opt/provision and /var/www/sandbox_app by Makefile.
set -eux
export PATH="/usr/local/bin:$PATH"
export DEBIAN_FRONTEND=noninteractive

apt-get update -qq
apt-get install -y -qq software-properties-common ansible python3-pip python3-venv python3-psycopg2 >/dev/null

cd /opt/provision
exec ansible-playbook ansible/playbook.yml \
  -i ansible/inventory \
  --extra-vars "host_ip=0.0.0.0" \
  --connection=local
