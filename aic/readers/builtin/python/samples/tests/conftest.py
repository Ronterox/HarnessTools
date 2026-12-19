import pytest

from shop.store import Store


@pytest.fixture
def store():
    return Store()
