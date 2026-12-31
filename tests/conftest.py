"""Shared fixtures."""

import pytest


@pytest.fixture
def mock_bluetooth_adapters():
    """Not used here, and it breaks when the Bluetooth library is newer than the test kit."""
