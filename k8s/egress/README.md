# Outbound network of the agent pods (G-12)

A pod of `k8s/agents` reaches one address: a small proxy in namespace `egress`. The proxy connects only to the hosts of
`allowlist.txt`, on port 443. Everything else is blocked: other sites, addresses without a name, DNS, the API server, the
kubelet, other pods.

| File | What it is |
|---|---|
| `allowlist.txt` | The hosts, one per line, each with the reason it is needed |
| `proxy.mjs` | HTTP CONNECT proxy, Node standard library only, on the same pinned image as the agent pod |
| `egress.yaml` | Namespace, Deployment, Service and the two NetworkPolicies |
| `egress.sh` | `apply`, `check`, `state`, `denied`, `remove` |
| `preflight.mjs` | Runs in the agent pod and proves that the network is closed |
| `proxy.test.mjs`, `scripts.test.mjs` | `node --test k8s/egress/proxy.test.mjs k8s/egress/scripts.test.mjs` (CI, job `spec-check`) |

## Install, change, remove

```bash
bash k8s/egress/egress.sh apply     # once per cluster, and after every change in this folder
bash k8s/egress/egress.sh check     # exit 0: the cluster runs exactly these files
bash k8s/egress/egress.sh remove    # dispatch.sh then refuses to run
```

`apply` and `remove` use the current `kubectl` context and refuse while an agent pod runs. To allow another host, add a line
with its reason to `allowlist.txt`, then `apply`. `bash k8s/egress/egress.sh denied` lists what the proxy refused.

## What stops a job

- **Before the Job:** `dispatch.sh` runs `egress.sh check`. It refuses when the cluster differs from these files, the proxy or
  kindnet is not running, or another NetworkPolicy in namespace `default` may select the agent pods (policies add up).
- **In the pod:** `run.sh` runs `preflight.mjs` before it downloads anything, before every agent session and on exit.
- **After the job:** `dispatch.sh` compares the uid and restart count of the kindnet pods with those before the job. kindnet
  lets everything through while it restarts, and a pod check may miss that moment. This check is out of the agent's reach.
  The one in the pod runs as root, and the agents have been another user since G-09.

Each of these ends in `RESULT: FAILED reason=network: ...`: no PR, no second run with `strong`.

## How it behaves

- The proxy resolves the names, the pod has no DNS. It refuses private addresses, and cuts a connection whose TLS server name
  differs from the host asked for or is encrypted (ECH). It does not open TLS; the company proxy still does, as before.
- A refused host answers 403 at once. A connection to a plain address gets no answer and hangs until the program gives up.
- A connection opened while kindnet was away stopped passing data as soon as kindnet was back (tried with a plain TCP echo).
- A program that ignores `HTTPS_PROXY` fails on the name lookup; that shows in the pod log, not in the proxy log.

## What is left open

- **Data can leave through an allowed host**, for example to another account on GitHub, npm or the Claude API. The proxy cannot
  see that; its log has the bytes sent per connection.
- **A new pod has an open network for about 0.5 s**, until kindnet knows it. Only `run.sh` runs then, waiting in `preflight.mjs`.
- **kindnet's filter fails without a restart of its pod:** only the checks between agent steps can see it.
- **`dispatch.sh --no-wait`** cannot compare the kindnet pods; it prints the command and the value to compare.
- **`github.com` stays reachable during the whole job**, although only the clone needs it.

## Evidence

2026-12-25, a throwaway one-node kind cluster (node v1.37.0, kindnetd v20260820-69b56db7), with a control pod without the
label: every blocked target answered the control pod and not the agent pod, except `1.1.1.1:53`, which this company network
blocks for everyone. The downloads of `run.sh` and a call to the Claude API with a fake token worked through the proxy.
2026-12-28, cluster `claude-demo`: a real agent session (mode `full`, tier `fast`) ran through it. The same can be checked in any cluster by running `preflight.mjs` in a pod with and without
the label `app: claude-agent-job`.
