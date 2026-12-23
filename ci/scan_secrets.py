"""Look for secrets in every line ever added on this branch, including lines removed later.

Prints where a match is and its type, never the value. If a match is a false alarm,
add the comment "pragma: allowlist secret" on that line, so the exception shows in review.
"""

import subprocess  # nosec B404
import sys

from detect_secrets.core.plugins.util import get_mapping_from_secret_type_to_class
from detect_secrets.core.scan import scan_diff
from detect_secrets.settings import get_settings, transient_settings

# No "verify" filter: it would send possible secrets to outside services to test them.
FILTERS = [
    "detect_secrets.filters.allowlist.is_line_allowlisted",
    "detect_secrets.filters.heuristic.is_indirect_reference",
    "detect_secrets.filters.heuristic.is_likely_id_string",
    "detect_secrets.filters.heuristic.is_potential_uuid",
    "detect_secrets.filters.heuristic.is_prefixed_with_dollar_sign",
    "detect_secrets.filters.heuristic.is_sequential_string",
    "detect_secrets.filters.heuristic.is_templated_secret",
]
# Always on in the library, and skips any file that is not on disk now. We need those too.
SKIPS_REMOVED_FILES = "detect_secrets.filters.common.is_invalid_file"

# A made-up key in a file that does not exist. If the scanner misses it, the scanner is broken.
SELF_TEST = """\
diff --git a/gone.py b/gone.py
new file mode 100644
--- /dev/null
+++ b/gone.py
@@ -0,0 +1 @@
+key = '{}'
""".format("AKIA" + "QX7TZ2MNB4VKD8PW")


def git(*args: str) -> str:
    # Fixed git commands, no shell.
    return subprocess.run(  # nosec B603 B607
        ["git", *args], check=True, capture_output=True, encoding="utf-8", errors="replace"
    ).stdout


def main() -> int:
    detectors: dict[str, type] = get_mapping_from_secret_type_to_class()
    plugins = [{"name": d.__name__} for d in detectors.values()]
    commits = git("rev-list", "HEAD").split()
    found = 0
    with transient_settings({"plugins_used": plugins, "filters_used": [{"path": p} for p in FILTERS]}):
        get_settings().disable_filters(SKIPS_REMOVED_FILES)
        if not list(scan_diff(SELF_TEST)):
            print("FAIL the scanner missed its own test key, so its results cannot be trusted")
            return 1
        for sha in commits:
            for s in scan_diff(git("show", "--format=", "--no-color", "-m", sha)):
                print(f"FAIL {sha[:7]} {s.filename}:{s.line_number}: {s.type}")
                found += 1
    print(f"{len(commits)} commits scanned with {len(plugins)} detectors, {found} possible secrets")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
