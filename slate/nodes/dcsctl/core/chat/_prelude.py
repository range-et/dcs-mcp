# SPDX-License-Identifier: GPL-3.0-or-later
"""Chat boundary models and persistent settings with safe legacy migration."""

ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
