# From Kubernetes hosts to a small CloudStack cloud

I wanted to learn how an IaaS platform provisions compute, networking and storage while staying within the hardware I already owned. The design puts CloudStack management and its MySQL database on an N100, guest compute on two Ryzen hosts, and the Kubernetes control plane and OpenYurt manager on an existing VPS in France. In Korea, the worker VMs and the PostgreSQL and ClickHouse VMs share the compute hosts. I chose to defer CloudStack Kubernetes Service for this build.

## The first dependency was DHCP

The existing Kubernetes cluster and its databases are disposable. DHCP on the home LAN has to survive the rebuild. One of the Ryzen hosts currently serves DHCP and also runs a Kubernetes worker as a guest. That lets me retire the worker while keeping the host and its DHCP interface available. The first CloudStack guest will run on the other Ryzen host. A LAN client needs to acquire and renew a lease before and after changes that could affect DHCP.

## The first failure happened before installation

From the workstation, TCP connections to SSH on all three home machines and the external bastion timed out. On the VPS, I verified SSH authentication and ran a read-only disk probe. The workstation routed the home subnet through its current default gateway, and its Tailscale client could not connect to the local service. Those observations explain which paths were available during the check. The exact cause of the bastion timeout still needs verification.

I retried the TCP check from the FR VPS. All three home machines returned SSH banners from there. I then used the VPS as an SSH jump host and authenticated to all three machines. That restored remote shell access while the VPS was online. Physical console recovery still needs its own check because the VPS is part of the rebuild.

The equivalent SSH command, with private addresses and accounts replaced, is:

```sh
ssh -J operator@fr-vps.example.net operator@node-1.example.net true
```

I made the access and disk checks a separate read-only playbook. It checks SSH, reports disk identity and mount points, lists guests, and checks whether Kea is active on the gateway host. That makes it possible to repeat the same checks once an independent management path is available.

## Reconnecting over the VPN

When I connected the VPN, the workstation routed the home subnet through its tunnel interface. I repeated SSH with proxying disabled and reached the N100 and both Ryzen hosts directly. The two Ryzen machines were still running their Kubernetes worker VMs. Kea was active on the second Ryzen.

## Stopping Kubernetes without interrupting DHCP

I requested shutdown for the two worker VMs and stopped kubelet on the N100. During the shutdown the workstation lost its route to the home LAN. The VPN status showed that one of those worker VMs had been advertising the LAN subnet. Its loss also affected the route through the France VPS.

The N100 still answered on its own VPN address. I reused its already trusted LAN SSH host key through `HostKeyAlias` and then reached both physical Ryzen hosts through the N100. The N100 had zero Ready Kubernetes sandboxes. Both guest SSH endpoints refused connections, but libvirt still reported both domains as running. I stopped the two confirmed guest domains with `virsh destroy --graceful`, then checked `virsh domstate` and the Kea service. Both domains reported `shut off`, and Kea remained active. These commands stopped the guests and retained their virtual disks.

```sh
sudo virsh shutdown GUEST_NAME
sudo virsh domstate GUEST_NAME
sudo virsh destroy GUEST_NAME --graceful
sudo virsh domstate GUEST_NAME
systemctl is-active kea-dhcp4-server.service
```

On the France VPS, I disabled and stopped kubelet, then asked containerd to stop the remaining Kubernetes sandboxes. Several requests exceeded the CRI deadline. The follow-up checks showed zero Ready sandboxes and zero tasks in the `k8s.io` namespace. The Kubernetes API refused connections, while the host-level Headscale service was active.

The recovery path now uses the N100, so reinstalling that machine requires a separate installation console. I recorded the physical disk model, size and serial for both installer targets in private inventory. The installer still needs to match those identities before erasing either disk.

## Removing the previous cluster data

