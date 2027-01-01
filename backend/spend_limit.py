"""RunPod's account-wide HOURLY SPENDING LIMIT: the only limit on how many pods run at once.

Pure (no import of runpod_manager). It only ever refuses a NEW launch: nothing here
stops, parks or deletes a pod.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger("PodManager")

DEFAULT_LIMIT_PER_HR = 80.0
QUERY = "query { myself { spendLimit currentSpendPerHr } }"
_EPS = 1e-9


def spend_message(limit: float, used: float, needed: Optional[float] = None) -> str:
    extra = f" and this pod needs ${needed:.2f}/h more" if needed else ""
    return (f"RunPod's hourly spending limit would be passed: ${used:.2f}/h of ${limit:.2f}/h is in use{extra}. "
            "Please try again later, when another pod has stopped.")


class SpendLimitReached(RuntimeError):
    def __init__(self, limit: float, used: float, needed: Optional[float] = None) -> None:
        super().__init__(spend_message(limit, used, needed))


class SpendGate:
    """The limit, the account's last reported spend and the room held by launches in flight.

    app_rate = what the app itself knows is billing ($/h). The larger of that and the
    account's figure counts, plus every open reservation.
    """

    def __init__(self) -> None:
        self.limit = DEFAULT_LIMIT_PER_HR
        self._account: Optional[float] = None   # None = the last read did not succeed
        self._held: dict[int, float] = {}
        self._seq = 0
        self._logged: Any = None

    def _log_change(self, state: Any, level: int, msg: str, *args: Any) -> None:
        if state != self._logged:
            self._logged = state
            logger.log(level, msg, *args)

    async def refresh(self, graphql: Callable[[str], Awaitable[dict]]) -> None:
        """Read the limit and the current spend once. Never raises."""
        try:
            me = (await graphql(QUERY))["myself"]
            raw_limit, raw_spend = me.get("spendLimit"), me.get("currentSpendPerHr")
        except Exception as exc:
            self._account = None
            self._log_change("failed", logging.WARNING,
                             "[PodManager] Spending limit: expected the account's limit and current spend, the read failed (%s). "
                             "Keeping the limit $%.2f/h and counting the app's own pods.", type(exc).__name__, self.limit)
            return
        good = isinstance(raw_limit, (int, float)) and raw_limit > 0
        self.limit = float(raw_limit) if good else DEFAULT_LIMIT_PER_HR
        self._account = float(raw_spend) if isinstance(raw_spend, (int, float)) and raw_spend >= 0 else None
        self._log_change((raw_limit, self._account is None), logging.INFO if good else logging.WARNING,
                         "[PodManager] Spending limit: expected a positive hourly limit, found %r - using $%.2f/h (account spend now: %r).",
                         raw_limit, self.limit, raw_spend)

    def in_flight(self) -> bool:
        return bool(self._held)

    def used(self, app_rate: float) -> float:
        return max(self._account or 0.0, float(app_rate or 0.0)) + sum(self._held.values())

    def room(self, app_rate: float) -> float:
        return self.limit - self.used(app_rate)

    def reserve(self, rate: float, app_rate: float) -> Optional[int]:
        """Hold room for one launch. Synchronous, so two launches can never both take the last room."""
        rate = max(0.0, float(rate or 0.0))
        if rate > self.room(app_rate) + _EPS:
            return None
        self._seq += 1
        self._held[self._seq] = rate
        return self._seq

    def release(self, token: Optional[int]) -> None:
        self._held.pop(token, None)
