#!/usr/bin/env bash
# Deploy the AWX Operator with "make deploy", then the awx-demo instance.
set -euo pipefail

NAMESPACE=ansible-awx
OPERATOR_VERSION=2.19.1
OPERATOR_DIR="$HOME/awx-operator"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

context="$(kubectl config current-context)"
if [ "$context" != "awx" ]; then
  echo "STOP: kubectl points to '$context', not to the 'awx' cluster."
  exit 1
fi

echo "=== 1. Base tools"
if ! command -v make >/dev/null || ! command -v ansible >/dev/null; then
  sudo apt-get update -q
  sudo apt-get install -y -q git make curl ansible-core
fi

echo "=== 2. Cluster"
kubectl wait --for=condition=Ready node --all --timeout=5m
kubectl get nodes
kubectl get storageclass

# An earlier trial instance may exist in the "awx" namespace. Two AWX stacks do
# not fit in memory, so it is scaled down. Its data is kept.
if kubectl get namespace awx >/dev/null 2>&1; then
  echo "=== Scale down the trial instance in namespace awx (data is kept)"
  kubectl -n awx scale deployment/awx-operator-controller-manager --replicas=0 || true
  kubectl -n awx wait --for=delete pod -l control-plane=controller-manager --timeout=3m || true
  kubectl -n awx scale deployment --all --replicas=0
  kubectl -n awx scale statefulset --all --replicas=0
fi

echo "=== 3. AWX Operator $OPERATOR_VERSION"
for attempt in 1 2 3 4 5; do
  [ -d "$OPERATOR_DIR/.git" ] && break
  git clone --depth 1 --branch "$OPERATOR_VERSION" \
    https://github.com/ansible/awx-operator.git "$OPERATOR_DIR" && break
  echo "Clone failed (attempt $attempt), retrying"
  sleep 10
done
cd "$OPERATOR_DIR"
git describe --tags

# gcr.io no longer serves this image. The same version is published on quay.io.
sed -i 's#gcr.io/kubebuilder/kube-rbac-proxy#quay.io/brancz/kube-rbac-proxy#' \
  config/default/manager_auth_proxy_patch.yaml

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
kubectl config set-context --current --namespace="$NAMESPACE"
make deploy NAMESPACE="$NAMESPACE" VERSION="$OPERATOR_VERSION"
kubectl -n "$NAMESPACE" rollout status deployment/awx-operator-controller-manager --timeout=15m

echo "=== 4. AWX instance"
kubectl apply -f "$REPO_DIR/awx-demo.yml"

echo "=== 5. Wait for all pods. This can take 10 to 20 minutes"
for deployment in awx-demo-web awx-demo-task; do
  for _ in $(seq 1 90); do
    kubectl -n "$NAMESPACE" get deployment "$deployment" >/dev/null 2>&1 && break
    sleep 10
  done
  kubectl -n "$NAMESPACE" wait --for=condition=Available \
    "deployment/$deployment" --timeout=40m
done

kubectl -n "$NAMESPACE" get pods
echo "DONE: AWX is running in $NAMESPACE"
