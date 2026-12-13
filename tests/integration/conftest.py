"""Register the marker for real end-to-end runs."""

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "integration: real end-to-end runs")
