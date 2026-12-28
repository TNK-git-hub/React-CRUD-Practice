# AI gateway (LiteLLM proxy) in kind

A minimal self-hosted AI gateway in the kind cluster `claude-demo`. It is phase 1 of the provider-independent harness.
Callers use three aliases, `strong`, `fast` and `judge`, in either of two formats:

- OpenAI format: `/v1/chat/completions` (for DeepSeek Harness later).
- Anthropic format: `/v1/messages` (for Claude Code).

There are no provider keys yet, so the aliases point at free local models served by Ollama on the Mac. Ollama stays bound
to `127.0.0.1`. Claude Code on the Mac can go through the gateway with your own Claude subscription: LiteLLM forwards the
client's OAuth token.

| File | Purpose |
|---|---|
| `namespace.yaml` | Namespace `gateway`, kept apart from the agent Jobs in `default` |
| `secrets.template.yaml` | Documentation of the Secret keys, with placeholders only. Never applied: the Secrets are created below |
| `postgres.yaml` | Postgres StatefulSet (pinned by digest, 2Gi PVC) plus a headless Service. Holds virtual keys, budgets and spend logs |
| `config.yaml` | LiteLLM config: aliases, fallbacks, probe aliases, `anthropic/*` and `claude-*`, retention; the later provider block is commented out |
| `litellm.yaml` | LiteLLM Deployment (pinned by digest; an initContainer builds the combined CA bundle) plus ClusterIP Service `litellm:4000` |
| `ollama-host.yaml` | ExternalName Service `ollama`, which points to `host.docker.internal` (Ollama on the Mac) |
| `networkpolicy.yaml` | Only the litellm pods may reach `postgres:5432` (G-12, partial) |
| `check.sh` | Governance rehearsal: aliases and logs, fallback, budget, revocation; `--claude` checks subscription forwarding |

Pinned images. Digests were read from the registries on 2026-12-04.

| Image | Index (multi-arch) digest: pulled, and verified by cosign (litellm only) | linux/arm64 manifest digest: used in the YAML |
|---|---|---|
| `ghcr.io/berriai/litellm-database:v1.108.22` (1.108 LTS line) | `sha256:052ce47710df7337cabf72087dc3c0c00dd382d93f348b95e3b849c230d6720a` | `sha256:10026f846c214368da89153a4312e3ee7c736d97a6def6b7b30e96e614014af9` |
| `docker.io/library/postgres:17.7-bookworm` | `sha256:86e0b703649d7a792bd9243ee28afc9d8f7c6b2b5638077c9d6882d4d472bbfd` | `sha256:7f64658eac6a7cbdad5ee9d52799b8fe137e2dd60e76368401924ab670495073` |

Why digests and this release: LiteLLM had two compromised releases in 2026. In March it was PyPI 1.82.7 / 1.82.8. On
Oct 21 it was v1.107.0 plus the floating tags `latest`, `main-latest` and `main-stable`, on PyPI and on the container
registries. The 1.108 LTS line starts on Nov 4, 2026, after the incident. Never use a floating tag (`lts`, `latest`,
`main-*`) in this folder.

All commands below are for zsh, run from the repo root unless a step says otherwise. Explanations are in the prose
above each block; command lines carry no comments.

## Daily startup (after a reboot or closed terminals)

Everything already lives in the cluster and in `~/.config/litellm`; after a reboot or closed terminals only the two
terminals below need to be reopened. Never start Claude Code from a terminal where `LITELLM_MASTER_KEY` is exported.

### Terminal A (leave it running)

Start Docker Desktop; the kind node container restarts with it:

```bash
open -a Docker
```

Select the kind cluster:

```bash
kubectl config use-context kind-claude-demo
```

The node must be `Ready`:

```bash
kubectl get nodes
```

`litellm-…` and `postgres-0` must be `1/1 Running`. If `ErrImageNeverPull` appears after the cluster was recreated, redo
step 7:

```bash
kubectl -n gateway get pods
```

Start the port-forward loop (step 12) and leave this terminal open:

```bash
while true; do kubectl -n gateway port-forward svc/litellm 4000:4000; sleep 2; done
```

