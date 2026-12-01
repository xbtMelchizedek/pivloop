"""Named errors. Each maps to one CLI exit code so scripts can branch on the reason."""
from __future__ import annotations

EXIT_OK, EXIT_FAIL, EXIT_CONFIG, EXIT_ESCALATED, EXIT_SPEND, EXIT_ROUTE = 0, 1, 2, 3, 4, 5


class PivError(Exception):
    exit_code = EXIT_FAIL


class ConfigError(PivError):
    exit_code = EXIT_CONFIG

    def __init__(self, where: str, why: str):
        super().__init__(f"config {where}: {why}")
        self.where, self.why = where, why


class SpendCapError(PivError):
    """Raised *before* a call that could push spend past a cap, or a paid call with no cap set."""
    exit_code = EXIT_SPEND

    def __init__(self, cap: str, limit: str | None, spent: str, worst_case: str):
        lim = "unset" if limit is None else f"${limit}"
        super().__init__(f"spend cap {cap} ({lim}) would be exceeded: spent ${spent} + worst case ${worst_case}")
        self.cap, self.limit, self.spent, self.worst_case = cap, limit, spent, worst_case


class RouteError(PivError):
    exit_code = EXIT_ROUTE

    def __init__(self, route: str, why: str):
        super().__init__(f"route {route}: {why}")
        self.route, self.why = route, why
