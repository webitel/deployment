# Role: topology

Derives variables from the inventory. It installs no packages and changes no host.

Two entry points:

- `tasks/main.yml` (default) — sets the facts: `single_node`, `ha_mode`,
  `nomad_managed`, `pg_major`, dependency addresses (`webitel_pg_host`,
  `webitel_amqp_host`, …), connection strings, `webitel_public_url`, `proxy_env`.
  Run by `playbooks/topology.yml`, which every domain playbook imports first.
- `tasks/validate.yml` — asserts the inventory matches its declared
  `topology_profile`. Runs on `localhost` without SSH. Run by
  `playbooks/validate_topology.yml`, which `preflight.yml` imports.

```yaml
- ansible.builtin.include_role:
    name: topology
    tasks_from: validate
```

## Active datacenter

`tasks/active_datacenter.yml` sets `active_datacenter` and `dcctl_state_present`, once per
run: a value set earlier (by a previous play, or with `-e`) is kept, so the Consul KV is not
read again by every play and the run cannot change sides halfway. `active_datacenter`
replaces `primary_datacenter` for everything that depends on which datacenter serves: the
Patroni standby flag (`patroni_is_standby_dc`), the primary Patroni and HAProxy hosts and
the Grafana flag. `primary_datacenter` is only the initial state of `warm_standby`.

- No `webitel_dcctl` host in the inventory: the KV is not read. `warm_standby` uses
  `primary_datacenter`; every other profile uses the host's own `datacenter`.
- `webitel_dcctl` in `warm_standby` or `stretch`: reads `dcctl/state` and `dcctl/op` from
  Consul KV on port 8500, from the controller. In `warm_standby` it takes the first
  `consul_server` of each datacenter that answers; `stretch` has one Consul for all. The
  key format is in [kv-format.md](https://github.com/webitel/webitel-dcctl/blob/main/docs/kv-format.md).

The play stops, instead of guessing, when:

- a `dcctl/op` is not `SUCCEEDED`, `FAILED` or `ABANDONED` (an operation is running or
  its state is unknown);
- `dcctl/state` differs in `generation` or `active_datacenter` between datacenters;
- a `dcctl/state` is unreadable, or names a datacenter that is not in the inventory;
- the state is not held by a strict majority of the voters (`warm_standby` only). The voters
  are the datacenters, plus one for `webitel_dcctl_arbiter`, which Ansible cannot read; a
  datacenter that does not answer or has no state does not count. Two datacenters therefore
  need both to agree, with or without an arbiter; three need two (four voters with an
  arbiter need three). A minority may be stale after a failover that the other side
  never saw;
- no `dcctl/state` exists and a datacenter's Consul could not be read.

The message points to `webitel-dcctl status`. If you know which datacenter is active, pass it
explicitly:

```sh
ansible-playbook -i <inventory> site.yml -e active_datacenter=<datacenter>
```

`active_datacenter` must come only from `-e`: set in `group_vars` or the inventory it silently skips the
resolution on every run. The override skips the resolution and trusts you. Check `webitel-dcctl status` first: a wrong value
makes the play configure and start the services of a datacenter that is not active.
Under the override `dcctl_state_present` is left undefined; a consumer must not rely on it.

With no `dcctl/state` anywhere, every datacenter read, `dcctl_state_present` is `false`
and `active_datacenter` is the initial one: `primary_datacenter` for `warm_standby`,
`bootstrap_active_datacenter` for `stretch` (which has no `primary_datacenter`; set it
to the datacenter whose Patroni will lead). `bootstrap_active_datacenter` is required only
for `stretch` with `webitel_dcctl`. Once `dcctl init` has written the state, both variables
are ignored.

| Variable | Where | When |
|---|---|---|
| `bootstrap_active_datacenter` | `group_vars/all/main.yml` | `stretch` with `webitel_dcctl`, until `dcctl/state` exists |
| `dcctl_first_install` | `-e` on the command line | first install, when Consul does not exist yet |
| `active_datacenter` | `-e` on the command line | operator override, see above |
| `topology_consul_kv_port` | host (tests only) | Consul HTTP port when it is not 8500; production Consul listens on 8500 |

`dcctl_first_install: true` lets a datacenter whose Consul answers every read with "Connection
refused" count as having no state, so the first run can start before Consul is installed.
Anything else still stops the play, because that Consul may exist: an HTTP error (for example
500, no leader), a timeout, a DNS failure or no route (a firewalled cluster). Once a state exists
the flag changes nothing, so it can stay set while `init` runs; remove it after the first run.

## `vars/main.yml` — deployment profiles

`topology_profiles` defines each deployment profile: datacenter and host bounds, `db`
shape, `dcs_scope`. `tasks/validate.yml` checks against it; `tasks/main.yml` reads
`dcs_scope` from it into `_topology_db_scope`.

## `vars/services.yml` — the service catalog

`webitel_services` lists every service a host may put in `services`, with its systemd
units and, for app services, how Nomad runs them (`type: service` for one active
instance per datacenter, `type: system` for every host). `tasks/validate.yml` rejects
services missing from it; `webitel_service`, `webitel_storage_key` and `nomad` read
units and job settings from it.

## `defaults/main.yml` — the tunables

Cluster-wide service credentials, the service config source (`webitel_config_branch`,
`webitel_config_base_url`), PKI paths, log level and DSN tunables, and the service ports.
Override them in `group_vars/all/main.yml`; do not set the derived facts. For a
dependency deployed outside this playbook, set the matching `external_*` variable
(`external_pg_host`, `external_amqp_url`, `external_consul_host`, …).
