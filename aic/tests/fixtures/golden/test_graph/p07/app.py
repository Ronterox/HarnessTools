REGISTRY = object()


def f():
    return REGISTRY.store.get('x')