### Terminal B (Claude Code)

Run from any folder inside your clone of this repo: this moves to the repo root.

```bash
cd "$(git rev-parse --show-toplevel)"
```

The gateway must answer `I'm alive!`:

```bash
curl -s http://localhost:4000/health/liveliness
```

This must print `no master key here`; if it prints nothing, open a new terminal:

```bash
test -z "$LITELLM_MASTER_KEY" && echo "no master key here"
```

Remove any API key or model override, so Claude Code uses your subscription login:

```bash
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_MODEL
```

Point Claude Code at the gateway:

```bash
export ANTHROPIC_BASE_URL=http://localhost:4000
```

Authenticate to the gateway with the `mac-interactive` virtual key:

```bash
export ANTHROPIC_CUSTOM_HEADERS="x-litellm-api-key: Bearer $(cat ~/.config/litellm/mac-interactive.key)"
```

Start Claude Code; `/status` must show your subscription login and the base URL `http://localhost:4000`:

```bash
claude
```

## 1. Start and check the cluster

Start Docker Desktop and wait until `docker info` answers. The kind node container restarts with Docker. You need
Docker Engine 28 or newer for `docker save --platform` in step 5. The last command must list one node in `Ready` state.

```bash
open -a Docker
docker info --format '{{.ServerVersion}}'
kind get clusters
kubectl config use-context kind-claude-demo
kubectl cluster-info
kubectl get nodes -o wide
```

## 2. Install cosign without Homebrew

Download the macOS arm64 binary and the release's checksum file, check the checksum, and install the binary into
`~/bin`, the folder that already holds `kind`. v3.1.6 was the latest cosign release on 2026-12-04. The `shasum` line
must print `cosign-darwin-arm64: OK`. If a download returns 404 (asset names changed) or the checksum does not match,
stop and report.

The checksum file comes from the same release page as the binary. It guards against a corrupted download, not against
a compromised release.

```bash
mkdir -p ~/bin ~/Downloads/cosign-v3.1.6
cd ~/Downloads/cosign-v3.1.6
curl -fsSLO https://github.com/sigstore/cosign/releases/download/v3.1.6/cosign-darwin-arm64
curl -fsSLO https://github.com/sigstore/cosign/releases/download/v3.1.6/cosign_checksums.txt
grep ' cosign-darwin-arm64$' cosign_checksums.txt | shasum -a 256 -c -
install -m 0755 cosign-darwin-arm64 ~/bin/cosign
cd -
~/bin/cosign version
```

## 3. Pull the images by digest

Pull exactly the pinned digests for linux/arm64, then give them a local tag. Without a tag the saved archive carries no
image name, and kind could not import it by name. The tag is only a local label: the YAML references the digest.

```bash
docker pull --platform linux/arm64 ghcr.io/berriai/litellm-database@sha256:052ce47710df7337cabf72087dc3c0c00dd382d93f348b95e3b849c230d6720a
docker pull --platform linux/arm64 docker.io/library/postgres@sha256:86e0b703649d7a792bd9243ee28afc9d8f7c6b2b5638077c9d6882d4d472bbfd
docker tag ghcr.io/berriai/litellm-database@sha256:052ce47710df7337cabf72087dc3c0c00dd382d93f348b95e3b849c230d6720a ghcr.io/berriai/litellm-database:v1.108.22
docker tag docker.io/library/postgres@sha256:86e0b703649d7a792bd9243ee28afc9d8f7c6b2b5638077c9d6882d4d472bbfd docker.io/library/postgres:17.7-bookworm
```

## 4. Verify the LiteLLM signature (cosign)

The 1.108.x releases are signed keyless by BerriAI's release workflow (GitHub release page of the 1.108 LTS patches and
the docs page `proxy/docker_image_security`). Verify exactly the pinned digest. The command must end with a JSON list of
verified signatures and no `Error`. If it fails, stop: do not load the image. cosign contacts the Sigstore services
(TUF, Rekor). On macOS it uses the system keychain, which already trusts the MWG CA.

Postgres (Docker Official Image) has no cosign signature from BerriAI's workflow. It is trusted through the digest pin
only.

