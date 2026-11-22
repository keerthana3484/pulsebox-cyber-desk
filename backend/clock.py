import time
from abc import ABC, abstractmethod

class BaseClock(ABC):
    """Abstract clock interface allowing injectable time across tests and runtime."""
    @abstractmethod
    def now(self) -> float:
        """Returns the current timestamp in seconds (epoch)."""
        pass

class SystemClock(BaseClock):
    """Production wall-clock using python time.time()."""
    def now(self) -> float:
        return time.time()

class FakeClock(BaseClock):
    """Deterministic, injectable clock for instant time-travel in tests without sleeping."""
    def __init__(self, initial_time: float = 1730419200.0):
        self._current_time = float(initial_time)

    def now(self) -> float:
        return self._current_time

    def advance(self, seconds: float) -> float:
        """Advances simulated time by specified seconds."""
        self._current_time += float(seconds)
        return self._current_time

    def set_time(self, timestamp: float) -> None:
        """Sets simulated time to an explicit timestamp."""
        self._current_time = float(timestamp)
