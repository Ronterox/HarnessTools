class Counter:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.add(1)

    def add(self, k):
        self.n += k
