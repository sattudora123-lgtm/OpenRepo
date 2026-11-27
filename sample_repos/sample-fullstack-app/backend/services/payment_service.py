from services.order_service import update_order_status

class PaymentGateway:
    def process_charge(self, order_id: str, amount: float) -> bool:
        update_order_status(order_id, "PAID")
        return True
