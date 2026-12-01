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


def _first_answer(reads, scope, key):
    """First read of key, in inventory order, that Consul answered with 200 or 404."""
    for read in reads:
        item = read.get("item") or {}
        if item.get("scope") == scope and item.get("key") == key and read.get("status") in (200, 404):
            return read
    return None


def dcctl_active_datacenter(reads, scopes, datacenters, initial, first_install=False):
    """Returns {active_datacenter, state_present, error}; error is empty on success.

    reads:         uri results; each item has scope (datacenter, or "global" in
                   stretch), server and key (state or op).
    scopes:        names of the scopes that must be read.
    datacenters:   datacenters of the inventory.
    initial:       active datacenter when no dcctl/state exists, or empty.
    first_install: Consul may not exist yet, so unreachable scopes are tolerated
                   while no dcctl/state exists anywhere.
    """
    if not isinstance(reads, list):
        raise AnsibleFilterError("dcctl_active_datacenter: reads must be a list")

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

    if len(set(states.values())) > 1:
        shown = ", ".join(
            "%s: generation %d, active %s" % (scope, gen, active) for scope, (gen, active) in sorted(states.items())
        )
        return fail("dcctl/state differs between datacenters (%s). Resolve it with dcctl before deploying." % shown)

    if states:
        if first_install:
            return fail(
                "dcctl_first_install is set, but dcctl/state exists in %s. Remove dcctl_first_install."
                % ", ".join(sorted(states))
            )
        active = next(iter(states.values()))[1]
        if active not in datacenters:
            return fail(
                "dcctl/state names datacenter '%s', which is not in the inventory (%s)."
                % (active, ", ".join(sorted(datacenters)))
            )
        return {"active_datacenter": active, "state_present": True, "error": ""}

    if unreachable and not first_install:
        return fail(
            "dcctl/state was not found in the reachable datacenters, and Consul KV could not be read in: %s. "
            "The active datacenter cannot be told. Restore access to Consul on port 8500, or set "
            "dcctl_first_install: true if the cluster is not installed yet." % ", ".join(unreachable)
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
