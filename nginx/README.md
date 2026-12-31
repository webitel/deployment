# NGINX

NGINX has evolved from a web server to a comprehensive platform for app delivery, optimization, and security

## Install

### NGINX
```shell
apt-get install -qqy --no-install-recommends gnupg2 wget lsb-release curl

curl -fsSL https://nginx.org/keys/nginx_signing.key | gpg --batch --yes --dearmor -o /usr/share/keyrings/nginx.gpg
cat > /etc/apt/sources.list.d/nginx.sources <<EOF
Types: deb
URIs: https://nginx.org/packages/debian
Suites: $(lsb_release -sc)
Components: nginx
Signed-By: /usr/share/keyrings/nginx.gpg
EOF

apt update
apt install nginx
mkdir -p /etc/nginx/sites-enabled
rm -f /etc/nginx/conf.d/default.conf
```

### Webitel UI applications

Make sure that you have added the Webitel Debian repository to your system.

```shell
apt install webitel-auth-app webitel-admin-app webitel-agent-workspace-app \
  webitel-supervisor-workspace-app webitel-flow-diagram-app webitel-history-app \
  webitel-audit-app webitel-web-widget-app webitel-crm-app
```

## Configure

### NGINX config file
```shell
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/nginx/nginx.conf -o /etc/nginx/nginx.conf
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/nginx/default -o /etc/nginx/sites-enabled/default
```

### Secure communication

Here you have a several option how to get your Webitel instalation secured by using TLS:
- Self-signed certificates
- `Let's encrypt` with `certbot`
- Custom certificate

