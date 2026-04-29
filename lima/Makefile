DISTROS := ubuntu-1804 ubuntu-2404 centos-7 almalinux-9
# CentOS 7 uses plain mode (no guest agent — old systemd)
PLAIN_DISTROS := centos-7
STANDARD_DISTROS := $(filter-out $(PLAIN_DISTROS),$(DISTROS))
VM_PREFIX := sandbox-
LIMA_DIR := $(HOME)/.lima
PROJECT_ROOT := $(abspath ..)

.PHONY: list help $(foreach d,$(DISTROS),create-$(d) start-$(d) stop-$(d) destroy-$(d) shell-$(d) provision-$(d))

help:
	@echo "Usage: make <target>"
	@echo ""
	@echo "Targets (replace DISTRO with one of: $(DISTROS)):"
	@echo "  create-DISTRO     Create a Lima VM (does not start it)"
	@echo "  start-DISTRO      Start a VM"
	@echo "  stop-DISTRO       Stop a running VM"
	@echo "  destroy-DISTRO    Delete a VM entirely"
	@echo "  shell-DISTRO      Open a shell in the VM"
	@echo "  provision-DISTRO  Copy project files into VM and run Ansible"
	@echo "  list              List all Lima VMs"
	@echo ""
	@echo "Example:"
	@echo "  make create-ubuntu-2404"
	@echo "  make start-ubuntu-2404"
	@echo "  make provision-ubuntu-2404"
	@echo ""
	@echo "Plain-mode VMs ($(PLAIN_DISTROS)) also support:"
	@echo "  port-forward-DISTRO   Forward localhost:8080 -> guest:80 (Ctrl-C to stop)"

# Per-VM SSH config (for plain-mode VMs)
ssh_config = $(LIMA_DIR)/$(VM_PREFIX)$(1)/ssh.config
ssh_host = lima-$(VM_PREFIX)$(1)

# --- Standard (guest-agent) distros ---

define STANDARD_RULES
create-$(1):
	limactl create --tty=false --name=$(VM_PREFIX)$(1) $(1).yaml

start-$(1):
	limactl start $(VM_PREFIX)$(1)

stop-$(1):
	limactl stop $(VM_PREFIX)$(1)

destroy-$(1):
	limactl delete --force $(VM_PREFIX)$(1)

shell-$(1):
	limactl shell $(VM_PREFIX)$(1)

provision-$(1):
	@echo "Copying project files into $(VM_PREFIX)$(1) using tar over shell..."
	limactl shell $(VM_PREFIX)$(1) sudo bash -c 'rm -rf /opt/provision && mkdir -p /opt/provision'
	tar --exclude-vcs --exclude=.gitignore -C $(PROJECT_ROOT) -cf - ansible app lima \
		| limactl shell $(VM_PREFIX)$(1) sudo tar -C /opt/provision -xf -
	@echo "Running Ansible provisioning..."
	limactl shell $(VM_PREFIX)$(1) sudo bash /opt/provision/lima/provision-$(1).sh
endef

# --- Plain-mode distros (no guest agent) ---

define PLAIN_RULES
create-$(1):
	limactl create --tty=false --name=$(VM_PREFIX)$(1) $(1).yaml

start-$(1):
	limactl start $(VM_PREFIX)$(1)

stop-$(1):
	limactl stop $(VM_PREFIX)$(1)

destroy-$(1):
	limactl delete --force $(VM_PREFIX)$(1)

shell-$(1):
	ssh -F $(call ssh_config,$(1)) $(call ssh_host,$(1))

provision-$(1):
	@echo "Copying project files into $(VM_PREFIX)$(1) using tar over ssh..."
	ssh -F $(call ssh_config,$(1)) $(call ssh_host,$(1)) 'sudo rm -rf /opt/provision /var/www/sandbox_app/venv && sudo mkdir -p /opt/provision && sudo chmod 777 /opt/provision'
	tar --exclude-vcs --exclude=.gitignore -C $(PROJECT_ROOT) -cf - ansible app | ssh -F $(call ssh_config,$(1)) $(call ssh_host,$(1)) 'sudo tar -C /opt/provision -xf -'
	@echo "Running Ansible provisioning..."
	ssh -F $(call ssh_config,$(1)) $(call ssh_host,$(1)) 'sudo bash /opt/provision/lima/provision-$(1).sh'

port-forward-$(1):
	@echo "Forwarding localhost:8080 -> $(VM_PREFIX)$(1):80 (Ctrl-C to stop)"
	ssh -F $(call ssh_config,$(1)) $(call ssh_host,$(1)) -N -L 8080:localhost:80
endef

$(foreach d,$(STANDARD_DISTROS),$(eval $(call STANDARD_RULES,$(d))))
$(foreach d,$(PLAIN_DISTROS),$(eval $(call PLAIN_RULES,$(d))))

list:
	limactl list
