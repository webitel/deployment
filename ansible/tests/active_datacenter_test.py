#!/usr/bin/env python3
"""Runs the topology role's active datacenter resolution against fake Consul servers.

Each scenario lists, per datacenter, what its Consul answers for dcctl/state and
dcctl/op: (status, body), or None for a Consul that is down.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSIBLE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def state(gen, active, **extra):
    return (200, {"generation": gen, "revision": 0, "active_datacenter": active, **extra})


def op(value):
    return (200, {"state": value} if value else {})


MISSING = (404, None)
NO_LEADER = (500, "No cluster leader")
OK_OP = op("SUCCEEDED")


def kv(state_answer=MISSING, op_answer=MISSING):
    return {"state": state_answer, "op": op_answer}


DOWN = None

# name, profile, datacenters, extra vars, consul answers, expected rc, expected
# message fragment (rc 2) or active datacenter (rc 0), expected dcctl_state_present.
SCENARIOS = [
    # warm_standby, two datacenters: both must agree (a majority of 2)
    ("warm-state-on-both", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_b"), OK_OP), "dc_b": kv(state(8, "dc_b"), OK_OP)}, 0, "dc_b", True),
    ("warm-state-ignores-primary", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(2, "dc_b", revision=3, needs_recovery=["dc_a"], extra_field=1)), "dc_b": kv(state(2, "dc_b", revision=2))},
     0, "dc_b", True),
    ("warm-state-on-one-other-down", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": DOWN, "dc_b": kv(state(8, "dc_b"), OK_OP)}, 2, "held by 1 of 2 voters, which is not a majority", None),
    ("warm-state-on-one-missing-on-other", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_b")), "dc_b": kv()}, 2, "held by 1 of 2 voters", None),
    ("warm-minority-message-offers-override", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": DOWN, "dc_b": kv(state(8, "dc_b"))}, 2, "-e active_datacenter=<datacenter>", None),
    ("warm-minority-message-shows-port", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": DOWN, "dc_b": kv(state(8, "dc_b"))}, 2, "(status -1)", None),
    ("warm-no-state-first-bootstrap", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(), "dc_b": kv()}, 0, "dc_a", False),
    ("warm-no-state-one-down", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(), "dc_b": DOWN}, 2, "Consul KV could not be read in: dc_b", None),
    ("warm-no-state-no-leader", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(), "dc_b": {"state": NO_LEADER, "op": NO_LEADER}}, 2, "Consul KV could not be read in: dc_b", None),
    ("warm-no-state-all-down-first-install", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "dcctl_first_install": True},
     {"dc_a": DOWN, "dc_b": DOWN}, 0, "dc_a", False),
    ("warm-first-install-no-leader-is-not-down", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "dcctl_first_install": True},
     {"dc_a": kv(), "dc_b": {"state": NO_LEADER, "op": NO_LEADER}}, 2, "Consul may exist in: dc_b", None),
    ("warm-first-install-reset-is-not-refused", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "dcctl_first_install": True},
     {"dc_a": kv(), "dc_b": {"_reset": True}}, 2, "Consul may exist in: dc_b", None),
    ("warm-all-down-no-flag", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": DOWN, "dc_b": DOWN}, 2, "Consul KV could not be read in: dc_a", None),
    ("warm-first-install-ignored-when-state-on-majority", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "dcctl_first_install": True},
     {"dc_a": kv(state(1, "dc_b")), "dc_b": kv(state(1, "dc_b"))}, 0, "dc_b", True),
    ("warm-first-install-state-on-minority", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "dcctl_first_install": True},
     {"dc_a": kv(state(1, "dc_a")), "dc_b": DOWN}, 2, "not a majority", None),
    ("warm-generation-differs", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(7, "dc_a")), "dc_b": kv(state(8, "dc_b"))}, 2, "dcctl/state differs between datacenters", None),
    ("warm-active-differs-same-generation", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_a")), "dc_b": kv(state(8, "dc_b"))}, 2, "dcctl/state differs between datacenters", None),
    ("warm-op-running", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_b"), op("RUNNING")), "dc_b": kv(state(8, "dc_b"), OK_OP)}, 2, "dcctl/op in dc_a has state 'RUNNING'", None),
    ("warm-op-interrupted-on-no-state", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(MISSING, op("INTERRUPTED")), "dc_b": kv()}, 2, "has state 'INTERRUPTED'", None),
    ("warm-op-unknown-state", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_a"), op("PAUSED")), "dc_b": kv(state(8, "dc_a"))}, 2, "has state 'PAUSED'", None),
    ("warm-op-without-state-field", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_a"), op(None)), "dc_b": kv(state(8, "dc_a"))}, 2, "has state None", None),
    ("warm-op-finished", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_a"), op("ABANDONED")), "dc_b": kv(state(8, "dc_a"), op("FAILED"))}, 0, "dc_a", True),
    ("warm-state-unknown-datacenter", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(8, "dc_x")), "dc_b": kv(state(8, "dc_x"))}, 2, "'dc_x', which is not in the inventory", None),
    ("warm-state-not-json", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv((200, "oops")), "dc_b": kv()}, 2, "dcctl/state in dc_a is not valid JSON", None),
    ("warm-state-without-generation", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv((200, {"active_datacenter": "dc_a"})), "dc_b": kv()}, 2, "has no integer generation", None),
    ("warm-state-without-active", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv((200, {"generation": 1})), "dc_b": kv()}, 2, "has no active_datacenter", None),
    ("warm-primary-not-in-inventory", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_x"},
     {"dc_a": kv(), "dc_b": kv()}, 2, "initial active datacenter 'dc_x' is not in the inventory", None),
    # warm_standby with an arbiter: three voters, and Ansible cannot read the arbiter
    ("warm-arbiter-both-agree", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_arbiter": True},
     {"dc_a": kv(state(8, "dc_b")), "dc_b": kv(state(8, "dc_b"))}, 0, "dc_b", True),
    ("warm-arbiter-stale-generation-on-reachable-side", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "_arbiter": True},
     {"dc_a": kv(state(7, "dc_a")), "dc_b": DOWN}, 2, "held by 1 of 3 voters", None),
    ("warm-arbiter-differing-generation", "warm_standby", ["dc_a", "dc_b"],
     {"primary_datacenter": "dc_a", "_arbiter": True},
     {"dc_a": kv(state(7, "dc_a")), "dc_b": kv(state(8, "dc_b"))}, 2, "dcctl/state differs between datacenters", None),
    ("warm-arbiter-no-state-bootstrap", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_arbiter": True},
     {"dc_a": kv(), "dc_b": kv()}, 0, "dc_a", False),
    ("warm-arbiter-3dcs-two-agree-one-down", "warm_standby", ["dc_a", "dc_b", "dc_c"],
     {"primary_datacenter": "dc_a", "_arbiter": True},
     {"dc_a": kv(state(3, "dc_c")), "dc_b": kv(state(3, "dc_c")), "dc_c": DOWN}, 2, "held by 2 of 4 voters", None),
    ("warm-arbiter-3dcs-all-agree", "warm_standby", ["dc_a", "dc_b", "dc_c"],
     {"primary_datacenter": "dc_a", "_arbiter": True},
     {"dc_a": kv(state(3, "dc_c")), "dc_b": kv(state(3, "dc_c")), "dc_c": kv(state(3, "dc_c"))}, 0, "dc_c", True),
    ("warm-three-dcs", "warm_standby", ["dc_a", "dc_b", "dc_c"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(3, "dc_c")), "dc_b": kv(state(3, "dc_c")), "dc_c": DOWN}, 0, "dc_c", True),
    ("warm-three-dcs-one-reachable", "warm_standby", ["dc_a", "dc_b", "dc_c"], {"primary_datacenter": "dc_a"},
     {"dc_a": kv(state(3, "dc_c")), "dc_b": DOWN, "dc_c": DOWN}, 2, "held by 1 of 3 voters", None),
    # several consul_server hosts per datacenter
    ("warm-first-server-down", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_first_down": True},
     {"dc_a": kv(state(8, "dc_b")), "dc_b": kv(state(8, "dc_b"))}, 0, "dc_b", True),
    ("warm-all-servers-of-a-dc-down", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_first_down": True},
     {"dc_a": kv(state(8, "dc_b")), "dc_b": DOWN}, 2, "held by 1 of 2 voters", None),
    # without webitel_dcctl the KV is not read
    ("warm-no-dcctl-uses-primary", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_no_dcctl": True},
     {"dc_a": DOWN, "dc_b": kv(state(8, "dc_b"))}, 0, "dc_a", False),
    ("stretch-no-dcctl-uses-own-datacenter", "stretch", ["dc1", "dc2", "dc3"], {"datacenter": "dc2", "_no_dcctl": True},
     {"global": DOWN}, 0, "dc2", False),
    ("failover-uses-own-datacenter", "failover", ["dc1"], {"datacenter": "dc1"},
     {"dc1": DOWN}, 0, "dc1", False),
    # explicit override
    ("override-skips-resolution", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_active": "dc_b"},
     {"dc_a": DOWN, "dc_b": DOWN}, 0, "dc_b", None),
    ("override-numeric-datacenter", "warm_standby", ["1", "2"], {"primary_datacenter": "1", "_active": "2"},
     {"1": DOWN, "2": DOWN}, 0, 2, None),
    ("override-unknown-datacenter", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a", "_active": "dc_x"},
     {"dc_a": DOWN, "dc_b": DOWN}, 2, "'dc_x' is not a datacenter of the inventory", None),
    # stretch: one global Consul
    ("stretch-state", "stretch", ["dc1", "dc2", "dc3"], {},
     {"global": kv(state(4, "dc2"), OK_OP)}, 0, "dc2", True),
    ("stretch-no-state-no-bootstrap-dc", "stretch", ["dc1", "dc2", "dc3"], {},
     {"global": kv()}, 2, "Set bootstrap_active_datacenter", None),
    ("stretch-no-state-bootstrap-dc", "stretch", ["dc1", "dc2", "dc3"], {"bootstrap_active_datacenter": "dc3"},
     {"global": kv()}, 0, "dc3", False),
    ("stretch-bootstrap-dc-unknown", "stretch", ["dc1", "dc2", "dc3"], {"bootstrap_active_datacenter": "dc9"},
     {"global": kv()}, 2, "'dc9' is not in the inventory", None),
    ("stretch-bootstrap-dc-ignored-when-state", "stretch", ["dc1", "dc2", "dc3"], {"bootstrap_active_datacenter": "dc3"},
     {"global": kv(state(4, "dc1"))}, 0, "dc1", True),
    ("stretch-consul-down", "stretch", ["dc1", "dc2", "dc3"], {"bootstrap_active_datacenter": "dc1"},
     {"global": DOWN}, 2, "Consul KV could not be read in: global", None),
    ("stretch-consul-down-first-install", "stretch", ["dc1", "dc2", "dc3"],
     {"bootstrap_active_datacenter": "dc1", "dcctl_first_install": True},
     {"global": DOWN}, 0, "dc1", False),
    ("stretch-op-running", "stretch", ["dc1", "dc2", "dc3"], {},
     {"global": kv(state(4, "dc2"), op("RUNNING"))}, 2, "dcctl/op in global has state 'RUNNING'", None),
]


class Consul(BaseHTTPRequestHandler):
    answers = {}

    def do_GET(self):
        if self.answers.get("_reset"):
            self.request.close()
            return
        key = self.path.split("?")[0].rsplit("/", 1)[-1]
        status, body = self.answers.get(key, (404, None))
        data = b"" if body is None else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def serve(answers):
    handler = type("Handler", (Consul,), {"answers": answers})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def closed_port():
    """A loopback port nobody listens on."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Consul)
    port = server.server_address[1]
    server.server_close()
    return port