On the VPS and the N100, I inspected mount targets before deleting anything. Several kubelet mounts still existed after shutdown. I ran `kubeadm reset --force --cleanup-tmp-dir` with the old containerd socket. Cleanup of old sandbox records stalled. I verified that containerd had only the `k8s.io` namespace and zero running tasks, then stopped containerd. Reset reported that the CRI socket was unavailable and continued with unmounting and removing kubelet state. I checked for remaining mounts again before deleting the old Kubernetes configuration, etcd, kubelet and containerd state, CNI configuration and state, and both configured local-path volume roots. The final filesystem checks confirmed those paths were gone.

For each Ryzen, I used `virsh domblklist --details` and `qemu-img info --output=json` to verify that the powered-off worker had a dedicated QCOW2 disk without snapshots or a backing file. I then undefined the guest, removed its image and seed ISO, and verified that neither the definition nor its files remained. This removed the Kubernetes data stored inside the guest. Kea on the second Ryzen and Headscale on the VPS were still active afterward.

## Preparing the first bare-metal install

I started with the first Ryzen host. The second Ryzen is still serving Kea, and the N100 currently provides my SSH jump path into the LAN. Before booting the installer, I recorded the first Ryzen's network interfaces, bridge ports and default route alongside its disk identity in private inventory. That gives me a reference for configuring the uplink and restoring management access after installation.

I downloaded the official Ubuntu Server 24.04.5 AMD64 installer. I verified the checksum manifest's GPG signature against Ubuntu's image-signing key on the France VPS, then checked the finished ISO against that signed SHA-256 manifest. The checksum matched. The workstation had no external physical drive attached, and the first Ryzen's installer console had yet to be verified.

At the installer console I will compare the target's model, capacity and serial number with that inventory. I will first verify that the installer has a LAN address and can reach its gateway, then confirm the target disk. After the first boot I will check the host key at the console, test SSH, and confirm that Linux exposes `/dev/kvm` before installing the CloudStack agent.

## Reusing the existing host installations

The operator clarified that the goal was to reclaim storage and prepare the hosts for CloudStack. The current Ubuntu installations already had functioning KVM and libvirt. The plan changed to reuse those installations and the space returned by deleting the worker images and Kubernetes data. The verified installer ISO can serve as recovery media. After cleanup, the retained /home filesystems had 349 GiB free on the N100, 773 GiB on the first Ryzen, and 772 GiB on the second. Both Ryzen hosts showed an empty libvirt guest inventory. The N100 exposed /dev/kvm, but its first `virsh` check failed because the command was missing. Installing `qemu-kvm`, `libvirt-daemon-system` and `libvirt-clients` on the existing Ubuntu system fixed that. A second `virsh --connect qemu:///system list --all` succeeded and showed an empty guest inventory.

## Reclaiming space from the Ubuntu package cache

I ran `sudo apt-get clean` on the existing systems. I measured allocated space in `/var/cache/apt/archives` before and after the command, then checked for leftover `.deb` files. The N100 recovered about 223 MiB, the first Ryzen 194 MiB and the second Ryzen 214 MiB. The France VPS cache was already empty. This step retains installed packages. After cleaning, I verified libvirt on the N100 and first Ryzen, Kea on the second Ryzen, and Headscale on the VPS.

```sh
sudo du -sh /var/cache/apt/archives
sudo apt-get clean
sudo du -sh /var/cache/apt/archives
sudo find /var/cache/apt/archives -type f -name '*.deb' -print
```

## Checking for database remnants

The older PostgreSQL and ClickHouse workloads stored their data on Kubernetes volumes. Those volumes and the old worker disks had already been removed. I checked the four hosts for standalone database packages and services, standard database data paths, PostgreSQL data-directory markers, and listeners on the usual database ports. That found no standalone database installation and exposed two residual references to the old cluster.

- The gateway was still listening on TCP 5432. The listener belonged to nginx and forwarded to the old Kubernetes PgBouncer address. I removed the single legacy stream block, ran `nginx -t`, reloaded nginx and checked that port 5432 was closed. Kea remained active.
- The France VPS still had Kubernetes API discovery cache entries for PostgreSQL and ClickHouse. I disabled the old cluster's storage maintenance timer, removed its discovery cache, and checked that Headscale remained active.

