# Deploy VMOtter with Ansible

Use Ubuntu hosts with KVM for the workers and an Ubuntu host or VM for the controller. Each worker needs a readable Ubuntu cloud image and, when configured, an active libvirt network. Prepare guest networking and DNS separately. The play leaves physical DHCP and routing alone.

Build the binary on Linux for your hosts' architecture and build the dashboard from the [VMOtter repository](https://github.com/beegy-labs/vmotter).

```sh
cargo build --release --locked --no-default-features
npm --prefix apps/dashboard ci
npm --prefix apps/dashboard run build
```

From the infrastructure repository, copy the example inventory into the Git-ignored secrets directory.

```sh
mkdir -p -m 700 .secrets
cp ansible/vmotter-inventory.example.yml .secrets/vmotter-inventory.yml
chmod 600 .secrets/vmotter-inventory.yml
```

Set the SSH addresses, artifact paths, worker image paths, and guest network in the inventory. If you change a worker's storage path, set `vmotter_worker_storage` on the worker and use the same path under the controller's worker configuration. Ensure its parent directories can be traversed by QEMU.

Create a dedicated Ed25519 key for controller-to-worker access and verify each worker's host key before adding it to the controller's `known_hosts` source file. Set `vmotter_worker_public_key` and `vmotter_admin_token` in a private `.secrets/vmotter-vars.yml` file or encrypt the file with Ansible Vault. Generate a fresh token with `openssl rand -hex 32`. Set `vmotter_admin_password_hash` to an Argon2id password hash to sign in as `admin` with a separate password. The token authenticates API clients and serves as the local dashboard password when no hash is supplied.

The example provisions PostgreSQL on the controller. To use a PostgreSQL instance you already manage, disable `vmotter_manage_postgresql` and supply a reachable PostgreSQL Unix socket directory on the controller. The service needs access to the `vmotter` database as the `vmotter` role.

```sh
ansible-playbook -i .secrets/vmotter-inventory.yml ansible/vmotter.yml --list-hosts
ansible-playbook -i .secrets/vmotter-inventory.yml ansible/vmotter.yml -e @.secrets/vmotter-vars.yml
```

The play checks each worker's libvirt inventory over SSH and the controller's authenticated API over loopback. To use the dashboard, keep this tunnel open and visit `http://127.0.0.1:8088`.

```sh
ssh -N -L 8088:127.0.0.1:8088 ubuntu@controller-01.example.com
```

## Managed VM SSH

Set `vmotter_controller_config.ssh_user_ca` to
`/var/lib/vmotter/.ssh/guest-user-ca` and configure the private DHCP lease
file under `vmotter_controller_config.dns`. The play creates the user CA on
the controller once. Keep that private key with controller backups so VMs
continue trusting the controller after recovery.

Allow the controller to reach guest TCP port 22 on the private network.
The console proxy needs WebSocket upgrades on `/api/instances/*/ssh` and
`/api/instances/*/ssh/transport`. Keep the external console Host header.
New Ubuntu VMs receive the guest configuration automatically.

Build the local VMOtter CLI with default features to use `vmotter ssh`.
The server build above only needs the controller and worker commands.
Browser sessions expire after eight hours and survive service restarts.
Changing the administrator password revokes them.

## Cloudflare DNS

In the administrator dashboard, open **Domains → Cloudflare DNS**.
Use a Cloudflare API token with Zone Read and DNS Write for the intended
zone, load its domains, and save the selected domain. The integration
stores the token encrypted in PostgreSQL. Keep the controller key at
`/var/lib/vmotter/.ssh/cloudflare-dns.key` with private backups.

Choose a default DNS region under **Domains**. For each region, enter
the publicly reachable gateway IP under **Cloudflare DNS**. The controller
creates a DNS-only wildcard such as `*.seoul.public.example.com`. The
gateway owns the public address, firewall routes, and HTTPS certificates.

VMOtter also places exact DNS-only IPv4 records for VMs with an applied edge
rule from public TCP 22 to guest TCP 22 and a private DHCP lease. Exact
records take precedence over regional wildcards. The integration only
updates and removes its own records.

## Optional edge agent

Set a distinct `vmotter_edge_token` in the private variables and redeploy
the controller. Define a `vmotter_edges` inventory group with one ingress
host and a `vmotter_edge_config` mapping. Supply the controller HTTPS origin,
dedicated Nginx listener, managed guest subnet and prefix, guest and public
interfaces, permitted ingress addresses, and hostname suffix. The edge host
needs Nginx, nftables, curl, and a route to the managed guest subnet.

Run `ansible/vmotter-edge.yml` with this inventory. It runs a separate
Nginx instance and periodically reconciles policy from the controller.
