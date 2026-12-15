# Webitel

## Install

**Access key and Secret key** are required to access Webitel install packages.
```shell
sudo -s
apt-get update
apt-get install -qqy --no-install-recommends gnupg wget lsb-release apt-transport-s3

read -rp 'Access key: ' S3_ACCESS_KEY
read -rsp 'Secret key: ' S3_SECRET_KEY; echo
install -m 600 /dev/null /etc/apt/s3auth.conf
cat > /etc/apt/s3auth.conf <<EOF
AccessKeyId = ${S3_ACCESS_KEY}
SecretAccessKey = ${S3_SECRET_KEY}
Region = eu-central-1
EOF
unset S3_ACCESS_KEY S3_SECRET_KEY

wget -qO- https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/ansible/roles/base/files/webitel-apt-repo.gpg.pub \
  | gpg --dearmor -o /usr/share/keyrings/webitel-apt-repo.gpg
echo "deb [signed-by=/usr/share/keyrings/webitel-apt-repo.gpg] s3://webitel-apt-repo `lsb_release -sc` 26.10-releases main" > /etc/apt/sources.list.d/webitel.list

apt-get update
```

## Configure

### Linux
```shell
sudo tee /etc/sysctl.conf <<EOF
net.ipv6.conf.all.disable_ipv6 = 1
net.ipv6.conf.default.disable_ipv6 = 1
net.ipv6.conf.lo.disable_ipv6 = 1
fs.file-max = 1000000
vm.max_map_count=262144
net.ipv4.tcp_rmem = 4096 87380 8388608
net.ipv4.tcp_fin_timeout = 30
net.ipv4.tcp_keepalive_time = 30
net.ipv4.tcp_tw_reuse = 1
net.ipv4.tcp_syncookies = 1
EOF

sysctl -p
```

### Encryption keys

Every node with Webitel services needs the same keys.

```shell
apt install webitel-cryptoctl
addgroup --system webitel-svc
install -d -m 0750 -o root -g webitel-svc /var/lib/webitel/crypto
```

On the first node:

```shell
(umask 077
 webitel-cryptoctl keygen > /var/lib/webitel/crypto/.cipher
 webitel-cryptoctl keygen > /var/lib/webitel/crypto/.search)
chown root:webitel-svc /var/lib/webitel/crypto/.cipher /var/lib/webitel/crypto/.search
chmod 0640 /var/lib/webitel/crypto/.cipher /var/lib/webitel/crypto/.search
```

Copy `.cipher` and `.search` with the same owner and mode to the other nodes.

### Core services

Each package installs the `webitel-<name>` unit and its parameters in `/etc/default/webitel-<name>`.
Set the parameters before `systemctl enable`.

```shell
apt install webitel-core

systemctl enable --now webitel-app webitel-uac webitel-api
```

### Storage service
```shell
apt install webitel-storage

systemctl enable --now webitel-storage
```

Engine and FlowManager read the storage key `/opt/storage/key.pem`. Copy it with the same owner and mode to
the Engine and FlowManager nodes that do not run storage.

### Engine service
```shell
apt install webitel-engine

systemctl enable --now webitel-engine
```

### FlowManager service
```shell
apt install webitel-flow-manager

systemctl enable --now webitel-flow-manager
```

### Messages service
```shell
apt install webitel-messages

systemctl enable --now webitel-messages-bot webitel-messages-srv
```

### CallCenter service
```shell
apt install webitel-call-center

systemctl enable --now webitel-call-center
```

### Cases service
```shell
apt install webitel-cases

systemctl enable --now webitel-cases
```

### Logger service
```shell
apt install webitel-logger

systemctl enable --now webitel-logger
```

## Addons

### Logrotate

Edit file `/etc/logrotate.d/rsyslog`:
```shell
/var/log/syslog
{
        rotate 7
        daily
        size=2048M
        missingok
        notifempty
        delaycompress
        compress
        postrotate
                /usr/lib/rsyslog/rsyslog-rotate
        endscript
}

/var/log/mail.info
/var/log/mail.warn
/var/log/mail.err
/var/log/mail.log
/var/log/daemon.log
/var/log/kern.log
/var/log/auth.log
/var/log/user.log
/var/log/lpr.log
/var/log/cron.log
/var/log/debug
/var/log/messages
{
        rotate 4
        size=1024M
        daily
        missingok
        notifempty
        compress
        delaycompress
        sharedscripts
        postrotate
                /usr/lib/rsyslog/rsyslog-rotate
        endscript
}
```







