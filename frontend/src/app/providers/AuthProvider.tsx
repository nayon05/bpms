import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createApi, type Api } from "../../api/endpoints";
import { createHttp, type TokenStore } from "../../api/http";
import type { CurrentUser } from "../../lib/permissions";

type Status = "loading" | "authenticated" | "anonymous";

export interface AuthState {
  status: Status;
  user: CurrentUser | null;
  api: Api;
  login(email: string, password: string): Promise<void>;
  logout(): Promise<void>;
}

const REFRESH_KEY = "bpms.refresh";

/** Access token: memory only. Refresh token: sessionStorage (tab-scoped). Trade-off documented in docs/security.md. */
function sessionTokenStore(): TokenStore {
  let access: string | null = null;
  const read = (): string | null => {
    try { return sessionStorage.getItem(REFRESH_KEY); } catch { return null; }
  };
  return {
    getAccess: () => access,
    setAccess: (t) => { access = t; },
    getRefresh: read,
    setRefresh: (t) => {
      try {
        if (t) sessionStorage.setItem(REFRESH_KEY, t); else sessionStorage.removeItem(REFRESH_KEY);
      } catch { /* storage unavailable: the session simply will not survive a reload */ }
    },
  };
}

export const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ baseUrl, children }: { baseUrl: string; children: ReactNode }) {
  const queryClient = useQueryClient();
  const tokens = useMemo(sessionTokenStore, []);
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [status, setStatus] = useState<Status>("loading");

  const authLost = useRef<() => void>(() => undefined);
  authLost.current = () => { setUser(null); setStatus("anonymous"); queryClient.clear(); };

  const api = useMemo(
    () => createApi(createHttp({ baseUrl, tokens, onAuthLost: () => authLost.current() }), () => tokens.getRefresh()),
    [baseUrl, tokens],
  );

  useEffect(() => {
    let cancelled = false;
    async function bootstrap() {
      if (!tokens.getRefresh()) { setStatus("anonymous"); return; }
      try {
        const me = await api.auth.me();   // a 401 here triggers the client's single refresh using the stored refresh token
        if (!cancelled) { setUser(me); setStatus("authenticated"); }
      } catch {
        if (!cancelled) setStatus("anonymous");
      }
    }
    void bootstrap();
    return () => { cancelled = true; };
  }, [api, tokens]);

  const login = useCallback(async (email: string, password: string) => {
    await api.auth.login(email, password);
    const me = await api.auth.me();
    queryClient.clear();
    setUser(me);
    setStatus("authenticated");
  }, [api, queryClient]);

  const logout = useCallback(async () => {
    await api.auth.logout(tokens.getRefresh()).catch(() => undefined);
    queryClient.clear();
    setUser(null);
    setStatus("anonymous");
  }, [api, queryClient, tokens]);

  const value = useMemo<AuthState>(() => ({ status, user, api, login, logout }), [status, user, api, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
