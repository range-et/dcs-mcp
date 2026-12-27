# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure SemVer 2.0.0 parsing, manifest validation, and update-status evaluation for Joker 2."""

JOKER_MASTER_VERSION_URL = "https://range-et.github.io/joker_2/version.json"
JOKER_DEFAULT_RELEASE_URL = "https://github.com/range-et/joker_2/releases"
MAX_MANIFEST_BYTES = 65_536
MIN_TIMEOUT_SECONDS = 0.1
MAX_TIMEOUT_SECONDS = 15.0
DEFAULT_TIMEOUT_SECONDS = 3.0
SKIP_UPDATE_CHECK_ENV = "JOKER_SKIP_UPDATE_CHECK"
VersionStatus = Literal["up_to_date", "update_available", "offline"]
SEMVER_2_RE = re.compile(
    r"\Av?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*))*)?"
    r"(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?\Z",
    re.ASCII,
)
