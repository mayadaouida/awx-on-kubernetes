#!/usr/bin/env bash
# Publish AWX on ports 80 and 443 of this host through an Nginx container.
set -euo pipefail

HOST_IP=192.168.56.40
NODE_PORT=30080
WORK_DIR="$HOME/awx-proxy"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

mkdir -p "$WORK_DIR/certs" "$WORK_DIR/conf"

if [ ! -f "$WORK_DIR/certs/awx.key" ]; then
  openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
    -subj "/CN=$HOST_IP" -addext "subjectAltName=IP:$HOST_IP" \
    -keyout "$WORK_DIR/certs/awx.key" -out "$WORK_DIR/certs/awx.crt" 2>/dev/null
  chmod 600 "$WORK_DIR/certs/awx.key"
fi

upstream="$(minikube -p awx ip):$NODE_PORT"
sed "s#AWX_UPSTREAM#$upstream#" "$REPO_DIR/proxy/awx.conf.template" > "$WORK_DIR/conf/default.conf"

docker rm -f awx-proxy >/dev/null 2>&1 || true
docker run -d --name awx-proxy --restart unless-stopped \
  --network awx -p 80:80 -p 443:443 \
  -v "$WORK_DIR/conf/default.conf:/etc/nginx/conf.d/default.conf:ro" \
  -v "$WORK_DIR/certs:/etc/nginx/certs:ro" \
  nginx:alpine >/dev/null

sleep 3
echo "HTTP  API: $(curl -s -o /dev/null -w '%{http_code}' "http://$HOST_IP/api/v2/ping/")"
echo "HTTPS API: $(curl -sk -o /dev/null -w '%{http_code}' "https://$HOST_IP/api/v2/ping/")"
echo "Web UI:    http://$HOST_IP"