```bash
~/bin/cosign verify --certificate-identity https://github.com/BerriAI/project-releaser/.github/workflows/release.yml@refs/heads/main --certificate-oidc-issuer https://token.actions.githubusercontent.com ghcr.io/berriai/litellm-database@sha256:052ce47710df7337cabf72087dc3c0c00dd382d93f348b95e3b849c230d6720a
```

## 5. Save the images for linux/arm64

The archives go to `~/kind-images`, outside the repo. If `docker save` rejects `--platform` (Docker older than 28),
stop and report.

```bash
mkdir -p ~/kind-images
docker save --platform linux/arm64 -o ~/kind-images/litellm-database-v1.108.22-arm64.tar ghcr.io/berriai/litellm-database:v1.108.22
docker save --platform linux/arm64 -o ~/kind-images/postgres-17.7-bookworm-arm64.tar docker.io/library/postgres:17.7-bookworm
```

## 6. Load them into kind

```bash
kind load image-archive --name claude-demo ~/kind-images/litellm-database-v1.108.22-arm64.tar
kind load image-archive --name claude-demo ~/kind-images/postgres-17.7-bookworm-arm64.tar
```

## 7. Give the images their digest names on the node

`kind load image-archive` imports the archive with containerd, which names each image by its tag plus a generated
`import-<date>@sha256:<archive digest>`. That archive digest belongs to the single-platform index written by `docker save
--platform`, not to a registry, so the node knows neither the registry's index digest nor the arm64 manifest digest
as a `<repo>@sha256:` name. The pods use `imagePullPolicy: Never` and reference the arm64 manifest digest, so without the
step below they fail with `ErrImageNeverPull` (by design, instead of silently pulling through the company proxy).

**Redo this step after every `kind load` of these images and after recreating the cluster.**

First check that each tag points exactly to the arm64 manifest digest of the table above. The output must be exactly
these two lines (order may differ); if a digest differs, stop and report, and do not tag:

- `ghcr.io/berriai/litellm-database:v1.108.22 sha256:10026f846c214368da89153a4312e3ee7c736d97a6def6b7b30e96e614014af9`
- `docker.io/library/postgres:17.7-bookworm sha256:7f64658eac6a7cbdad5ee9d52799b8fe137e2dd60e76368401924ab670495073`

```bash
docker exec claude-demo-control-plane ctr -n k8s.io images ls | awk '$1=="ghcr.io/berriai/litellm-database:v1.108.22" || $1=="docker.io/library/postgres:17.7-bookworm" {print $1, $3}'
```

Then add the digest name to the image already on the node (nothing is pulled or changed; it only adds a name):

```bash
docker exec claude-demo-control-plane ctr -n k8s.io images tag ghcr.io/berriai/litellm-database:v1.108.22 ghcr.io/berriai/litellm-database@sha256:10026f846c214368da89153a4312e3ee7c736d97a6def6b7b30e96e614014af9
docker exec claude-demo-control-plane ctr -n k8s.io images tag docker.io/library/postgres:17.7-bookworm docker.io/library/postgres@sha256:7f64658eac6a7cbdad5ee9d52799b8fe137e2dd60e76368401924ab670495073
```

Finally check that the kubelet's image service resolves exactly the references in the YAML. Both commands must print
`resolves`; if one prints `not found`, stop and report.

```bash
docker exec claude-demo-control-plane crictl inspecti ghcr.io/berriai/litellm-database@sha256:10026f846c214368da89153a4312e3ee7c736d97a6def6b7b30e96e614014af9 >/dev/null 2>&1 && echo "litellm-database: resolves" || echo "litellm-database: not found"
docker exec claude-demo-control-plane crictl inspecti docker.io/library/postgres@sha256:7f64658eac6a7cbdad5ee9d52799b8fe137e2dd60e76368401924ab670495073 >/dev/null 2>&1 && echo "postgres: resolves" || echo "postgres: not found"
```

## 8. Create the Secrets

Create the namespace first, then the two Secrets. The values are generated in the shell and reach kubectl through a
process substitution (`printf` is a shell builtin). So no value is written to a file, shown on screen, or put in a
process's argv. `LITELLM_SALT_KEY` encrypts stored credentials: never change it after the first start.

