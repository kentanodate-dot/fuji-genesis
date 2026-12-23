#!/bin/bash
# 富士創世記の博物館を https://museum.128.22.162.32.sslip.io で公開する（Caddy に入口を 1 つ足すだけ。ほかの入口は変えない）
# 実行: sudo bash ~/ops/caddy_add_museum.sh
set -euo pipefail
F=/etc/caddy/Caddyfile
if grep -q "museum.128.22.162.32.sslip.io" "$F"; then echo "すでに追加済み"; exit 0; fi
cp "$F" "$F.before-museum-$(date +%Y%m%d-%H%M%S)"
cat >> "$F" <<'CADDY'

http://museum.128.22.162.32.sslip.io {
    bind 128.22.162.32
    redir https://museum.128.22.162.32.sslip.io{uri} permanent
}

museum.128.22.162.32.sslip.io {
    bind 128.22.162.32
    header {
        Strict-Transport-Security "max-age=31536000"
        X-Content-Type-Options "nosniff"
        -Server
    }
    @notget not method GET HEAD
    respond @notget 405
    request_body {
        max_size 1KB
    }
    reverse_proxy 127.0.0.1:8841
}
CADDY
if caddy validate --config "$F" --adapter caddyfile; then
    systemctl reload caddy && echo "完了: https://museum.128.22.162.32.sslip.io"
else
    echo "設定に誤り。元に戻します"; cp "$(ls -t $F.before-museum-* | head -1)" "$F"; exit 1
fi
