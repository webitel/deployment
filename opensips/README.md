# OpenSIPS

OpenSIPS is a GPL implementation of a multi-functionality SIP Server that targets to deliver a high-level 
technical solution (performance, security and quality).

## Install
```shell
apt-get install -qqy --no-install-recommends curl lsb-release

curl https://apt.opensips.org/opensips-org.gpg -o /usr/share/keyrings/opensips-org.gpg
echo "deb [signed-by=/usr/share/keyrings/opensips-org.gpg] https://apt.opensips.org `lsb_release -sc` 3.6-releases" > /etc/apt/sources.list.d/opensips.list

apt update
apt install opensips opensips-http-modules opensips-postgres-module \
  opensips-presence-modules opensips-rabbitmq-modules opensips-wss-module \
  opensips-tls-module opensips-tlsmgm-module opensips-xmlrpc-module \
  opensips-auth-modules opensips-tls-wolfssl-module opensips-json-module
```

## Configure

### Download the config file
```shell
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/main/opensips/opensips.cfg \
  -o /etc/opensips/opensips.cfg
```

### Database
Set the password of the `opensips_proxy` database user
(see [PostgreSQL → OpenSIPS user](../postgresql/README.md#opensips-user)) in the `db_urls` DSN:
```shell
read -rsp 'PostgreSQL password for opensips_proxy: ' PG_PASS; echo
export PG_PASS
sudo --preserve-env=PG_PASS perl -pi -e 's#(postgres://opensips_proxy:)[^@]*@#${1}$ENV{PG_PASS}@#' /etc/opensips/opensips.cfg
unset PG_PASS
```

## Run
```shell
systemctl enable opensips
systemctl restart opensips
```


## Addons

### Fail2Ban

To make opensips work with `fail2ban`, you will have to send the logs to a different file than `/var/log/syslog`.

- Change the `syslog_facility`:
    ```diff
    - syslog_facility=LOG_LOCAL0
    + syslog_facility=LOG_LOCAL7
    ```

- Match the loglevel with a new log file, create `/etc/rsyslog.d/10-opensips.conf`
  (`& stop` keeps OpenSIPS lines out of `/var/log/syslog`):
    ```shell
    local7.* /var/log/opensips.log
    & stop
    ```

- Install `fail2ban`.
    ```shell
    apt-get install fail2ban
    ```

- Add the new jail for `fail2ban` to `/etc/fail2ban/jail.conf`:
    ```
    [opensips]
    enabled  = true
    filter   = opensips
    action   = iptables-allports[name=opensips, protocol=all]
    logpath  = /var/log/opensips.log
    maxretry = 5
    bantime = 3600
    ```

- Create a new `fail2ban` filter in `/etc/fail2ban/filter.d/opensips.conf`:
    ```shell
    # Fail2Ban configuration file
    #
    #
    # $Revision: 250 $
    #

    [INCLUDES]

    # Read common prefixes. If any customizations available -- read them from
    # common.local
    #before = common.conf


    [Definition]

    #_daemon = opensips

    # Option:  failregex
    # Notes.:  regex to match the password failures messages in the logfile. The
    #          host must be matched by a group named "host". The tag "<HOST>" can
    #          be used for standard IP/hostname matching and is only an alias for
    #          (?:::f{4,6}:)?(?P<host>\S+)
    # Values:  TEXT
    #

    # The client chooses the User-Agent ($ua) and the From user, so a line can hold
    # several "from <address>". The real source ($si) is always the first one,
    # right after a token without spaces; never match greedily up to it.
    failregex = Auth error for \S+ from <HOST> \(

    # Option:  ignoreregex
    # Notes.:  regex to ignore. If this regex matches, the line is ignored.
    # Values:  TEXT
    #
    ignoreregex =
    ```

- Configure `logrotate` target in `/etc/logrotate.d/opensips`:
    ```
    /var/log/opensips.log {
        rotate 5
        daily
        compress
        copytruncate
        sharedscripts
        missingok
        notifempty
        postrotate
            /bin/kill -HUP `pgrep syslogd 2>/dev/null` 2>/dev/null || true
        endscript
    }
    ```
  
- Restart to apply configuration:
    ```shell
    touch /var/log/opensips.log
    systemctl restart rsyslog
    systemctl restart logrotate
    systemctl enable fail2ban
    systemctl restart fail2ban
    ```
    