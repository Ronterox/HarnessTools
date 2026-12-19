def test_ping(client):
    client.post('/ping')
