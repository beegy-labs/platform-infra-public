# CloudStack operator access

The Management Server serves its UI at `http://127.0.0.1:8080/client/` on the management VM. An SSH local forward can make that endpoint available on an operator workstation today. Use the host and SSH options from the private `cloudstack_management` inventory.

```sh
ssh -N -L 127.0.0.1:18080:127.0.0.1:8080 ubuntu@MANAGEMENT_VM
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18080/client/
```

## Access-protected public hostname

Use an operator-only hostname such as `cloudstack.example.net` for the management console. Provision a dedicated remotely managed Cloudflare Tunnel. The destination is `http://127.0.0.1:8080` on the management VM, where its connector runs independently of Kubernetes. Use Cloudflare account credentials scoped for Tunnel and Access configuration. A zone DNS token alone cannot configure those account resources.

1. Create a self-hosted Cloudflare Access application for the full hostname and allow the intended operator identities. Configure tunnel-side Access validation with the application's audience and team name.
2. Verify edge TLS coverage for the full hostname. Cloudflare Universal SSL on a full zone covers the apex and first-level subdomains. If the chosen hostname is nested, check whether the edge certificate covers it.
3. Create the dedicated tunnel and store its connector token in `.secrets/cloudstack-tunnel-token` with owner-only permissions. Apply the connector play below and verify the tunnel connects.
4. Publish the application route with Access protection and the proxied CNAME. Record the hostname in the DNS reconciler inventory before enabling pruning.
5. Check DNS, TLS and the unauthenticated response. The browser should encounter Cloudflare Access before reaching CloudStack. Complete an operator login to verify the protected path.

```sh
ansible-playbook -i ansible/inventory.local.yml ansible/cloudflare-connector.yml
dig +short cloudstack.example.net
curl -sS -o /dev/null -w '%{http_code}\n' https://cloudstack.example.net/client/
```

References

- [Cloudflare self-hosted Access applications](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/)
- [Cloudflare Universal SSL coverage](https://developers.cloudflare.com/ssl/edge-certificates/universal-ssl/limitations/)
