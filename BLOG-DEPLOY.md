# Build and deploy the infrastructure blog

The journal source is in `docs/`. Add a Markdown article there and add its title and path to `nav` in `mkdocs.yml`.

## Preview and validate

Use Python 3.12 on the workstation.

```sh
python3 -m venv .venv-blog
.venv-blog/bin/pip install -r requirements-blog.txt
.venv-blog/bin/mkdocs build --strict
.venv-blog/bin/mkdocs serve --dev-addr 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/`. The static output is under `site/`. Commands in the journal use private inventory paths and sample hostnames. Review diffs before publishing any logs or configuration excerpts.

## Package the website

```sh
docker build -f Dockerfile.blog -t beegy-infra-blog:local .
docker run --rm -p 127.0.0.1:8080:8080 beegy-infra-blog:local
curl -fsS http://127.0.0.1:8080/
curl -fsS http://127.0.0.1:8080/cloudstack-build-log/
```

## Configure GitOps and HTTPS

1. Choose an unused public hostname for the infrastructure journal, such as `blog.example.net`.
2. Publish the site image through the platform's image build and mirror flow, and pin the resulting tag or digest in its application values.
3. In your GitOps repository, add the catalog entry and application configuration for the site on the intended worker NodePool. Configure a ClusterIP service on port 80 targeting the image's port 8080. Use `GET /` for readiness.
4. Add the approved hostname and service to the intended Cloudflare Tunnel configuration and record its proxied DNS entry in the L2 DNS allowlist. Use the existing Cloudflare TLS termination at the edge.
5. Commit the desired state in Git. After Argo CD reconciles it, set the variables below to the deployed namespace, names, and approved hostname. Check the rollout, the origin service and the public article.

```sh
export BLOG_NAMESPACE=app-infra-blog
export BLOG_DEPLOYMENT=infra-blog
export BLOG_SERVICE=infra-blog
export BLOG_HOSTNAME=blog.example.net

kubectl -n "$BLOG_NAMESPACE" rollout status deploy/"$BLOG_DEPLOYMENT" --timeout=120s
kubectl -n "$BLOG_NAMESPACE" get endpointslices -l "kubernetes.io/service-name=$BLOG_SERVICE"
dig +short "$BLOG_HOSTNAME"
curl -fsSI "https://$BLOG_HOSTNAME/"
curl -fsS "https://$BLOG_HOSTNAME/cloudstack-build-log/" | grep -F 'From Kubernetes hosts to a small CloudStack cloud'
```
