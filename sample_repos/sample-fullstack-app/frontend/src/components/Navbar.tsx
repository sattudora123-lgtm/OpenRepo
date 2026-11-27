import React from "react";
import { Button } from "./Button";

export const Navbar: React.FC = () => {
  return (
    <header className="navbar">
      <h3>Storefront</h3>
      <Button label="Login" onClick={() => console.log("Login")} />
    </header>
  );
};
