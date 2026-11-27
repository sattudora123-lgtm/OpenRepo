from services.order_service import create_order
from utils.helpers import format_currency

def checkout_endpoint(user_id: str, amount: float):
    formatted = format_currency(amount)
    return create_order(user_id, amount)
