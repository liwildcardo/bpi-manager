from unittest.mock import MagicMock

from bpi_vif_manager.gui.workers import StatusPollWorker


def test_status_poll_interval_defaults_to_10s():
    worker = StatusPollWorker(MagicMock(), [0], None)
    assert worker.interval_s == 10


def test_set_interval_updates_worker():
    worker = StatusPollWorker(MagicMock(), [0], None)
    worker.set_interval(30)
    assert worker.interval_s == 30
