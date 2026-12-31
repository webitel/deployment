"""Filter dcctl_active_datacenter: picks the active datacenter from dcctl keys read out of Consul KV."""

from __future__ import annotations

import json

from ansible.errors import AnsibleFilterError

# dcctl/op states after which no operation is in flight.
FINISHED_OP_STATES = ("SUCCEEDED", "FAILED", "ABANDONED")


def _body(read):
    """Returns the parsed JSON object of a 200 read, or raises ValueError."""
    try:
        value = json.loads(read.get("content") or "")
    except ValueError as exc:
        raise ValueError("is not valid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("is not a JSON object")
    return value


def _refused(read):
    """True if the read ended with a refused connection."""
    return read.get("status") == -1 and "connection refused" in str(read.get("msg") or "").lower()


def _first_answer(reads, scope, key):
    """First read of key, in inventory order, that Consul answered with 200 or 404."""
    for read in reads:
        item = read.get("item") or {}
        if item.get("scope") == scope and item.get("key") == key and read.get("status") in (200, 404):
            return read
    return None


def _endpoints(reads, scope):
    """Lists "address:port (status)" of every read of a scope, for messages."""
    seen = []
    for read in reads:
        item = read.get("item") or {}
        if item.get("scope") == scope:
            text = "%s:%s (status %s)" % (item.get("address"), item.get("port"), read.get("status"))
            if text not in seen:
                seen.append(text)
    return ", ".join(seen)


def dcctl_active_datacenter(reads, scopes, datacenters, initial, first_install=False, voters=None):
    """Returns {active_datacenter, state_present, error}; error is empty on success.

    reads:         uri results; each item has scope (datacenter, or "global" in
                   stretch), server, address, port and key (state or op).
    scopes:        names of the scopes that must be read.
    datacenters:   datacenters of the inventory.
    initial:       active datacenter when no dcctl/state exists, or empty.
    first_install: Consul may not exist yet, so a scope that refuses every
                   connection counts as having no state. An HTTP error, a
                   timeout or a DNS failure does not.
    voters:        number of dcctl voters (datacenters, plus the arbiter, which
                   cannot be read); a state is accepted only from a strict
                   majority of them. Defaults to the number of scopes.
    """
    if not isinstance(reads, list):
        raise AnsibleFilterError("dcctl_active_datacenter: reads must be a list")
    if voters is None:
        voters = len(scopes)

    def fail(message):
        return {"active_datacenter": "", "state_present": False, "error": message}

    unreachable = []
    states = {}
    for scope in scopes:
        state = _first_answer(reads, scope, "state")
        op = _first_answer(reads, scope, "op")
        if state is None or op is None:
            unreachable.append(scope)
            continue
        if op["status"] == 200:
            try:
                op_state = _body(op).get("state")
            except ValueError as exc:
                return fail("dcctl/op in %s %s" % (scope, exc))
            if op_state not in FINISHED_OP_STATES:
                return fail(
                    "dcctl/op in %s has state %r: an operation is not finished or its state is "
                    "unknown. Wait for it to end, then run again." % (scope, op_state)
                )
        if state["status"] == 200:
            try:
                value = _body(state)
            except ValueError as exc:
                return fail("dcctl/state in %s %s" % (scope, exc))
            generation = value.get("generation")
            active = value.get("active_datacenter")
            if isinstance(generation, bool) or not isinstance(generation, int):
                return fail("dcctl/state in %s has no integer generation" % scope)
            if not isinstance(active, str) or not active:
                return fail("dcctl/state in %s has no active_datacenter" % scope)
            states[scope] = (generation, active)

    where = "; ".join("%s: %s" % (scope, _endpoints(reads, scope)) for scope in unreachable)
    override = (
        "Check the real state with 'webitel-dcctl status'; if you know the active datacenter, "
        "pass it explicitly with -e active_datacenter=<datacenter>."
    )

    if len(set(states.values())) > 1:
        shown = ", ".join(
            "%s: generation %d, active %s" % (scope, gen, active) for scope, (gen, active) in sorted(states.items())
        )
        return fail("dcctl/state differs between datacenters (%s). %s" % (shown, override))

    if states:
        generation, active = next(iter(states.values()))
        if len(states) * 2 <= voters:
            return fail(
                "dcctl/state (generation %d, active %s) is held by %d of %d voters, which is not a majority. "
                "The others did not answer (%s), have no state, or cannot be read (the arbiter). %s"
                % (generation, active, len(states), voters, where or "none", override)
            )
        if active not in datacenters:
            return fail(
                "dcctl/state names datacenter '%s', which is not in the inventory (%s)."
                % (active, ", ".join(sorted(datacenters)))
            )
        return {"active_datacenter": active, "state_present": True, "error": ""}

    if unreachable:
        if not first_install:
            return fail(
                "dcctl/state was not found in the reachable datacenters, and Consul KV could not be read in: %s. "
                "The active datacenter cannot be told. Restore access to Consul, or set "
                "dcctl_first_install: true if the cluster is not installed yet. %s" % (where, override)
            )
        # Only a refused connection shows that there is no Consul yet. A timeout,
        # a DNS failure or no route may be a firewalled cluster that exists.
        existing = [
            scope for scope in unreachable
            if not all(_refused(r) for r in reads if (r.get("item") or {}).get("scope") == scope)
        ]
        if existing:
            return fail(
                "dcctl_first_install is set, but Consul may exist in: %s. Only 'Connection refused' counts as "
                "no Consul yet; an HTTP error, a timeout, a DNS failure or no route does not. Fix the access, "
                "or remove dcctl_first_install." % "; ".join(
                    "%s: %s" % (scope, _endpoints(reads, scope)) for scope in existing
                )
            )

    if not initial:
        return fail(
            "No dcctl/state exists yet and the inventory gives no initial active datacenter. "
            "Set bootstrap_active_datacenter to the datacenter whose Patroni will be the leader."
        )
    if initial not in datacenters:
        return fail(
            "The initial active datacenter '%s' is not in the inventory (%s)." % (initial, ", ".join(sorted(datacenters)))
        )
    return {"active_datacenter": initial, "state_present": False, "error": ""}


class FilterModule:
    def filters(self):
        return {"dcctl_active_datacenter": dcctl_active_datacenter}