def inventory(profile, dcs, extra, ports):
    """Inventory with a Consul server per datacenter; ports maps a scope to its Consul port.

    Options in extra: _arbiter adds an arbiter host outside the datacenters,
    _first_down puts a second Consul server per datacenter whose first one is
    down, _no_dcctl leaves out the webitel_dcctl hosts.
    """
    extra = dict(extra)
    arbiter = extra.pop("_arbiter", False)
    first_down = extra.pop("_first_down", False)
    no_dcctl = extra.pop("_no_dcctl", False)
    extra.pop("_active", None)
    hosts = {}
    children = {}
    consul = []
    dcctl = []
    for i, dc in enumerate(dcs):
        names = []
        if first_down:
            hosts["d%d" % i] = {"datacenter": dc, "topology_consul_kv_port": closed_port(),
                                "ansible_default_ipv4": {"address": "127.0.0.1"}}
            names.append("d%d" % i)
        port = ports["global"] if profile == "stretch" else ports[dc]
        hosts["h%d" % i] = {"datacenter": dc, "topology_consul_kv_port": port,
                            "ansible_default_ipv4": {"address": "127.0.0.1"}}
        names.append("h%d" % i)
        children[dc] = {"hosts": {n: {} for n in names}}
        consul += names
        dcctl.append("h%d" % i)
    children["consul_server"] = {"hosts": {h: {} for h in consul}}
    if not no_dcctl:
        children["webitel_dcctl"] = {"hosts": {h: {} for h in dcctl}}
    if arbiter:
        hosts["arb"] = {}
        children["webitel_dcctl_arbiter"] = {"hosts": {"arb": {}}}
    return {"all": {"vars": {"topology_profile": profile, "dns_upstream_servers": ["10.0.0.1"], **extra},
                    "hosts": hosts, "children": children}}