Never add `ANTHROPIC_API_KEY` to these Secrets (see "Claude subscription through the gateway"). The last command lists
the Secrets without their values.

```bash
kubectl apply -f k8s/gateway/namespace.yaml
PGPW="$(openssl rand -hex 24)"
kubectl -n gateway create secret generic postgres-secrets --from-env-file=<(printf 'POSTGRES_PASSWORD=%s\n' "$PGPW")
kubectl -n gateway create secret generic litellm-secrets --from-env-file=<(printf 'LITELLM_MASTER_KEY=sk-%s\nLITELLM_SALT_KEY=sk-%s\nDATABASE_URL=postgresql://litellm:%s@postgres.gateway.svc.cluster.local:5432/litellm\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$PGPW")
unset PGPW
kubectl -n gateway get secrets
```

## 9. Create the gateway's mwg-ca ConfigMap

This is the same CA as `mwg-ca` for the agents (k8s/agents/README.md), created in namespace `gateway` straight from the
System keychain, without writing a file. The second command must print 1 or more.

```bash
kubectl -n gateway create configmap mwg-ca --from-file=mwg-ca.crt=<(security find-certificate -c MWG -p /Library/Keychains/System.keychain)
kubectl -n gateway get configmap mwg-ca -o jsonpath='{.data.mwg-ca\.crt}' | grep -c 'BEGIN CERTIFICATE'
```

## 10. Apply

Never apply the `k8s/gateway` directory as a whole (`kubectl apply -f k8s/gateway/`): apply the files one by one, as
listed below.

The ConfigMap `litellm-config` is built from `config.yaml`. Postgres comes first, then LiteLLM. The `ca-bundle`
initContainer log must read `ca-bundle: N default + M mwg certificates`, with M of 1 or more.

```bash
kubectl -n gateway create configmap litellm-config --from-file=config.yaml=k8s/gateway/config.yaml --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f k8s/gateway/ollama-host.yaml -f k8s/gateway/networkpolicy.yaml -f k8s/gateway/postgres.yaml
kubectl -n gateway rollout status statefulset/postgres --timeout=180s
kubectl apply -f k8s/gateway/litellm.yaml
kubectl -n gateway rollout status deploy/litellm --timeout=300s
kubectl -n gateway logs deploy/litellm -c ca-bundle
kubectl -n gateway get pods -o wide
```

After any later edit of `config.yaml`, run the first command again, then
`kubectl -n gateway rollout restart deploy/litellm`.

### 10a. Confirm that TLS calls work (combined CA bundle)

LiteLLM v1.108.22 builds its TLS context from `SSL_CERT_FILE` when that variable is set; otherwise it uses
`certifi.where()` (litellm/llms/custom_httpx/http_handler.py). The runtime image has no system CA package, so certifi's
bundle is the image's default. The initContainer writes certifi's bundle plus the MWG CA to `/ca-bundle/ca-bundle.crt`.
`SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` point to that file; `REQUESTS_CA_BUNDLE` is set defensively, in case any code
path uses `requests`.

The first command makes an HTTPS call with the combined bundle, as LiteLLM does. It must print
`TLS OK, HTTP 401`: TLS worked, and 401 only means no API key was sent.

The second command is the control. It uses certifi's bundle alone and should fail with `CERTIFICATE_VERIFY_FAILED`,
which proves MWG intercepts this host from the cluster. If it succeeds instead, MWG does not intercept here, and the
combined bundle is harmless.

The end-to-end proof through LiteLLM's own HTTP client is `check.sh --claude` (step 15).

```bash
kubectl -n gateway exec deploy/litellm -c litellm -- python -c 'import os, ssl, urllib.request, urllib.error
ctx = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
try:
    print("TLS OK, HTTP", urllib.request.urlopen("https://api.anthropic.com/v1/models", context=ctx, timeout=15).status)
except urllib.error.HTTPError as e:
    print("TLS OK, HTTP", e.code)'
kubectl -n gateway exec deploy/litellm -c litellm -- python -c 'import ssl, urllib.request, certifi
ctx = ssl.create_default_context(cafile=certifi.where())
urllib.request.urlopen("https://api.anthropic.com/v1/models", context=ctx, timeout=15)'
```

