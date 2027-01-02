"""A ``wait`` on one lease never holds up another lease.

One supervisor serves every xdist worker. It used to sleep inside ``wait`` until the process
ended, so one test that waited 60 s on a process stopped all other workers for that long.
"""

from __future__ import annotations

from multiprocessing.connection import wait as wait_readable
import os
import signal
import sys

import pytest
from fleet_testkit import client, policy, supervisor

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("win"), reason="POSIX supervisor only"
)

BOUND = 60.0
SLEEPS = "import time; time.sleep(300)"


@pytest.fixture
def leases(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_TESTKIT_STATE_DIR", str(tmp_path / "state"))
    with policy.sanctioned():
        _run_id, sock_path = client.start_supervisor()
    run = client.LeaseClient(sock_path, role="run")
    worker = client.LeaseClient(sock_path, role="worker", worker_id="gw1")
    try:
        yield run, worker
    finally:
        worker.close()
        run.close()
        assert supervisor._wait_until(lambda: not sock_path.exists(), BOUND)


def _python(lease, code: str) -> str:
    return lease.spawn([sys.executable, "-c", code], env=dict(os.environ))["handle_id"]


def test_given_one_lease_waiting_when_another_spawns_waits_and_reaps_then_it_is_served_first(
    leases,
):
    waiting, other = leases
    blocked = _python(waiting, SLEEPS)
    waiting.conn.send({"op": "wait", "handle_id": blocked, "timeout": BOUND})

    served = other.wait(_python(other, "raise SystemExit(7)"), timeout=BOUND)

    assert served == {"ok": True, "returncode": 7}
    answered = wait_readable([waiting.conn], 0)
    assert answered == [], "the other lease was served only after the wait had ended"

    other.reap(handle_id=blocked)

    reply, _fds = waiting.conn.recv()
    assert reply == {"ok": True, "returncode": -signal.SIGTERM}


def test_given_a_process_that_outlives_the_wait_then_the_wait_says_timeout(leases):
    waiting, _other = leases
    blocked = _python(waiting, SLEEPS)

    ran_out = waiting.wait(blocked, timeout=0.2)  # fleet-testkit: allow meant to end

    assert ran_out == {"ok": True, "returncode": None, "timeout": True}
    waiting.reap(handle_id=blocked)


def test_given_a_waiting_lease_that_closes_then_its_process_is_reaped_at_once(leases):
    waiting, other = leases
    blocked = _python(other, SLEEPS)
    other.conn.send({"op": "wait", "handle_id": blocked, "timeout": BOUND * 5})

    other.conn.close()

    assert supervisor._wait_until(lambda: waiting.owned_live() == [], BOUND)