ENV = dict(os.environ, ANSIBLE_CACHE_PLUGIN="memory")


def start(consuls):
    servers = []
    ports = {}
    for scope, answers in consuls.items():
        if answers is None:
            ports[scope] = closed_port()
        else:
            servers.append(serve(answers))
            ports[scope] = servers[-1].server_address[1]
    return servers, ports


def run(name, profile, dcs, extra, consuls, rc_want, want, present_want, tmp):
    servers, ports = start(consuls)
    inv = os.path.join(tmp, name + ".yml")
    out = os.path.join(tmp, name + ".json")
    with open(inv, "w") as f:
        json.dump(inventory(profile, dcs, extra, ports), f)
    args = ["ansible-playbook", "-i", inv, "-e", "out_file=" + out]
    if "_active" in extra:
        value = int(extra["_active"]) if extra["_active"].isdigit() else extra["_active"]
        args += ["-e", json.dumps({"active_datacenter": value})]
    proc = subprocess.run(args + ["tests/active-datacenter.yml"], cwd=ANSIBLE_DIR, env=ENV,
                          capture_output=True, text=True, check=False)
    for server in servers:
        server.shutdown()
    output = proc.stdout + proc.stderr
    if rc_want == 0:
        if proc.returncode != 0:
            return "rc=%d, expected 0\n%s" % (proc.returncode, output[-1500:])
        with open(out) as f:
            got = json.load(f)
        if got != {"active_datacenter": want, "dcctl_state_present": present_want}:
            return "got %s, expected active %s state_present %s" % (got, want, present_want)
        return None
    if proc.returncode != rc_want:
        return "rc=%d, expected %d\n%s" % (proc.returncode, rc_want, output[-1500:])
    if want not in output.replace("\\n", " ") and want not in output:
        return "output does not contain %r\n%s" % (want, output[-1500:])
    return None


