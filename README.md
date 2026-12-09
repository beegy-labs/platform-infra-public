# Platform infrastructure

This repository owns the CloudStack and Kubernetes rebuild. The country control plane and OpenYurt manager run on the existing FR VPS. CloudStack in Korea provisions Kubernetes workers and dedicated PostgreSQL and ClickHouse VMs. CKS is deferred. Kea DHCP on the existing LAN remains available throughout the transition.

## First stage

1. Copy `ansible/inventory.example.yml` to `ansible/inventory.local.yml`. Set reachable management endpoints and load existing SSH credentials from the operator's secret store. Run the preflight and inspect available space on the existing filesystems. From an installation client, verify DHCP lease acquisition and renewal.
2. Prepare the management VM on the N100. Choose a unique MAC and the N100 uplink in private inventory. The VM uses existing Kea DHCP on a direct libvirt interface. Confirm its lease and SSH host key before installing the management package.
3. Reuse the existing Ubuntu installation on the first Ryzen host. The package play configures the signed CloudStack 4.22 APT repository on Ubuntu 24.04 and uses the pinned 4.22.1.1 package versions. Check the selected hosts before running the package play. It installs packages with service startup suppressed. MySQL configuration, CloudStack initialization, storage, networking and compute registration are subsequent steps.

```sh
ansible-playbook -i ansible/inventory.local.yml ansible/preflight.yml
ansible-playbook -i ansible/inventory.local.yml ansible/management-vm.yml
ansible-playbook -i ansible/inventory.local.yml ansible/cloudstack-packages.yml --list-hosts
ansible-playbook -i ansible/inventory.local.yml ansible/cloudstack-packages.yml --limit cloudstack_management
ansible-playbook -i ansible/inventory.local.yml ansible/management-server.yml
ansible-playbook -i ansible/inventory.local.yml ansible/management-admin.yml
ansible-playbook -i ansible/inventory.local.yml ansible/cloudstack-packages.yml --limit initial_kvm:additional_kvm
ansible-playbook -i ansible/inventory.local.yml ansible/compute-hosts.yml
ansible-playbook -i ansible/inventory.local.yml ansible/secondary-storage.yml
```

Keep inventory and credentials outside Git. The public-facing build log lives in [From Kubernetes hosts to a small CloudStack cloud](docs/cloudstack-build-log.md).

Run the zone and enrollment script on the management VM with deployment values and the admin password provided as JSON over stdin from private inventory. It creates a disabled zone so host enrollment and the first guest launch can be verified separately.

After enrollment, use the same private zone settings to activate the zone and prepare the Ubuntu test template, isolated guest network and local offering. Set `smoke_host` and the rendered `smoke_userdata` in those settings when ready to boot the test VM. The userdata in `scripts/smoke-cloud-init.yml` expects a live HTTP collector and test nonce.

```sh
python3 scripts/run-cloudstack-task.py scripts/activate-zone.py
python3 scripts/run-cloudstack-task.py scripts/smoke-guest.py
```

The [blog setup and deployment guide](BLOG-DEPLOY.md) covers the local preview, static build, container image, Argo CD and HTTPS verification.

The [CloudStack operator access guide](CLOUDSTACK-ACCESS.md) covers the SSH access path and the Cloudflare connector play.

## Database guests

Add the fields in [the database settings example](examples/database-guests.example.json)
to your private CloudStack zone settings. Replace the example network, host
names, and SSH public key with verified values. Use the management VM address
as the only allowed source for SSH forwards. Then add the returned router
address and ports to your private Ansible inventory, with the SSH path through
the management VM. The database play verifies that each guest has the
fresh data disk expected by the inventory before it mounts the disk.

```sh
python3 scripts/run-cloudstack-task.py scripts/provision-databases.py
ansible-playbook -i ansible/inventory.local.yml ansible/database-guests.yml
```
