export interface UserProfile {
  id: string;
  name: string;
  email: string;
}

export interface OrderItem {
  id: string;
  amount: number;
  status: "PENDING" | "PAID" | "SHIPPED";
}
