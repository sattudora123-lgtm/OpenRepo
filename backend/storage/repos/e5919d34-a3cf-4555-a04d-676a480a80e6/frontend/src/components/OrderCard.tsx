import React from "react";
import { OrderItem } from "../types";
import { formatUSD } from "../utils/formatters";
import { Button } from "./Button";

export const OrderCard: React.FC<{ order: OrderItem; onPay: () => void }> = ({ order, onPay }) => {
  return (
    <div className="order-card">
      <h4>Order #{order.id}</h4>
      <p>{formatUSD(order.amount)}</p>
      <span className="status">{order.status}</span>
      <Button label="Pay Now" onClick={onPay} />
    </div>
  );
};
