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

`tasks/active_datacenter.yml` sets `active_datacenter` and `dcctl_state_present`.
`active_datacenter` replaces `primary_datacenter` for everything that depends on which
datacenter serves: the Patroni standby flag (`patroni_is_standby_dc`), the primary
Patroni and HAProxy hosts and the Grafana flag. `primary_datacenter` is only the initial
state of `warm_standby`.

- `singlehost`, `multihost`, `failover`: the only datacenter; no read.
- `warm_standby`, `stretch`: reads `dcctl/state` and `dcctl/op` from Consul KV on port
  8500 (the first server of each datacenter that answers; `stretch` has one Consul for
  all) from the controller. The key format is in `docs/kv-format.md` of dcctl.

The play stops, instead of guessing, when:

- a `dcctl/op` is not `SUCCEEDED`, `FAILED` or `ABANDONED` (an operation is running or
  its state is unknown);
- `dcctl/state` differs in `generation` or `active_datacenter` between datacenters;
- a `dcctl/state` is unreadable, or names a datacenter that is not in the inventory;
- no `dcctl/state` exists and a datacenter's Consul could not be read.

With no `dcctl/state` anywhere, every datacenter read, `dcctl_state_present` is `false`
and `active_datacenter` is the initial one: `primary_datacenter` for `warm_standby`,
`bootstrap_active_datacenter` for `stretch` (which has no `primary_datacenter`; set it
to the datacenter whose Patroni will lead). Once `dcctl init` has written the state,
both variables are ignored.

| Variable | Where | When |
|---|---|---|
| `bootstrap_active_datacenter` | `group_vars/all/main.yml` | `stretch`, until `dcctl/state` exists |
| `dcctl_first_install` | `-e` on the command line | first install, when Consul does not exist yet |
| `topology_consul_kv_port` | host | Consul HTTP port when it is not 8500 |

`dcctl_first_install: true` lets the unreachable datacenters count as having no state, so
the first run can start before Consul is installed. It fails the play if a `dcctl/state`
turns up, so remove it after the first run.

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
