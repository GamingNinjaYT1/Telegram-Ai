class AdminManager:
    def __init__(self):
        self.is_paused: bool = False
        self._banned: set[int] = set()

    def pause(self):
        self.is_paused = True

    def resume(self):
        self.is_paused = False

    def ban(self, user_id: int):
        self._banned.add(user_id)

    def unban(self, user_id: int):
        self._banned.discard(user_id)

    def is_banned(self, user_id: int) -> bool:
        return user_id in self._banned

    def banned_count(self) -> int:
        return len(self._banned)
