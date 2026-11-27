import React, { useEffect, useState } from "react";
import { Navbar } from "./components/Navbar";
import { OrderCard } from "./components/OrderCard";
import { fetchOrders } from "./services/api";
import { OrderItem } from "./types";

export default function App() {
  const [orders, setOrders] = useState<OrderItem[]>([]);

  useEffect(() => {
    fetchOrders().then(setOrders);
  }, []);

  return (
    <div>
      <Navbar />
      <main>
        <h2>Your Orders</h2>
        {orders.map((o) => (
          <OrderCard key={o.id} order={o} onPay={() => alert("Paying")} />
        ))}
      </main>
    </div>
  );
}