The new PostgreSQL and ClickHouse instances will be created on separate CloudStack VMs with fresh data disks.

## Cleaning up retired libvirt assets

I used `virsh list --all`, `virsh pool-list --all` and `virsh vol-list` to check which assets remained after deleting the workers. The two Ryzen hosts had empty guest inventories and no remaining QCOW2 or raw guest disks in their configured image paths. I removed the unused Ubuntu base images and old cloud-init files, including the legacy PostgreSQL seed ISO. The deleted files accounted for about 1.17 GiB of allocated space across the two hosts.

I also undefined the inactive legacy cloud-init pool on the first Ryzen. The first pool check failed because the libvirt table output padded the pool name. Checking its state with `virsh pool-info` let me verify that it was inactive before removing it. I disabled startup of the unused default libvirt NAT network on both Ryzen hosts and stopped it on the first host after checking that the bridge had no attached interfaces. The production LAN still used `br0`, Kea stayed active, and the Ryzen storage pools and KVM devices remained available.

## Reading the old Ansible before adding CloudStack

I compared the old inventory with live host state. The first Ryzen's existing Linux bridge `br0` carries management traffic through its wired uplink. The gateway owns LAN routing and Kea. The N100 still uses a physical interface for its LAN address and became our SSH jump host after the old worker shutdown. The N100 also still has old Cilium interfaces. Any cleanup of those interfaces or changes to the N100 uplink must be checked separately from CloudStack package installation.

The old `kvm-host` role adjusts reverse-path filtering and global forwarding rules. Applying that whole role would change the existing data path. The old `kvm-provision` role creates Kubernetes-specific guests and their cloud-init seed files. Its pattern is relevant to the standalone management VM, while the CloudStack API will create worker and database instances. The legacy gateway play also restores the retired PostgreSQL proxy. The current cloud bootstrap therefore starts from a small package play that validates the existing bridge and empty guest list before installing the pinned agent.

I checked the CloudStack APT key fingerprint against the published value, scoped the key to the CloudStack repository using `Signed-By`, and installed CloudStack Agent 4.22.1.1 on the first Ryzen. The play verified a KVM device, an empty guest inventory and the live management bridge before staging the package. Afterward I confirmed that the agent was inactive and disabled, the first Ryzen still reached its gateway through `br0`, and Kea was active. I installed `virt-install` and `cloud-localds` on the N100 for the upcoming standalone management VM. No Management Server, zone or guest network has been brought up yet.

```sh
ansible-playbook -i ansible/inventory.local.yml ansible/cloudstack-packages.yml --limit initial_kvm
dpkg-query -W cloudstack-agent
systemctl is-active cloudstack-agent.service
systemctl is-enabled cloudstack-agent.service
```

The management network can use the existing LAN once its addresses have been selected. The CloudStack guest DHCP scope needs a separate broadcast domain from Kea whenever the selected offering runs a CloudStack DHCP server. Confirm the selected offering and guest segment before enabling the zone.

## Booting the management VM on the N100

I verified the Ubuntu 24.04 cloud image against its signed checksum list, made a standalone thin-provisioned root disk, and imported it into libvirt. The VM has 2 vCPUs, 6 GiB of RAM and a 64 GiB virtual root disk. Its direct macvtap NIC lets the guest join the existing LAN without moving the N100's management address onto a new bridge. Kea assigned the guest an address. I checked the active lease, validated the new reservation with Kea's `config-test` command, then used `config-reload`. The daemon PID was the same after the reload and the live config included the reservation.

The first SSH attempt through the nested proxy failed with “No route to host.” The outer SSH expanded the inner proxy's `%h` and `%p` placeholders before they reached the inner SSH. Escaping the inner placeholders as `%%h` and `%%p` restored the intended path through the first Ryzen. I trusted the guest host key printed on the libvirt serial console, then logged in and verified that cloud-init finished.