### 10b. Check that the NetworkPolicy is enforced (kindnet)

A NetworkPolicy does nothing unless the CNI enforces it. The first command starts a throwaway pod without the litellm
label and tries Postgres: it must print `BLOCKED`. The second command tries from the litellm pod: it must print `OPEN`.
If the first prints `OPEN`, kindnet does not enforce policies in this cluster and G-12 (partial) is not met: stop and
report.

```bash
kubectl -n gateway run np-probe --rm -i --restart=Never --image=node:22-bookworm -- node -e 'const s = require("net").connect(5432, "postgres.gateway.svc.cluster.local"); s.setTimeout(5000); s.on("connect", () => { console.log("OPEN"); process.exit(1) }); s.on("timeout", () => { console.log("BLOCKED"); process.exit(0) }); s.on("error", e => { console.log("BLOCKED", e.code); process.exit(0) })'
kubectl -n gateway exec deploy/litellm -c litellm -- python -c 'import socket; socket.create_connection(("postgres.gateway.svc.cluster.local", 5432), 5); print("OPEN")'
```

## 11. Probe Ollama from a pod

A throwaway pod (the `node:22-bookworm` image the agent Jobs already use) lists the Ollama models.

- The first command goes through `host.docker.internal` (Docker Desktop).
- The second goes through the ExternalName Service, which is the name LiteLLM uses. A full name ending in `.local` is
  needed because Ollama on a loopback address accepts only Host headers such as `localhost`, `*.local` and `*.internal`.

Both must print `OK` followed by a list that includes `llama3.2:1b` and `qwen2.5:0.5b`.

If either prints `FAIL`: stop and report. Do not rebind Ollama to another address. Ollama stays on `127.0.0.1`.

```bash
kubectl -n gateway run ollama-probe --rm -i --restart=Never --image=node:22-bookworm -- node -e 'fetch(process.argv[1] + "/api/tags").then(r => r.json()).then(j => console.log("OK", j.models.map(m => m.name).join(" "))).catch(e => { console.log("FAIL", e.cause ? e.cause.code : e.message); process.exit(1) })' http://host.docker.internal:11434
kubectl -n gateway run ollama-probe --rm -i --restart=Never --image=node:22-bookworm -- node -e 'fetch(process.argv[1] + "/api/tags").then(r => r.json()).then(j => console.log("OK", j.models.map(m => m.name).join(" "))).catch(e => { console.log("FAIL", e.cause ? e.cause.code : e.message); process.exit(1) })' http://ollama.gateway.svc.cluster.local:11434
```

## 12. Port-forward loop (Mac → gateway)

Run this in a separate terminal and leave it running. The port-forward binds to localhost only, needs no cluster
recreation, and the loop restarts it when the pod restarts. kind NodePorts are not reachable from macOS without
`extraPortMappings`, and adding those would need a new cluster.

```bash
while true; do kubectl -n gateway port-forward svc/litellm 4000:4000; sleep 2; done
```

From the first terminal, this must print `I'm alive!`:

```bash
curl -s http://localhost:4000/health/liveliness
```

## 13. Create the two virtual keys

The master key is loaded from the Secret into the shell environment without printing it. Every call passes it to
curl as `--config <(printf ...)`, so it is never in an argv.

- `mac-interactive` is written to `~/.config/litellm/mac-interactive.key` with mode 600.
- `pod-agent` goes straight into Secret `gateway-pod-agent` in namespace `default`, where the agent Jobs run. No Job
  uses it yet (G-13).

Each key lists its aliases and their fallback targets (`strong-fallback`, `fast-fallback`, `judge-fallback`). At
v1.108.22 the proxy skips a fallback the caller's key cannot call (`general_settings.enforce_fallback_model_access`,
default true), so without them a real outage returns the primary's error instead of falling back. Neither key lists
`fallback-probe` or `budget-probe`. Budgets are in USD per day (`budget_duration: 1d`). Subscription calls are counted
at Anthropic API list prices.

Load the master key from the Secret into this shell, without printing it:

```bash
export LITELLM_MASTER_KEY="$(kubectl -n gateway get secret litellm-secrets -o jsonpath='{.data.LITELLM_MASTER_KEY}' | base64 -d)"
```

Create the folder for the Mac key:

```bash
mkdir -p ~/.config/litellm
```

Make that folder readable by you only:

```bash
chmod 700 ~/.config/litellm
```

Create `mac-interactive` and write its key to `~/.config/litellm/mac-interactive.key` with mode 600:

```bash
( umask 077; curl -sS http://localhost:4000/key/generate --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") -H 'Content-Type: application/json' -d '{"key_alias":"mac-interactive","models":["strong","fast","judge","strong-fallback","fast-fallback","judge-fallback","anthropic/*","claude-*"],"max_budget":100,"budget_duration":"1d"}' | python3 -c 'import sys, json; sys.stdout.write(json.load(sys.stdin)["key"])' > ~/.config/litellm/mac-interactive.key )
```

Create `pod-agent` and put its key straight into Secret `gateway-pod-agent` in namespace `default`:

```bash
curl -sS http://localhost:4000/key/generate --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") -H 'Content-Type: application/json' -d '{"key_alias":"pod-agent","models":["strong","fast","judge","strong-fallback","fast-fallback","judge-fallback"],"max_budget":20,"budget_duration":"1d"}' | python3 -c 'import sys, json; sys.stdout.write(json.load(sys.stdin)["key"])' | kubectl -n default create secret generic gateway-pod-agent --from-file=LITELLM_API_KEY=/dev/stdin
```

### Update existing keys

Use these instead of the two create commands when the keys already exist (for example, created before the fallback
targets were added). Each key reaches curl only through stdin: python3 reads it from stdin and writes the JSON body to
curl's stdin, so it is never in an argv and never printed. Only the updated model list is printed. Then run the check
below.

Set the model list of `mac-interactive`, reading its key from `~/.config/litellm/mac-interactive.key`:

```bash
python3 -c 'import sys, json; sys.stdout.write(json.dumps({"key": sys.stdin.read().strip(), "models": ["strong","fast","judge","strong-fallback","fast-fallback","judge-fallback","anthropic/*","claude-*"]}))' < ~/.config/litellm/mac-interactive.key | curl -sS http://localhost:4000/key/update --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") -H 'Content-Type: application/json' --data-binary @- | python3 -c 'import sys, json; d = json.load(sys.stdin); print("error:", str(d["error"].get("message"))[:200]) if "error" in d else print("mac-interactive models:", d.get("models"))'
```

Set the model list of `pod-agent`, decoding its key from Secret `gateway-pod-agent` inside the pipe:

```bash
kubectl -n default get secret gateway-pod-agent -o jsonpath='{.data.LITELLM_API_KEY}' | base64 -d | python3 -c 'import sys, json; sys.stdout.write(json.dumps({"key": sys.stdin.read().strip(), "models": ["strong","fast","judge","strong-fallback","fast-fallback","judge-fallback"]}))' | curl -sS http://localhost:4000/key/update --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") -H 'Content-Type: application/json' --data-binary @- | python3 -c 'import sys, json; d = json.load(sys.stdin); print("error:", str(d["error"].get("message"))[:200]) if "error" in d else print("pod-agent models:", d.get("models"))'
```

Check the result without showing any key. The file must be non-empty, and the list must show both aliases with their
models and budgets. Only the alias, models, budget and blocked flag are printed; no key or key hash.

```bash
test -s ~/.config/litellm/mac-interactive.key && echo "mac-interactive key saved"
curl -sS 'http://localhost:4000/key/list?return_full_object=true' --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") | python3 -c 'import sys, json; [print(k.get("key_alias"), k.get("models"), k.get("max_budget"), k.get("budget_duration"), "blocked=%s" % k.get("blocked")) for k in json.load(sys.stdin).get("keys", []) if isinstance(k, dict)]'
```

## 14. Run check.sh

`check.sh` uses the exported `LITELLM_MASTER_KEY` and the port-forward. It creates temporary keys (15 minutes, deleted
on exit) and prints `PASS:` / `FAIL:` per step, with the governance rows, and `RESULT: PASS|FAIL` at the end. It
never prints a key or the `api_key` hash column. `GATEWAY_URL` (default `http://localhost:4000`) and `GATEWAY_NS`
(default `gateway`) can be set in the environment.

