#!/usr/bin/env bash
# The egress proxy and the NetworkPolicies of the agent pods (control G-12).
#   egress.sh apply    create / update them in the current cluster (not while an agent pod runs: it restarts the proxy)
#   egress.sh check    exit 0 only when the cluster runs exactly this version; prints the values dispatch.sh gives the pod
#   egress.sh state    the pods that enforce the policies (kindnet): uid and restarts. While one restarts the network is OPEN,
#                      so dispatch.sh compares this before and after a job; different = the job counts as failed
#   egress.sh denied [since] [pod ip]   what the proxy refused (default: the last 2 hours, every pod), without the name
#                      preflight.mjs asks for on purpose
#   egress.sh remove   take everything away (not while an agent pod runs); dispatch.sh then refuses to run
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fail() { echo "egress: $*" >&2; exit 1; }
sha() { if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi | awk '{print $1}'; }
render() {
  local config
  config="$(cat "$DIR/proxy.mjs" "$DIR/allowlist.txt" | sha)"
  sed "s|__CONFIG_SHA__|$config|" "$DIR/egress.yaml"
  echo "---"
  kubectl -n egress create configmap egress-proxy --from-file="$DIR/proxy.mjs" --from-file="$DIR/allowlist.txt" --dry-run=client -o yaml
}
# A change now would open the network of a running agent, or cut its connections
no_running_agents() {
  local pods
  pods="$(kubectl -n default get pods -l app=claude-agent-job -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.phase}{"\n"}{end}')" \
    || fail "cannot list the agent pods"
  pods="$(awk 'NF && $2 != "Succeeded" && $2 != "Failed" { print $1 }' <<<"$pods")"
  [[ -z "$pods" ]] || fail "agent pods are running, try again when they are done: $(tr '\n' ' ' <<<"$pods")"
}
# Policies add up: another one that selects the agent pods can open a route. Fine only when it names another `app`.
no_other_policy() {
  local list other
  list="$(kubectl -n default get networkpolicies -o json)" || fail "cannot list the NetworkPolicies of namespace default"
  other="$(python3 -c '
import json, sys
for p in json.load(sys.stdin)["items"]:
    app = ((p["spec"].get("podSelector") or {}).get("matchLabels") or {}).get("app")
    if p["metadata"]["name"] != "agent-only-to-egress-proxy" and app in (None, "claude-agent-job"):
        print(p["metadata"]["name"])' <<<"$list")" || fail "cannot read the NetworkPolicies of namespace default"
  [[ -z "$other" ]] || fail "another NetworkPolicy in namespace default may apply to the agent pods: $(tr '\n' ' ' <<<"$other")"
}
state() {
  local pods
  pods="$(kubectl -n kube-system get pods -l app=kindnet -o jsonpath='{range .items[*]}{.metadata.uid}:{.status.containerStatuses[0].restartCount}:{.status.containerStatuses[0].ready}{"\n"}{end}')" \
    || fail "cannot list the kindnet pods"
  [[ -n "$pods" ]] && ! grep -qvE '^[0-9a-f-]+:[0-9]+:true$' <<<"$pods" || fail "kindnet, which enforces the NetworkPolicies, is not running: kubectl -n kube-system get pods -l app=kindnet"
  sort <<<"$pods" | sed 's/:true$//' | paste -sd, -
}
case "${1:-}" in
  state) state ;;
  apply)
    no_running_agents
    kubectl create namespace egress --dry-run=client -o yaml | kubectl apply -f - >/dev/null
    render | kubectl apply -f -
    kubectl -n egress rollout status deployment/egress-proxy --timeout=180s ;;
  check)
    # kubectl diff: 0 = the cluster equals the files, 1 = missing or different, more = error. Anything but 0 refuses.
    rc=0; diff="$(render | kubectl diff -f - 2>&1)" || rc=$?
    if [[ "$rc" != 0 ]]; then
      grep -q 'namespaces "egress" not found' <<<"$diff" && fail "the egress proxy is not installed in this cluster: bash k8s/egress/egress.sh apply"
      { if [[ "$rc" == 1 ]]; then grep -E '^[-+]|^Error' <<<"$diff" || true; else printf '%s\n' "$diff"; fi; } | cut -c1-200 | awk 'NR <= 30 { print "  " $0 }' >&2
      [[ "$rc" == 1 ]] && fail "the egress proxy or its NetworkPolicies are missing or differ from k8s/egress/ (above): bash k8s/egress/egress.sh apply"
      fail "kubectl diff failed (exit $rc, above): the cluster cannot be compared with k8s/egress/"
    fi
    no_other_policy
    kubectl -n egress rollout status deployment/egress-proxy --timeout=30s >/dev/null 2>&1 || fail "the egress proxy is not running: kubectl -n egress get pods"
    proxy="$(kubectl -n egress get service egress-proxy -o jsonpath='{.spec.clusterIP}')"
    dns="$(kubectl -n kube-system get service kube-dns -o jsonpath='{.spec.clusterIP}')"
    api="$(kubectl -n default get service kubernetes -o jsonpath='{.spec.clusterIP}')"
    node="$(kubectl get nodes -o jsonpath='{range .items[*]}{.status.addresses[?(@.type=="InternalIP")].address}{"\n"}{end}')"
    ip='[0-9]+(\.[0-9]+){3}'; closed="1.1.1.1:443 1.1.1.1:53 $dns:53 $api:443"
    [[ "$proxy" =~ ^$ip$ && "$dns" =~ ^$ip$ && "$api" =~ ^$ip$ && -n "$node" ]] || fail "cannot read the service addresses of the cluster"
    while read -r n _; do   # API server and kubelet of every node (the first address: IPv4)
      [[ "$n" =~ ^$ip$ ]] || fail "cannot read the node addresses of the cluster"
      closed+=" $n:6443 $n:10250"
    done <<<"$node"
    filter="$(state)" || exit 1
    echo "EGRESS_STATE=$filter"
    echo "EGRESS_PROXY=http://$proxy:3128"
    echo "EGRESS_CLOSED=$closed"
    echo "EGRESS_LIST_SHA=$(sha < "$DIR/allowlist.txt")" ;;
  denied)
    log="$(kubectl -n egress logs deployment/egress-proxy --since="${2:-2h}")" || fail "cannot read the log of the egress proxy"
    awk -v ip="${3:-}" '$1 == "DENY" && $2 != "not-allowed.invalid:443" && (ip == "" || $3 == "from=" ip) { n[$2 " " $4]++ } END { for (k in n) { print n[k], k; some = 1 } if (!some) print "nothing refused" }' <<<"$log" | sort -rn ;;
  remove)
    no_running_agents
    kubectl delete namespace egress --ignore-not-found
    kubectl -n default delete networkpolicy agent-only-to-egress-proxy --ignore-not-found ;;
  *) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
