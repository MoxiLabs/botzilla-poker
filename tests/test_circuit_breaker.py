"""Unit tests for CircuitBreaker state machine."""

from datetime import datetime, timedelta
import unittest

from pokerparser.scrapers.network.circuit_breaker import CircuitBreaker, CircuitState


class TestCircuitBreaker(unittest.TestCase):
    """Test suite verifying CircuitBreaker state transitions and cooldown recovery."""

    def test_circuit_breaker_states(self):
        """Test CircuitBreaker state transitions (CLOSED -> OPEN -> HALF_OPEN -> CLOSED)."""
        breaker = CircuitBreaker(name="test_breaker", failure_threshold=2, cooldown_seconds=60)
        self.assertEqual(breaker.state, CircuitState.CLOSED)
        self.assertTrue(breaker.can_execute())

        # 1st failure
        breaker.record_failure(RuntimeError("HTTP 500"))
        self.assertEqual(breaker.state, CircuitState.CLOSED)

        # 2nd failure -> trips to OPEN
        breaker.record_failure(RuntimeError("HTTP 500"))
        self.assertEqual(breaker.state, CircuitState.OPEN)
        self.assertFalse(breaker.can_execute())

        # After cooldown -> transitions to HALF_OPEN
        future_time = datetime.now() + timedelta(seconds=65)
        self.assertTrue(breaker.can_execute(now=future_time))
        self.assertEqual(breaker.state, CircuitState.HALF_OPEN)

        # Success in HALF_OPEN -> recovers to CLOSED
        breaker.record_success()
        self.assertEqual(breaker.state, CircuitState.CLOSED)
        self.assertEqual(breaker.failure_count, 0)


if __name__ == "__main__":
    unittest.main()

