#!/usr/bin/env bash
set -euo pipefail
web_port=$1
backend_port=$2
origin_host=$3
tls_cert=$4
tls_key=$5

cat <<EOF
server {
    listen $web_port ssl;
    server_name $origin_host;
    ssl_certificate "$tls_cert";
    ssl_certificate_key "$tls_key";
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 20m;
    location / {
        proxy_pass http://127.0.0.1:$backend_port;
        proxy_http_version 1.1;
        proxy_set_header Host \$http_host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 300s;
    }
}
EOF
