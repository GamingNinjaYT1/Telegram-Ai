import time
from collections import defaultdict
from config import Config


class RateLimiter:
    def __init__(self):
        self._user_requests: dict[int, list[float]] = defaultdict(list)
        self._last_request: dict[int, float] = {}
        self._day_start: float = self._start_of_day()

    @staticmethod
    def _start_of_day() -> float:
        now = time.time()
        return now - (now % 86400)

    def _refresh_if_new_day(self):
        if time.time() >= self._day_start + 86400:
            self._user_requests.clear()
            self._last_request.clear()
            self._day_start = self._start_of_day()

    def _today_count(self, user_id: int) -> int:
        self._refresh_if_new_day()
        cutoff = self._day_start
        self._user_requests[user_id] = [
            t for t in self._user_requests[user_id] if t >= cutoff
        ]
        return len(self._user_requests[user_id])

    def check_user(self, user_id: int) -> tuple[bool, int]:
        self._refresh_if_new_day()
        last = self._last_request.get(user_id, 0)
        wait = Config.USER_COOLDOWN_SECONDS - (time.time() - last)
        if wait > 0:
            return False, int(wait) + 1
        if self._today_count(user_id) >= Config.USER_DAILY_LIMIT:
            return False, 0
        return True, 0

    def record_request(self, user_id: int):
        now = time.time()
        self._user_requests[user_id].append(now)
        self._last_request[user_id] = now

    def global_limit_reached(self) -> bool:
        self._refresh_if_new_day()
        total = sum(len(v) for v in self._user_requests.values())
        return total >= Config.GLOBAL_DAILY_LIMIT

    def global_stats(self) -> dict:
        self._refresh_if_new_day()
        total = sum(len(v) for v in self._user_requests.values())
        return {
            "total_today": total,
            "remaining": max(0, Config.GLOBAL_DAILY_LIMIT - total),
            "active_users": len([v for v in self._user_requests.values() if v]),
        }

    def user_stats(self, user_id: int) -> dict:
        count = self._today_count(user_id)
        return {
            "count": count,
            "remaining": max(0, Config.USER_DAILY_LIMIT - count),
        }

    def top_users(self, n: int = 5) -> list[tuple[int, int]]:
        """Return top N users by message count today."""
        self._refresh_if_new_day()
        counts = [(uid, len(msgs)) for uid, msgs in self._user_requests.items() if msgs]
        return sorted(counts, key=lambda x: x[1], reverse=True)[:n]

    def all_user_ids(self) -> list[int]:
        return list(self._user_requests.keys())

    def reset_all(self):
        self._user_requests.clear()
        self._last_request.clear()

    def reset_user(self, user_id: int):
        self._user_requests.pop(user_id, None)
        self._last_request.pop(user_id, None)
