import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";
import { api, loadSession, type Role, saveSession, type Session, type User } from "../api/client";

export const HOME: Record<Role, string> = {
  evaluator: "/dashboard",
  candidate: "/dashboard",
  admin: "/health",
};

type Auth = {
  user: User | null;
  signIn: (email: string, password: string) => Promise<User>;
  signOut: () => void;
};

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => loadSession()?.user ?? null);

  const signIn = useCallback(async (email: string, password: string) => {
    const { data } = await api.post<Session>("/auth/login", { email, password });
    saveSession(data);
    setUser(data.user);
    return data.user;
  }, []);

  const signOut = useCallback(() => {
    saveSession(null);
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, signIn, signOut }), [user, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth must be used inside AuthProvider");
  return auth;
}
