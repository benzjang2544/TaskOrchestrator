"""Set the timeout of every job in one queue (or in all queues) at once.

    python tools\\set_timeout.py 18000 --queue ui     (5 hours for every job in queue ui)
    python tools\\set_timeout.py 18000 --all          (every job)
    set_timeout.bat [SECONDS] [QUEUE|all]            (double-click: 18000 for queue ui)

DB: --db PATH, else $ORCH_DB, else orch.db next to orch.py. Only timeout_sec changes (schedules and
next run times are kept). A run that is already Running keeps its old timeout; the next run uses the new one.
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import orch  # noqa: E402


def set_timeouts(con, seconds: int, queue: str | None) -> list[tuple[str, str, int]]:
    """Set timeout_sec of the jobs in `queue` (None = all). Returns [(name, queue, old timeout)]."""
    changed = []
    for job in orch.list_jobs(con):
        if queue is None or job["queue"] == queue:
            orch.update_job(con, job["name"], timeout_sec=seconds)
            changed.append((job["name"], job["queue"], job["timeout_sec"]))
    return changed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="set the timeout of many Orch jobs at once")
    p.add_argument("seconds", type=int, help="new timeout in seconds, 0 = unlimited")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--queue", help="only jobs in this queue")
    g.add_argument("--all", action="store_true", help="every job")
    p.add_argument("--db", metavar="PATH")
    args = p.parse_args(argv)
    db = os.path.abspath(args.db) if args.db else orch.db_path()
    if not os.path.isfile(db):  # connect() would silently create an empty DB
        print(f"error: database not found: {db}", file=sys.stderr)
        return 2
    try:
        changed = set_timeouts(orch.connect(db), args.seconds, None if args.all else args.queue)
    except orch.OrchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for name, queue, old in changed:
        print(f"{name} (queue {queue}): timeout {old} -> {args.seconds} s")
    if not changed:
        print("no jobs matched" + ("" if args.all else f" in queue {args.queue!r}"))
    else:
        print(f"{len(changed)} job(s) changed; a run already Running keeps its old timeout")
    return 0


if __name__ == "__main__":
    sys.exit(main())