```sh
ansible-playbook -i ansible/inventory.local.yml ansible/management-vm.yml
sudo virsh --connect qemu:///system domstate cloudstack-management
ansible-playbook -i ansible/inventory.local.yml ansible/cloudstack-packages.yml --limit cloudstack_management
```

The management VM sits outside the CloudStack compute cluster. Its direct NIC reaches both Ryzen hosts on the LAN. A local connection from the N100 to its own guest needs a separate path because macvtap does not loop that traffic back to the host.

## Preparing and validating the compute zone

I installed the same CloudStack agent release on the second Ryzen and checked Kea before and after installing the package. Both Ryzen hosts use their existing `br0` and have dedicated local primary storage directories on the larger filesystem. The first VLAN probe used `ping`, which the first Ryzen lacked. A temporary TCP listener on each host then verified bidirectional tagged traffic on VLAN 3910 without changing the switch configuration. I removed the temporary interfaces and addresses after the test.

I mounted a new 128 GiB thin-provisioned guest disk for secondary storage. The first NFS configuration run stopped because Ubuntu had no `/etc/exports.d` directory. Making that directory an explicit playbook task fixed the rerun. Both Ryzen hosts then mounted the export read-only for verification. I seeded the CloudStack 4.22 KVM system VM template on this export.

The first Management Server boot ran MySQL schema migrations before the API became ready. The admin API returned HTTP 531 for the invalid test password. The bootstrap play now handles that response and verifies login again after replacing the default password. Credentials are stored in the ignored local secrets directory.

I created an Advanced zone with local storage and left allocation disabled during host enrollment. That keeps CloudStack guest DHCP out of the physical enrollment step. The first physical-network request used a single VLAN number. CloudStack requires start and end values even for one VLAN, so I retried with `3910-3910`. The management and public address ranges are outside the existing Kea pool.

The management SSH public key on Ubuntu was under `/var/lib/cloudstack/management/.ssh`. I limited this key on the host to connections from the management VM. For the first host, the key-only enrollment API returned a MySQL error because it tried to persist a null password. The agent was already connected and a separate `listHosts` showed the host `Up`. The script now checks the host's actual state after that specific API error before deciding whether enrollment succeeded. The second Ryzen returned the same response and also reached Up. With the tag test complete and zone allocation still disabled, I enrolled both hosts before launching a guest. A final API query reported both hosts Up and enabled in the same KVM cluster. I enabled agent startup on both hosts. The gateway Kea PID was unchanged through its enrollment.

## Enabling the zone and starting system VMs

I checked that both host-local primary pools were Up and that the NFS secondary store was registered. CloudStack defaults to shared primary storage for system VMs, so I explicitly enabled `system.vm.use.local.storage` for this installation. I enabled the Virtual Router provider on the physical network and then enabled zone allocation. The Secondary Storage VM and Console Proxy VM both reached Running with connected agents. Their management and public-side addresses came from the reserved ranges outside Kea's dynamic pool.

A follow-up Kea check found several earlier restarts while Ubuntu's scheduled unattended upgrade was running. I verified LAN DHCP after that maintenance by running `sudo networkctl renew enp1s0` in the management guest. Kea advanced the expiration of the reserved lease, the guest retained its address, and the Kea process did not restart during this test.

I registered the same signed Ubuntu cloud image with a pinned SHA-256 digest and let the Secondary Storage VM download it to NFS. I prepared a small host-local offering and an isolated network for the first guest. Its cloud-init probe reports the guest address, gateway, external HTTPS result and a counter stored on its root disk. A second report after reboot verifies that the guest can regain connectivity and read the original counter.

## Proving guest DHCP, internet access and disk persistence

The first test VM booted on the first Ryzen, and CloudStack placed its virtual router on the second. The isolated network attached to VLAN 3910 and used a CloudStack-managed DHCP lease. The router's dnsmasq lease table contained the guest IP.

The first network probe timed out. The chosen isolated network offering denies egress by default. I added outbound HTTPS and a temporary HTTP rule to the exact test collector address, then repeated the probe. The guest reached the Ubuntu image server over HTTPS and sent the result back through the router's source NAT.

