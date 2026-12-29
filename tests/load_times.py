"""Fixed ingestion times. Two real loads can get the same one, because the Windows clock ticks only every 16 ms."""

from datetime import UTC, datetime

FIRST_LOAD = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=UTC)
SECOND_LOAD = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
