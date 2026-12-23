"""Check that commits use our shared email.

Usage: check_commit_emails.py [BASE] HEAD
With BASE, checks the commits in HEAD that are not in BASE. Without it, or when
BASE is all zeros (a new branch), checks the whole history of HEAD.
"""

import subprocess  # nosec B404
import sys

OURS = "asofdata@gmail.com"
GITHUB = "noreply@github.com"  # committer on merge commits made on github.com


def main(args: list[str]) -> int:
    *base, head = args
    rev = [head] if not base or not base[0].strip("0") else [head, f"^{base[0]}"]
    # A fixed git command, no shell.
    log = subprocess.run(  # nosec B603 B607
        ["git", "log", "--format=%h|%ae|%ce|%P", *rev, "--"],
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout.splitlines()
    bad = 0
    for line in log:
        sha, author, committer, parents = line.split("|")
        is_merge = len(parents.split()) > 1
        if author != OURS:
            print(f"FAIL {sha}: author email is {author}, must be {OURS}")
            bad += 1
        if committer != OURS and not (is_merge and committer == GITHUB):
            print(f"FAIL {sha}: committer email is {committer}, must be {OURS}")
            bad += 1
    print(f"{len(log)} commits checked, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
