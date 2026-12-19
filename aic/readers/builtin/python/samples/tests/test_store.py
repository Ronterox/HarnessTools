from shop import admin


def test_add(store):
    assert store.add("tea") == 1


def test_summary():
    assert admin.summary(admin.Report()) == 0


def test_api(client):
    client.post(f"/orders/{1}")