# The role's tasks/main.yml facts follow the active datacenter: name, profile,
# datacenters, answers of the Consul, expected facts per host.
FACTS = [
    ("facts-warm-active-b", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     kv(state(8, "dc_b"), OK_OP),
     {"h0": {"patroni_is_standby_dc": True, "_topology_patroni_primary_hosts": ["h1"],
             "_topology_haproxy_primary_dc_hosts": ["h1"]},
      "h1": {"patroni_is_standby_dc": False, "_topology_patroni_primary_hosts": ["h1"],
             "_topology_haproxy_primary_dc_hosts": ["h1"]}}),
    ("facts-warm-active-a", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_b"},
     kv(state(8, "dc_a"), OK_OP),
     {"h0": {"patroni_is_standby_dc": False, "_topology_patroni_primary_hosts": ["h0"],
             "_topology_haproxy_primary_dc_hosts": ["h0"]},
      "h1": {"patroni_is_standby_dc": True, "_topology_patroni_primary_hosts": ["h0"],
             "_topology_haproxy_primary_dc_hosts": ["h0"]}}),
    ("facts-warm-no-state-uses-primary", "warm_standby", ["dc_a", "dc_b"], {"primary_datacenter": "dc_a"},
     kv(),
     {"h0": {"patroni_is_standby_dc": False, "_topology_patroni_primary_hosts": ["h0"],
             "_topology_haproxy_primary_dc_hosts": ["h0"]},
      "h1": {"patroni_is_standby_dc": True, "_topology_patroni_primary_hosts": ["h0"],
             "_topology_haproxy_primary_dc_hosts": ["h0"]}}),
    ("facts-stretch-never-standby", "stretch", ["dc1", "dc2", "dc3"], {},
     kv(state(4, "dc2"), OK_OP),
     {h: {"patroni_is_standby_dc": False, "_topology_patroni_primary_hosts": ["h1"],
          "_topology_haproxy_primary_dc_hosts": ["h1"]} for h in ("h0", "h1", "h2")}),
]


