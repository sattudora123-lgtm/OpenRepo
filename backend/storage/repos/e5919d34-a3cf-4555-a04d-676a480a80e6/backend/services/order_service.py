from services.payment_service import PaymentGateway

def update_order_status(order_id: str, status: str):
    print(f"Order {order_id} status updated to {status}")

def create_order(user_id: str, amount: float):
    gateway = PaymentGateway()
    return gateway.process_charge("ord_123", amount)