```bash
k8s/gateway/check.sh
```

## 15. Optional: check.sh --claude

This sends one short prompt with Claude Code through the gateway and your Claude subscription. Claude Code must be
logged in with "Claude account with subscription", and no `apiKeyHelper`, `ANTHROPIC_API_KEY` or
`ANTHROPIC_AUTH_TOKEN` may be in `~/.claude/settings.json` or project settings. The step checks three things:

- The call succeeds.
- The spend log records `used_client_oauth_token=true`.
- A grep for `sk-ant-oat` finds 0 rows in `LiteLLM_SpendLogs` / `LiteLLM_ErrorLogs` and 0 lines in the gateway log
  (counts only; nothing matching is printed).

```bash
k8s/gateway/check.sh --claude
```

## 16. Claude Code on the Mac through the gateway

Run this in the terminal where you start Claude Code. Inside Claude Code, `/status` must show your subscription
login, not an API key.

```bash
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_MODEL
export ANTHROPIC_BASE_URL=http://localhost:4000
export ANTHROPIC_CUSTOM_HEADERS="x-litellm-api-key: Bearer $(cat ~/.config/litellm/mac-interactive.key)"
claude
```

When you are done with admin work, remove the master key from the shell:

```bash
unset LITELLM_MASTER_KEY
```

## Claude subscription through the gateway

LiteLLM forwards Claude Code's subscription OAuth token (sent in `Authorization`) to direct `anthropic/` deployments on
`/v1/messages`, ahead of any configured API key, and adds the OAuth beta header. The client authenticates to the gateway
with its virtual key in `x-litellm-api-key`. Source: docs page `tutorials/claude_code_max_subscription`, "Since
v1.81.14". The docs site is not versioned, so check.sh `--claude` is the check on v1.108.22.

The spend log records `used_client_oauth_token=true`, and cost is computed at Anthropic API list prices.

- **Issue #42170** (BerriAI/litellm, open): the reporter got `401 Missing Anthropic API Key` with the tutorial config on
  1.103.0rc1. It worked only after adding `general_settings.forward_client_headers_to_llm_api: true`. That line stays
  commented out in `config.yaml`: test without it first. If `check.sh --claude` fails with that error, stop and report.
  Do not enable it on your own, because it also forwards the clients' other `x-*` headers upstream.
- **Never set `ANTHROPIC_API_KEY` in the gateway** (Deployment env or Secret). An Anthropic key there is used upstream
  instead of the caller's subscription token, so subscription traffic would be billed to the company account. The later
  company key reads `GATEWAY_ANTHROPIC_API_KEY` (commented block in `config.yaml`).
- The `/anthropic` pass-through route and `/v1/messages/count_tokens` use configured credentials, not the forwarded
  token. Use the proxy root as `ANTHROPIC_BASE_URL`.

## Revoke a key (G-24)

One command blocks a key. It takes effect after the delay `check.sh` measured, because LiteLLM caches key lookups.
The key is read from where step 13 put it and passed through stdin, never in an argv. `/key/unblock` takes the same
body and undoes the block; `/key/delete` with body `{"keys":["..."]}` removes the key for good.

Block `mac-interactive`:

```bash
printf '{"key":"%s"}' "$(cat ~/.config/litellm/mac-interactive.key)" | curl -sS http://localhost:4000/key/block --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") -H 'Content-Type: application/json' --data-binary @- | python3 -c 'import sys, json; print("blocked=%s" % json.load(sys.stdin).get("blocked"))'
```

Block `pod-agent`:

```bash
printf '{"key":"%s"}' "$(kubectl -n default get secret gateway-pod-agent -o jsonpath='{.data.LITELLM_API_KEY}' | base64 -d)" | curl -sS http://localhost:4000/key/block --config <(printf 'header = "Authorization: Bearer %s"\n' "$LITELLM_MASTER_KEY") -H 'Content-Type: application/json' --data-binary @- | python3 -c 'import sys, json; print("blocked=%s" % json.load(sys.stdin).get("blocked"))'
```