For configuring self-signed or your custom certificates please refer to the [config file](nginx.conf).  
Certificate generation process via `Let's encrypt` using `certbot` described [bellow](#lets-encrypt).

### Proxy target hosts

`NGINX` acts not only as a server for static files, but also as a proxy for other services. 
If your Webitel deployment spread over several hosts, you need to configure proxy targets to forward requests to the correct host.
```diff
map $request_method     $api_backend {
     - default "127.0.0.1:8080";
     + default "webitel-api-service"
     
     - POST    "127.0.0.1:10023";
     + POST    "webitel-storage-service-public";
}

server {
    location ~ ^/api/storage/(media|recordings|file|tts)/?(.*/)(stream|download|upload|transcript).* {
        - proxy_pass http://127.0.0.1:10023;
        + proxy_pass http://webitel-storage-service-public;
   }
   
   location ~ ^/any/file(/\d+)?/download(/.*)? {
        - proxy_pass http://127.0.0.1:10023;
        + proxy_pass http://webitel-storage-service-public;
   }
   
   location ~ ^/any/file/(.*) {
        - proxy_pass http://127.0.0.1:10023;
        + proxy_pass http://webitel-storage-service-public;
   }
   
   location ~ ^/api(/|$) {
        - proxy_pass http://127.0.0.1:8080;
        + proxy_pass http://webitel-api-service;
   }
   
   location ~ ^/chat(/?)(.*) {
        - proxy_pass http://127.0.0.1:10031;
        + proxy_pass http://webitel-messages-bot-service;
   }

    location ~ ^(/appointments/.*) {
        - proxy_pass http://127.0.0.1:10022;
        + proxy_pass http://webitel-engine-service-websocket;
    }

    location ~ ^(/endpoint/oauth2/.*) {
        - proxy_pass http://127.0.0.1:10022;
        + proxy_pass http://webitel-engine-service-websocket;
    }

    location ~ ^/ws(/?)(.*) {
        - proxy_pass http://127.0.0.1:10022;
        + proxy_pass http://webitel-engine-service;
   }

    location ~ ^/sip(/?) {
        - proxy_pass http://127.0.0.1:5070;
        + proxy_pass http://opensips-websocket-socket;
   }

    location /webitel.portal. {
        - grpc_pass grpc://127.0.0.1:10028;
        + grpc_pass grpc://webitel-portal-service;
    }

   location ~ ^/grafana(/|$) {
        - proxy_pass http://127.0.0.1:3000;
        + proxy_pass http://grafana-server-service;
   }
}
```

### Client address

The config passes the address of the connected client as `X-Forwarded-For` and `X-Real-IP` and drops
the `X-Forwarded-For` the client sent. If a load balancer or another proxy stands in front of NGINX,
take the client address from it with the [realip](https://nginx.org/en/docs/http/ngx_http_realip_module.html)
module, so that `$remote_addr` is the client and not the balancer:
```nginx
set_real_ip_from 10.0.0.10;      # the balancer address
real_ip_header   X-Forwarded-For;
```

### SIP over WebSocket rate limit

`/sip` limits new WebSocket connections per client address: 60 a minute with a burst of 120, the rest get `429`.
Only the handshake is counted, so open sessions are not affected and nobody is banned for a period of time.
It stops reconnect floods and password guessing that opens a new connection for every attempt; guessing inside
one connection is stopped by the auth-failure lockout in [OpenSIPS](../opensips/README.md).

The limit is per address, so an office behind one NAT shares it. Raise `rate` and `burst` of the `sipwsbyaddr`
zone if more than 120 agents behind one address connect at the same moment. Behind a load balancer or a CDN
set up the client address first (see above), otherwise all clients share one limit.

## Run
```shell
systemctl enable --now nginx
systemctl restart nginx
```

## Addons

### Let's encrypt

- Install a `Let's encrypt` client:
    ```shell
    sudo apt-get install python3-certbot-nginx
    ```

- Run `certbot` to generate a TLS certificate for your domain:
    ```shell
    certbot --nginx
    ```

### Grafana

- Add `Grafana` stable repositories and install `Grafana OSS` server package:
    ```shell
    sudo mkdir -p /etc/apt/keyrings/
    wget -q -O - https://apt.grafana.com/gpg.key | gpg --dearmor | sudo tee /etc/apt/keyrings/grafana.gpg > /dev/null
    echo "deb [signed-by=/etc/apt/keyrings/grafana.gpg] https://apt.grafana.com stable main" | sudo tee -a /etc/apt/sources.list.d/grafana.list
    
    sudo apt-get update
    sudo apt-get install grafana
    ```

- Set the `/grafana/` root url, bind to the loopback address, disable the metrics endpoint
  and hide the version from unauthenticated users:
    ```shell
    sudo sed -i -E \
      -e "s|^[;#[:space:]]*root_url[[:space:]]*=.*$|root_url = %(protocol)s://%(domain)s:%(http_port)s/grafana/|" \
      -e "/^\[server\]/,/^\[/ s|^[;#[:space:]]*http_addr[[:space:]]*=.*$|http_addr = 127.0.0.1|" \
      -e "/^\[metrics\]/,/^\[/ s|^[;#[:space:]]*enabled[[:space:]]*=.*$|enabled = false|" \
      -e "/^\[auth\.anonymous\]/,/^\[/ s|^[;#[:space:]]*hide_version[[:space:]]*=.*$|hide_version = true|" \
      /etc/grafana/grafana.ini
    ```

- Set a random secret key before the first start. Every `Grafana` host that uses the same
  database needs the same key:
    ```shell
    GRAFANA_SECRET_KEY=$(openssl rand -hex 32)
    sudo sed -i -E -f - /etc/grafana/grafana.ini <<EOF
    /^\[security\]/,/^\[/ s|^[;#[:space:]]*secret_key[[:space:]]*=.*$|secret_key = ${GRAFANA_SECRET_KEY}|
    /^\[secrets_manager\.encryption\.secret_key\.v1\]/,/^\[/ s|^[;#[:space:]]*secret_key[[:space:]]*=.*$|secret_key = ${GRAFANA_SECRET_KEY}|
    EOF
    unset GRAFANA_SECRET_KEY
    ```

- Set the `Grafana` admin password in the `[security]` section before the first start:
    ```ini
    [security]
    admin_password = <password>
    ```
    On a running instance:
    ```shell
    read -rsp 'Grafana admin password: ' GRAFANA_PASS; echo
    echo "${GRAFANA_PASS}" | sudo grafana-cli admin reset-admin-password --password-from-stdin
    unset GRAFANA_PASS
    ```
