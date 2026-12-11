"""The CI poller and a workspace sync could save the same new run at the same time, and one of them crashed."""
import threading
import time

from app.services import ops


def test_two_ci_syncs_of_one_workspace_do_not_run_at_once(monkeypatch):
    inside, seen = [], []

    def slow(project):
        inside.append(project)
        seen.append(len(inside))
        time.sleep(0.2)
        inside.pop()
        return {}

    monkeypatch.setattr(ops, "_sync_ci", slow)
    threads = [threading.Thread(target=ops.sync_ci, args=("PAY",)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == [1, 1, 1]
