"""Deletes old log files (control G-16): python3 clean-logs.py <days> <kind> <folder> [<kind> <folder>]...

Called by dispatch.sh. <kind> says which names are logs in <folder>: `job` = <job id>-<time>.log, `hidden` =
<job id>-private-<time>.log. A file goes only when it is a regular file directly in <folder>, its name matches as a whole,
it was last written more than <days> days ago, and git does not track it. No symlink is followed, the folder itself
included; if git cannot tell what it tracks, nothing in that folder goes. Prints how many files it deleted, never a name
of a file or what is in it. Exit 0 after every valid call: an error here must not stop a dispatch.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import time

JOB = r"[a-z0-9](?:[a-z0-9-]{0,40}[a-z0-9])?"  # as dispatch.sh checks a job id
STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}"
NAMES = {"job": re.compile(rf"{JOB}-{STAMP}\.log"), "hidden": re.compile(rf"{JOB}-private-{STAMP}\.log")}


def tracked(folder: str) -> set[str]:
    """The names git tracks directly in folder. OSError when git cannot tell."""
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "LC_ALL": "C"}
    r = subprocess.run(["git", "-C", folder, "ls-files", "-z"], capture_output=True, env=env)
    if r.returncode and b"not a git repository" not in r.stderr:
        raise OSError("git cannot tell which files it tracks")
    return {os.fsdecode(n) for n in r.stdout.split(b"\0")}


def clean(folder: str, names: re.Pattern, days: int) -> tuple[int, int]:
    """(deleted, could not be deleted)."""
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return 0, 0
    try:
        keep, limit, done, failed = tracked(folder), time.time() - days * 86400, 0, 0
        for name in os.listdir(fd):
            if not names.fullmatch(name) or name in keep:
                continue
            try:
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISREG(s.st_mode) and s.st_mtime < limit:
                    os.unlink(name, dir_fd=fd)
                    done += 1
            except FileNotFoundError:
                pass  # another dispatch was faster
            except OSError:
                failed += 1
        return done, failed
    finally:
        os.close(fd)


def main(argv: list[str]) -> int:
    if (len(argv) < 3 or len(argv) % 2 == 0 or not re.fullmatch(r"[1-9][0-9]{0,4}", argv[0])
            or set(argv[1::2]) - set(NAMES)):
        print("usage: clean-logs.py <days, 1 or more> <job|hidden> <folder>...", file=sys.stderr)
        return 2
    for kind, folder in zip(argv[1::2], argv[2::2]):
        try:
            done, failed = clean(folder, NAMES[kind], int(argv[0]))
        except OSError as e:
            print(f"WARN: old logs of {folder} not deleted: {e.strerror or e}")
            continue
        if done:
            print(f"Deleted {done} log(s) older than {argv[0]} days from {folder}")
        if failed:
            print(f"WARN: {failed} old log(s) of {folder} could not be deleted")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
