// API-key auth context — the only browser-specific piece (localStorage).
// Swap `load`/`save` for AsyncStorage in React Native; everything else ports.
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { Api, ApiError } from "../api/client";

interface AuthState {
  api: Api | null;
  apiKey: string | null;
  login: (key: string) => Promise<void>;
  logout: () => void;
}

const Ctx = createContext<AuthState>(null as unknown as AuthState);
const LS_KEY = "discovery.apiKey";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [apiKey, setApiKey] = useState<string | null>(() => localStorage.getItem(LS_KEY));

  const value = useMemo<AuthState>(() => ({
    api: apiKey ? new Api(apiKey) : null,
    apiKey,
    async login(key: string) {
      // Validate the key against a read endpoint before persisting.
      await new Api(key).listDocuments(1);
      localStorage.setItem(LS_KEY, key);
      setApiKey(key);
    },
    logout() {
      localStorage.removeItem(LS_KEY);
      setApiKey(null);
    },
  }), [apiKey]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  return useContext(Ctx);
}

// Central 401 handling: any screen can call this to bounce back to login.
export function useApiGuard() {
  const { logout } = useAuth();
  return (e: unknown) => {
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) logout();
    throw e;
  };
}
