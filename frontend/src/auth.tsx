import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, type User } from "./api";

interface AuthState {
  /** undefined while we are still finding out whether someone is logged in */
  user: User | null | undefined;
  logIn: (email: string, password: string) => Promise<void>;
  signUp: (name: string, email: string, password: string) => Promise<void>;
  logOut: () => Promise<void>;
}

const Auth = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  useEffect(() => {
    let alive = true;
    api
      .me()
      .then((u) => alive && setUser(u))
      .catch(() => alive && setUser(null));
    setUnauthorizedHandler(() => setUser(null)); // the session ended while the app was open
    return () => {
      alive = false;
      setUnauthorizedHandler(null);
    };
  }, []);

  const logIn = useCallback(async (email: string, password: string) => setUser(await api.logIn(email, password)), []);
  const signUp = useCallback(
    async (name: string, email: string, password: string) => setUser(await api.signUp(name, email, password)),
    [],
  );
  const logOut = useCallback(async () => {
    try {
      await api.logOut();
    } finally {
      setUser(null);
    }
  }, []);

  const value = useMemo(() => ({ user, logIn, signUp, logOut }), [user, logIn, signUp, logOut]);
  return <Auth.Provider value={value}>{children}</Auth.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(Auth);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
