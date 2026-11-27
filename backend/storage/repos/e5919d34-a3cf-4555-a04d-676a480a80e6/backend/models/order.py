from models.user import User

class Order:
    def __init__(self, id: str, user: User, amount: float):
        self.id = id
        self.user = user
        self.amount = amount
