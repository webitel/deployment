# Role: webitel_crypto

Installs `webitel-cryptoctl` and puts the same encryption keys on every host of the services
that read them.

## Overview

- Keys: `/var/lib/webitel/crypto/.cipher` and `.search` (`root:webitel-svc`, `0640`, directory
  `0750`).
- The local copy is `inventories/<name>/crypto/cipher` and `search` on the controller
  (git-ignored). Every host gets the keys from it.
- Without a local copy the role takes the keys from a host that has them, or generates them with
  `webitel-cryptoctl keygen` on the first host.
- A key on a host that differs from the local copy stops the run.

Without `.cipher` the encrypted data can not be decrypted; a changed `.search` invalidates every
search token. Keep a copy of `inventories/<name>/crypto/` outside the controller.

## Variables

See `defaults/main.yml`.

## Tags

`webitel_crypto`; the group and the package are also tagged `install`, the keys `configure`.

## Usage

Applied in `playbooks/webitel.yml` before the service plays.

```yaml
- name: Webitel encryption keys
  hosts: webitel_core:webitel_engine:webitel_flow_manager:webitel_storage:webitel_messages
  become: true
  roles:
    - { role: webitel_crypto, tags: [webitel_crypto] }
```
