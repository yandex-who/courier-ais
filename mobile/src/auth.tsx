import React, { createContext, useContext, useState } from "react";
import { Role } from "./types";

type AuthState = {
  token: string | null;
  role: Role | null;
  signIn: (token: string, role: Role) => void;
  signOut: () => void;
};

const AuthContext = createContext<AuthState>({
  token: null, role: null, signIn: () => {}, signOut: () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [role, setRole] = useState<Role | null>(null);

  const signIn = (t: string, r: Role) => { setToken(t); setRole(r); };
  const signOut = () => { setToken(null); setRole(null); };

  return <AuthContext.Provider value={{ token, role, signIn, signOut }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);