"""A circuit breaker — stops the agent from hammering a tool that keeps failing.

Borrowed from distributed systems (Michael Nygard / Martin Fowler). Each tool
gets its own breaker with three states:

    CLOSED     normal — calls pass through; count consecutive failures
      │  (failures >= threshold)
      ▼
    OPEN       tripped — stop calling the tool; return "disabled" immediately.
      │  (after cooldown)                                 start a cooldown timer
      ▼
    HALF-OPEN  probation — allow ONE trial call.
                 success -> CLOSED   |   failure -> OPEN

This complements the iteration limit, which bounds the whole task. The breaker
bounds a *single tool*: a global timer vs. a targeted fuse. Real systems want both.

Design choice: our tools don't raise, they return "Error: ..." strings. So the
breaker separates the decision (`allow()`) from the outcome recording
(`record_success` / `record_failure`), and the caller decides what counts as a
failure. That keeps the breaker generic and testable.
"""
import time


class CircuitBreaker:
    def __init__(self, name: str, threshold: int = 3, cooldown: float = 30.0):
        self.name = name
        self.threshold = threshold
        self.cooldown = cooldown
        self.state = "CLOSED"
        self.failures = 0
        self._opened_at = 0.0

    def allow(self) -> bool:
        """Return True if a call may proceed now.

        Transitions OPEN -> HALF-OPEN once the cooldown has elapsed, letting a
        single trial call through.
        """
        if self.state == "OPEN":
            if time.monotonic() - self._opened_at >= self.cooldown:
                self.state = "HALF-OPEN"
                return True
            return False
        return True  # CLOSED or HALF-OPEN

    def record_success(self) -> None:
        """A call succeeded: reset and close the breaker."""
        self.failures = 0
        self.state = "CLOSED"

    def record_failure(self) -> None:
        """A call failed: count it, and open the breaker if we've hit the threshold.

        A failure during HALF-OPEN (the trial call) re-opens immediately.
        """
        self.failures += 1
        if self.state == "HALF-OPEN" or self.failures >= self.threshold:
            self.state = "OPEN"
            self._opened_at = time.monotonic()

    def disabled_message(self) -> str:
        """The tool result returned to the model while the breaker is open."""
        return (
            f"Error: tool '{self.name}' is temporarily disabled after repeated "
            f"failures. Do not retry it; use a different approach or tool, or tell "
            f"the user you can't complete this part right now."
        )
