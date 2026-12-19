import click

from shop.store import Store


@click.command("reset")
def reset():
    Store().conn.execute("DELETE FROM orders")


class Report:
    def render(self):
        return self.total()

    def total(self):
        return 0


def summary(r):
    return r.render()