def run_facts(name, profile, dcs, extra, answers, want, tmp):
    servers, ports = start({scope: answers for scope in dcs + ["global"]})
    inv = inventory(profile, dcs, extra, ports)
    for host in inv["all"]["hosts"].values():
        host["ansible_connection"] = "local"
    inv["all"]["vars"].update(webitel_version="26.06", nginx_site_name="x", pg_major="18",
                              external_opensips_host="192.0.2.1", external_amqp_host="192.0.2.2",
                              external_flow_manager_host="192.0.2.3", external_storage_host="192.0.2.4",
                              webitel_pg_user="u", webitel_pg_password="p", webitel_pg_db="d",
                              webitel_amqp_user="u", webitel_amqp_password="p")
    hosts = list(inv["all"]["hosts"])
    inv["all"]["children"]["patroni"] = {"hosts": {h: {} for h in hosts}}
    inv["all"]["children"]["haproxy"] = {"hosts": {h: {} for h in hosts}}
    path = os.path.join(tmp, name + ".yml")
    with open(path, "w") as f:
        json.dump(inv, f)
    outdir = os.path.join(tmp, name)
    os.makedirs(outdir)
    proc = subprocess.run(["ansible-playbook", "-i", path, "-e", "out_dir=" + outdir, "tests/active-datacenter-facts.yml"],
                          cwd=ANSIBLE_DIR, env=ENV, capture_output=True, text=True, check=False)
    for server in servers:
        server.shutdown()
    if proc.returncode != 0:
        return "rc=%d\n%s" % (proc.returncode, (proc.stdout + proc.stderr)[-1500:])
    for host, facts in want.items():
        with open(os.path.join(outdir, host + ".json")) as f:
            got = json.load(f)
        if got != facts:
            return "%s: got %s, expected %s" % (host, got, facts)
    return None


def main():
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            error = run(*scenario, tmp)
            if error:
                failed = 1
                print("FAIL active-datacenter %s: %s" % (scenario[0], error))
            else:
                print("ok   active-datacenter %s" % scenario[0])
        for case in FACTS:
            error = run_facts(*case, tmp)
            if error:
                failed = 1
                print("FAIL active-datacenter %s: %s" % (case[0], error))
            else:
                print("ok   active-datacenter %s" % case[0])
    return failed


if __name__ == "__main__":
    sys.exit(main())
