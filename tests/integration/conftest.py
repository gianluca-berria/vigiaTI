"""Configuração de testes de integração."""
import os

import pytest


def pytest_configure(config):
    """Configura pytest para testes de integração."""
    config.addinivalue_line("markers", "integration: testes de integração (requer Docker)")


# Pula testes de integração se não houver Docker/Cassandra
def pytest_collection_modifyitems(config, items):
    if not os.environ.get("RUN_INTEGRATION_TESTS"):
        skip_integration = pytest.mark.skip(reason="Integration tests require RUN_INTEGRATION_TESTS=1")
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip_integration)
