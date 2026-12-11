import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { browserCrossTabAuth, type AuthEvent, type CrossTabAuth } from "../../api/authSync";
import { createApi, type Api } from "../../api/endpoints";
import { createHttp, memoryTokenStore } from "../../api/http";
import type { CurrentUser } from "../../lib/permissions";

type Status = "loading" | "authenticated" | "anonymous";

export interface AuthState {
  status: Status;
  user: CurrentUser | null;
  api: Api;
  login(email: string, password: string): Promise<void>;
  logout(): Promise<void>;
  /** Why the person is looking at the sign-in page (session expired, signed out elsewhere, sign-in upgraded), or null. */
  notice?: string | null;
}

/** Where the pre-B4 client kept the refresh token. Read once only to remove it (force re-login); never used. */
export const LEGACY_REFRESH_KEY = "bpms.refresh";

export const NOTICES = {
  expired: "Your session has expired. Please sign in again.",
  signedOutElsewhere: "You were signed out in another tab or window. Please sign in again.",
  upgraded: "Sign-in has been upgraded for security. Please sign in again.",
} as const;

/** Removes any pre-B4 refresh token from browser storage; true when one was found (the person must sign in again). */
export function clearLegacyRefreshToken(): boolean {
  let found = false;
  for (const store of [() => sessionStorage, () => localStorage]) {
    try {
      const s = store();
      if (s.getItem(LEGACY_REFRESH_KEY) !== null) {
        found = true;
        s.removeItem(LEGACY_REFRESH_KEY);
      }
    } catch { /* storage unavailable: nothing to clear */ }
  }
  return found;
}

export const AuthContext = createContext<AuthState | null>(null);

/**
 * Access token: memory only. Refresh token: HttpOnly cookie (B4), invisible to this code. On load the server is asked for
 * a session (the browser sends the cookie if there is one); tabs share the cookie, so sign-in and sign-out are mirrored
 * to the other tabs and refreshes are serialised across them (api/authSync.ts).
 */
export function AuthProvider({ baseUrl, children, crossTab: injected }: { baseUrl: string; children: ReactNode; crossTab?: CrossTabAuth }) {
  const queryClient = useQueryClient();
  const tokens = useMemo(memoryTokenStore, []);
  const crossTab = useMemo(() => injected ?? browserCrossTabAuth(), [injected]);
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [status, setStatus] = useState<Status>("loading");
  const [notice, setNotice] = useState<string | null>(null);
  const statusRef = useRef<Status>("loading");
  statusRef.current = status;

  const authLost = useRef<() => void>(() => undefined);
  authLost.current = () => {
    const wasSignedIn = statusRef.current === "authenticated";
    setUser(null);
    setStatus("anonymous");
    queryClient.clear();
    if (wasSignedIn) {
      setNotice(NOTICES.expired);
      crossTab.announce({ type: "session-expired" });
    }
  };

  const http = useMemo(
    () => createHttp({ baseUrl, tokens, onAuthLost: () => authLost.current(), crossTab }),
    [baseUrl, tokens, crossTab],
  );
  const api = useMemo(() => createApi(http), [http]);

  const bootstrap = useCallback(async (isCancelled: () => boolean) => {
    try {
      const me = await api.auth.me();   // no access token yet: the 401 triggers ONE cookie refresh, then the retry
      if (!isCancelled()) { setUser(me); setStatus("authenticated"); }
    } catch {
      if (!isCancelled()) { setUser(null); setStatus("anonymous"); }
    }
  }, [api]);

  useEffect(() => {
    let cancelled = false;
    if (clearLegacyRefreshToken()) setNotice(NOTICES.upgraded);
    void bootstrap(() => cancelled);
    return () => { cancelled = true; };
  }, [bootstrap]);

  // Another tab signed in (the shared cookie now belongs to that session) or out (the cookie is gone): follow it.
  useEffect(() => {
    const onEvent = (event: AuthEvent) => {
      if (event.type === "signed-in") {
        http.clearSession();              // never keep acting as a previous account with a still-valid access token
        queryClient.clear();
        setStatus("loading");
        setNotice(null);
        void bootstrap(() => false);
        return;
      }
      if (statusRef.current !== "authenticated") return;
      http.clearSession();
      queryClient.clear();
      setUser(null);
      setStatus("anonymous");
      setNotice(event.type === "signed-out" ? NOTICES.signedOutElsewhere : NOTICES.expired);
    };
    return crossTab.subscribe(onEvent);   // the channel stays open exactly while subscribed (StrictMode-safe)
  }, [crossTab, http, queryClient, bootstrap]);

  const login = useCallback(async (email: string, password: string) => {
    await api.auth.login(email, password);
    const me = await api.auth.me();
    queryClient.clear();
    setUser(me);
    setStatus("authenticated");
    setNotice(null);
    crossTab.announce({ type: "signed-in" });
  }, [api, queryClient, crossTab]);

  const logout = useCallback(async () => {
    await api.auth.logout().catch(() => undefined);
    queryClient.clear();
    setUser(null);
    setStatus("anonymous");
    setNotice(null);
    crossTab.announce({ type: "signed-out" });
  }, [api, queryClient, crossTab]);

  const value = useMemo<AuthState>(() => ({ status, user, api, login, logout, notice }), [status, user, api, login, logout, notice]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
