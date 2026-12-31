# FreeSWITCH v1.11.5

## Install

Add the Webitel APT repository as described in [Webitel: Install](../webitel/README.md#install).

```shell
apt-get update
apt-get install -qqy --no-install-recommends librabbitmq4 \
  freeswitch freeswitch-mod-av freeswitch-mod-opus freeswitch-mod-sndfile \
  freeswitch-mod-shout freeswitch-mod-sofia freeswitch-mod-dialplan-xml \
  freeswitch-mod-valet-parking freeswitch-mod-conference freeswitch-mod-opusfile \
  freeswitch-mod-console freeswitch-mod-event-socket \
  freeswitch-mod-commands freeswitch-mod-db freeswitch-mod-dptools \
  freeswitch-mod-expr freeswitch-mod-hash freeswitch-mod-spandsp \
  freeswitch-mod-png freeswitch-mod-native-file \
  freeswitch-mod-local-stream freeswitch-mod-tone-stream \
  freeswitch-mod-http-cache freeswitch-music-default \
  freeswitch-mod-json-cdr freeswitch-mod-logfile freeswitch-systemd \
  freeswitch-mod-say-en freeswitch-mod-say-ru \
  freeswitch-mod-amd freeswitch-mod-amqp freeswitch-mod-grpc freeswitch-mod-google-transcribe

mkdir /var/cache/freeswitch && chmod -R 777 /var/cache/freeswitch
```
	
## Configure

### Config files

Change IP in the `vars.xml`
```shell
cd /etc/freeswitch
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/freeswitch/mime.types -o mime.types
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/freeswitch/configuration.xml -o configuration.xml
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/freeswitch/freeswitch.xml -o freeswitch.xml
curl https://raw.githubusercontent.com/webitel/deployment/refs/heads/v26.10/freeswitch/vars.xml -o vars.xml
```

## Run
```shell
systemctl enable freeswitch
systemctl start freeswitch
```

## Addons

### Google Text-to-Speech

Add to /usr/lib/systemd/system/freeswitch.service:
```
Environment="GOOGLE_APPLICATION_CREDENTIALS=/opt/webitel/google_credentials.json"
```
	