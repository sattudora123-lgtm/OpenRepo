import { OrderItem, UserProfile } from "../types";

export async function fetchOrders(): Promise<OrderItem[]> {
  const res = await fetch("/api/orders");
  return res.json();
}

export async function fetchProfile(): Promise<UserProfile> {
  const res = await fetch("/api/user");
  return res.json();
}
