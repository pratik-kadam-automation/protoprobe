"""hmi_sniffer_gate.py -- the safety confirmation required before the (not yet built) fake-PLC HMI sniffer may start.
Pure logic, no network, no screen: this only decides whether the engineer has given every confirmation the field
script's own risk calls for, and for how long the impersonation may run once it has.

Why this needs more than the usual safety checkbox: every other reader in this app only LISTENS or asks a read-only
question of the PLC. This one is different in kind -- it claims the real PLC's own IP address on the network and
ANSWERS the HMI in its place with made-up values, so the HMI's polling loop keeps going as if nothing changed. If the
real PLC has not actually been taken off the network first, both it and this laptop try to answer the same requests
at once: an undefined, on-site, physical-machine problem, not a software bug here. So each item below is a
DELIBERATE enlargement of the pattern `guided.py` already uses for a skipped checklist step (a skip needs a written
reason, not a tick): nothing here is a plain checkbox, because a checkbox is too easy to click through unread.

This module is the gate only. The impersonation itself (the S7/Modbus server that answers in the PLC's place) is NOT
built: that is separate, larger, and riskier work, and should not start until this gate -- and the screen that will
show these confirmations to the engineer -- are reviewed on their own.
"""
import time

REQUIRED = (
    "plc_offline",                 # HOW the real PLC was taken off the network already -- not "will be"
    "machine_stopped",             # the machine itself is stopped, separate from the PLC being reachable
    "authorised_by",                # who at the site approved this (a name, not a tick)
    "understands_fake_answers",    # that the engineer has read and understood what this tool will do
)
REASONS = {
    "plc_offline": "how the real PLC was taken off the network (unplugged, powered down, isolated at a switch) -- not a plan to do it",
    "machine_stopped": "confirmation the machine itself is stopped, in words -- not just that the PLC is unreachable",
    "authorised_by": "who at the site approved this, by name",
    "understands_fake_answers": "that the engineer has read and understood that this answers the HMI with made-up values, "
                                 "not real plant data, for a limited time only",
}
MAX_SESSION_S = 30 * 60        # half an hour; re-confirm after that instead of running unattended


def _now(now):
    return now() if callable(now) else (now if now is not None else time.time())


def missing(confirmations):
    """confirmations: {key: text}. The REQUIRED keys that are still blank or not a real answer -- [] means every
    confirmation was given. A bare True/False is not accepted for any key: each needs a written answer, same as a
    skipped guided-checklist step."""
    out = []
    for key in REQUIRED:
        value = confirmations.get(key)
        if not isinstance(value, str) or not value.strip():
            out.append(key)
    return out


def can_start(confirmations):
    return not missing(confirmations)


def start_session(confirmations, now=None):
    """Raises ValueError, naming what is still missing and why it is asked for, if any confirmation was skipped.
    Otherwise returns a session record with a hard deadline `MAX_SESSION_S` from now: the (not yet built) screen must
    stop the impersonation at or before that time and ask for every confirmation again to continue -- this function
    does not loop or run anything itself."""
    gaps = missing(confirmations)
    if gaps:
        lines = "; ".join(f"{key} ({REASONS[key]})" for key in gaps)
        raise ValueError(f"cannot start: still missing {lines}")
    started_at = _now(now)
    return {"confirmations": dict(confirmations), "started_at": started_at, "deadline": started_at + MAX_SESSION_S}


def expired(session, now=None):
    return _now(now) >= session["deadline"]


def remaining_s(session, now=None):
    return max(0.0, session["deadline"] - _now(now))