I rebooted the guest through the CloudStack API. The guest retained its address and gateway, reached the HTTPS endpoint again, and reported boot counter 2 from the file created on boot 1. This verified storage persistence through reboot along with guest connectivity across the two Ryzen hosts.

## Opening the management console

I verified the management console through a local SSH forward and installed the Cloudflare connector package on the management VM using Ansible. The existing Cloudflare DNS token could read the zone but received HTTP 403 when checking Tunnel and Access configuration. The connector is waiting for a dedicated token. The production hostname still needs an Access policy and confirmed edge certificate coverage before publication.

## Moving PostgreSQL and ClickHouse to dedicated VMs

I tested tagged traffic between both Ryzen hosts on another VLAN before expanding CloudStack's guest VLAN range. The database guests use the resulting isolated service network. Each has 4 vCPUs, 8 GiB of memory and a 24 GiB root disk. PostgreSQL received a dedicated 64 GiB data disk on the first Ryzen, and ClickHouse received a 128 GiB data disk on the second. The router only allows management SSH forwards from the management VM address. Kea remains the DHCP service for the original LAN.

The package install initially stalled on a region-specific Ubuntu mirror. I switched the guest package sources to the official HTTPS endpoints and resumed with one installation process per guest. I replaced the empty PostgreSQL 16 bootstrap cluster with PostgreSQL 18 because the application schema uses the native `uuidv7()` function.

ClickHouse's package setup initially reported an illegal instruction. The generic QEMU CPU in that guest hid SSE 4.2 and AVX2 even though the Ryzen host supported them. I changed only the ClickHouse VM to KVM `host-model`, stopped and started it, and verified both CPU flags inside the guest. The provisioning settings now apply that CPU mode when creating the ClickHouse VM. After configuration, PostgreSQL 18.7 generated a UUIDv7 and ClickHouse 26.8.59.11 returned its default disk path. Both queries ran against the dedicated mounted data filesystems. Database listeners are currently limited to loopback pending application roles and authenticated private-network access.

```sh
python3 scripts/run-cloudstack-task.py scripts/provision-databases.py
ansible-playbook -i ansible/inventory.local.yml ansible/database-guests.yml
```

## Build status

The repository has the preflight and the package-install playbook applied to the first Ryzen host. On the FR VPS the preflight reported three successful tasks with zero changes and no failures. Using the jump host, I ran the home checks over SSH. The N100 reported a roughly 477 GiB disk and both Ryzen hosts reported roughly 932 GiB disks. All three exposed a KVM device. The preflight identified both worker guests, and the shutdown checks confirmed both had stopped while Kea was active on the second Ryzen. The management VM obtained a live DHCP lease. Both hosts are registered in the same KVM cluster, and the NFS secondary store is registered in the zone. Zone allocation is enabled and both system VMs have connected. The first guest passed the network and persistence checks above.

To reproduce the checks, create a private inventory from the example and use the existing SSH credentials.

```sh
cp ansible/inventory.example.yml ansible/inventory.local.yml
ansible-playbook -i ansible/inventory.local.yml ansible/preflight.yml --limit fr-vps
ansible-playbook -i ansible/inventory.local.yml ansible/preflight.yml --limit node-1,node-2,n100
```

The early test passed a temporary inventory through standard input. Ansible resolved zero hosts from it. Using a temporary inventory file let Ansible match the intended host and actually run the checks. Check the recap for the host name before treating a run as evidence. Subsequent entries will cover the clean OS setup, CloudStack management and storage, the first guest network, Kubernetes and the application database VMs, and the blog deployment. Each entry will include the commands used, any failures, the correction and its verification.

## References

- [Apache CloudStack installation requirements](https://docs.cloudstack.apache.org/en/4.22.0.0/installguide/overview/_requirements.html)
- [Apache CloudStack management setup](https://docs.cloudstack.apache.org/en/4.22.1.0/installguide/management-server/index.html)