## Spend-log retention (30 days)

`config.yaml` sets `general_settings.maximum_spend_logs_retention_period: "30d"`, and the cleanup job runs every
`"1d"`. At v1.108.22 this is open source: `litellm/proxy/db/db_transaction_queue/spend_log_cleanup.py` has no licence
check, and the docs page `proxy/spend_logs_deletion` says "Every setting on this page works without an enterprise
license". The job deletes `LiteLLM_SpendLogs` rows whose `startTime` is older than the cutoff.

If the job does not run on this version, use the manual cleanup below. It deletes the same rows by hand, and the
`SELECT` shows the oldest row that is left.

```bash
kubectl -n gateway exec -i statefulset/postgres -c postgres -- psql -U litellm -d litellm <<'SQL'
DELETE FROM "LiteLLM_SpendLogs" WHERE "startTime" < now() - interval '30 days';
SELECT min("startTime") AS oldest_row, count(*) AS rows_left FROM "LiteLLM_SpendLogs";
SQL
```

Prompt and response bodies are not stored (`store_prompts_in_spend_logs: false`). Turn that on only for short
debugging, then off again.

## Governance rows

| Row | What it requires | Evidence after this phase |
|---|---|---|
| G-01 | Budget per virtual key per day | `check.sh` budget step: a key with a tiny daily budget is refused with `budget_exceeded` (HTTP 422 by default). `mac-interactive` 100 USD/day, `pod-agent` 20 USD/day |
| G-13 | A pod holds only a virtual key | **Not met yet** on the subscription path. The agent pods still hold `CLAUDE_CODE_OAUTH_TOKEN` (Secret `agent-secrets` in `default`). Secret `gateway-pod-agent` exists, but no Job uses it yet |
| G-15 | Log every call: key, alias, model, tokens, cost | `check.sh` alias step: one `LiteLLM_SpendLogs` row per call (key alias, model alias, model, tokens, spend) |
| G-22 | Pinned versions | Digests in `litellm.yaml` / `postgres.yaml`; cosign verify (step 4); `ctr images ls` + `crictl inspecti` (step 7); `check.sh` preflight compares the running pods' imageID with the YAML |
| G-24 | One command revokes the key | `check.sh` revocation step: `POST /key/block`, then calls are refused after a measured delay; `/key/delete`. Command above |
| G-12 (partial) | Network isolation | `networkpolicy.yaml`: only litellm pods reach `postgres:5432`. Enforcement proof in step 10b. The agent pods: `k8s/egress/README.md` |

Enterprise licence: none of the above needs one in LiteLLM's tier table (`/docs/enterprise`). Virtual keys, per-key
budgets and models, spend logs, fallbacks, `/key/block` and telemetry opt-out are open source. Audit logs (who
created or revoked a key), key rotation and per-model budgets per key are Enterprise only, and are not used here.

## Notes

- Telemetry: off by default for self-hosted, and forced off with `LITELLM_TELEMETRY_DISABLED=true` in `litellm.yaml`.
  `LITELLM_LOCAL_MODEL_COST_MAP=True` stops the startup fetch of the price map from GitHub.
- Fallback testing: `mock_testing_fallbacks` has been stripped from proxy requests since v1.85.0, so `check.sh` uses the
  `fallback-probe` alias. Its primary is a valid model behind a closed port (`http://127.0.0.1:1`, a realistic
  outage), so a 200 answer can only come from the fallback.
- The probe aliases `fallback-probe` and `budget-probe` (fake price) exist for `check.sh` only.
- Postgres data lives on a kind local-path PVC and is lost with the cluster (accepted for this phase).
- MWG TLS proof is deferred: in step 10a MWG did not intercept `api.anthropic.com` from the cluster (the certifi-only
  control passed), so the MWG CA in the combined bundle is not yet proven necessary; repeat 10a against a host MWG
  intercepts on the day provider keys arrive.
- Managed settings: with a custom `ANTHROPIC_BASE_URL`, Claude Code does not fetch managed settings or organization
  policy (visible in `/status`). This matters once a Team/Enterprise plan with central policy is used.
