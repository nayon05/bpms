import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { createCrossTabAuth, type CrossTabAuth } from "../../api/authSync";
import { AUTH_CSRF } from "../../contract/generated";
import { ToastProvider } from "../../components/feedback/Toast";
import { LoginPage } from "../../features/auth/LoginPage";
import { RequireAuth } from "../router/Guards";
import { AuthProvider, LEGACY_REFRESH_KEY, NOTICES, useAuth } from "./AuthProvider";

const ME = { id: 1, email: "op@example.test", pbs_id: 1, roles: ["PBS_OPERATOR"], permissions: [], scope: "PBS", scope_pbs_id: 1 };
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const denied = () => json(401, { error: { code: "unauthorized", message: "Invalid refresh token" } });

/** A fake server: `cookie` says whether this browser holds a live session cookie. */
function server(initial: { cookie: boolean }) {
  const state = { cookie: initial.cookie, access: 0 };
  const calls: { path: string; init: RequestInit | undefined }[] = [];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname.replace("/api/v1", "");
    calls.push({ path, init });
    const auth = (init?.headers as Record<string, string> | undefined)?.["Authorization"];
    if (path === "/auth/login") { state.cookie = true; return json(200, { access_token: `a${++state.access}`, token_type: "bearer", expires_in: 900 }); }
    if (path === "/auth/refresh") return state.cookie ? json(200, { access_token: `a${++state.access}`, token_type: "bearer", expires_in: 900 }) : denied();
    if (path === "/auth/logout") { state.cookie = false; return new Response(null, { status: 204 }); }
    if (path === "/auth/me") return auth && state.cookie ? json(200, ME) : json(401, { error: { code: "unauthorized", message: "Not authenticated" } });
    return json(404, { error: { code: "not_found", message: "x" } });
  });
  return { state, calls, fetchMock };
}

/** Several "tabs" in one test: a shared bus that delivers to every other subscriber, like BroadcastChannel. */
function bus() {
  const members: Set<(e: { data: unknown }) => void>[] = [];
  return (): CrossTabAuth => {
    const mine = new Set<(e: { data: unknown }) => void>();
    members.push(mine);
    return createCrossTabAuth({
      openChannel: () => {
        const mine = new Set<(e: { data: unknown }) => void>();
        members.push(mine);
        return {
          postMessage: (m) => { for (const o of members) if (o !== mine) for (const l of o) l({ data: m }); },
          addEventListener: (_t, l) => { mine.add(l); },
          removeEventListener: (_t, l) => { mine.delete(l); },
          close: () => { mine.clear(); },
        };
      },
    });
  };
}

function Probe({ name }: { name: string }) {
  const { status, notice, logout, api } = useAuth();
  return (
    <div data-testid={name}>
      <span>{`${name}:${status}`}</span>
      <span>{`${name}-notice:${notice ?? ""}`}</span>
      <button onClick={() => void logout()}>{`${name} sign out`}</button>
      <button onClick={() => void api.auth.me().catch(() => undefined)}>{`${name} call`}</button>
    </div>
  );
}

function Tab({ name, crossTab }: { name: string; crossTab?: CrossTabAuth }) {
  return (
    <QueryClientProvider client={new QueryClient()}>
      <AuthProvider baseUrl="http://localhost/api/v1" crossTab={crossTab}><Probe name={name} /></AuthProvider>
    </QueryClientProvider>
  );
}

let setItem: ReturnType<typeof vi.spyOn>;
beforeEach(() => { sessionStorage.clear(); localStorage.clear(); setItem = vi.spyOn(Storage.prototype, "setItem"); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("AuthProvider (B4 HttpOnly refresh cookie)", () => {
  it("restores a session from the cookie on load: the refresh sends the CSRF header and credentials, and nothing is stored", async () => {
    const s = server({ cookie: true });
    vi.stubGlobal("fetch", s.fetchMock);
    render(<Tab name="t" />);
    expect(await screen.findByText("t:authenticated")).toBeInTheDocument();
    const refresh = s.calls.find((c) => c.path === "/auth/refresh");
    expect(refresh?.init?.body).toBeUndefined();
    expect(refresh?.init?.credentials).toBe("same-origin");
    expect((refresh?.init?.headers as Record<string, string>)[AUTH_CSRF.header]).toBe(AUTH_CSRF.value);
    expect(s.calls.find((c) => c.path === "/auth/me")?.init?.credentials).toBe("omit");
    expect(setItem).not.toHaveBeenCalled();
  });

  it("is anonymous without a cookie and never writes a token to sessionStorage or localStorage, even after signing in", async () => {
    const s = server({ cookie: false });
    vi.stubGlobal("fetch", s.fetchMock);
    let api!: ReturnType<typeof useAuth>;
    function Grab() { api = useAuth(); return null; }
    render(<QueryClientProvider client={new QueryClient()}><AuthProvider baseUrl="http://localhost/api/v1"><Grab /><Probe name="t" /></AuthProvider></QueryClientProvider>);
    expect(await screen.findByText("t:anonymous")).toBeInTheDocument();
    await act(() => api.login("op@example.test", "a long enough password"));
    expect(screen.getByText("t:authenticated")).toBeInTheDocument();
    expect(setItem).not.toHaveBeenCalled();
    expect(sessionStorage.length + localStorage.length).toBe(0);
  });

  it("removes a pre-B4 refresh token from storage, never sends it, and asks the person to sign in again", async () => {
    sessionStorage.setItem(LEGACY_REFRESH_KEY, "legacy-token-value");
    localStorage.setItem(LEGACY_REFRESH_KEY, "legacy-token-value");
    const s = server({ cookie: false });
    vi.stubGlobal("fetch", s.fetchMock);
    render(<Tab name="t" />);
    expect(await screen.findByText("t:anonymous")).toBeInTheDocument();
    expect(screen.getByText(`t-notice:${NOTICES.upgraded}`)).toBeInTheDocument();
    expect(sessionStorage.getItem(LEGACY_REFRESH_KEY)).toBeNull();
    expect(localStorage.getItem(LEGACY_REFRESH_KEY)).toBeNull();
    expect(s.calls.some((c) => String(c.init?.body ?? "").includes("legacy-token-value"))).toBe(false);
  });

  it("signing out in one tab signs out every other tab", async () => {
    const s = server({ cookie: true });
    vi.stubGlobal("fetch", s.fetchMock);
    const tab = bus();
    render(<><Tab name="a" crossTab={tab()} /><Tab name="b" crossTab={tab()} /></>);
    expect(await screen.findByText("a:authenticated")).toBeInTheDocument();
    expect(await screen.findByText("b:authenticated")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "a sign out" }));
    await waitFor(() => expect(screen.getByText("b:anonymous")).toBeInTheDocument());
    expect(screen.getByText("a:anonymous")).toBeInTheDocument();
    expect(screen.getByText(`b-notice:${NOTICES.signedOutElsewhere}`)).toBeInTheDocument();
  });

  it("a refresh refused in one tab ends the session in every tab with a session-expired message", async () => {
    const s = server({ cookie: true });
    vi.stubGlobal("fetch", s.fetchMock);
    const tab = bus();
    render(<><Tab name="a" crossTab={tab()} /><Tab name="b" crossTab={tab()} /></>);
    expect(await screen.findByText("b:authenticated")).toBeInTheDocument();
    s.state.cookie = false;                                  // the server revoked the session (expired, reuse, admin)
    await userEvent.click(screen.getByRole("button", { name: "a call" }));
    await waitFor(() => expect(screen.getByText("a:anonymous")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("b:anonymous")).toBeInTheDocument());
    expect(screen.getByText(`a-notice:${NOTICES.expired}`)).toBeInTheDocument();
    expect(screen.getByText(`b-notice:${NOTICES.expired}`)).toBeInTheDocument();
  });

  it("an expired session redirects a protected page to the sign-in page, which says why", async () => {
    const s = server({ cookie: true });
    vi.stubGlobal("fetch", s.fetchMock);
    function Page() { const { api } = useAuth(); return <button onClick={() => void api.auth.me().catch(() => undefined)}>load</button>; }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthProvider baseUrl="http://localhost/api/v1">
          <ToastProvider>
            <MemoryRouter initialEntries={["/home"]}>
              <Routes>
                <Route path="/login" element={<LoginPage />} />
                <Route path="/home" element={<RequireAuth><Page /></RequireAuth>} />
              </Routes>
            </MemoryRouter>
          </ToastProvider>
        </AuthProvider>
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "load" }));
    s.state.cookie = false;
    await userEvent.click(screen.getByRole("button", { name: "load" }));
    expect(await screen.findByText(NOTICES.expired)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("under React StrictMode with the real browser wiring (no injection), sign-out still reaches the other tab", async () => {
    // Regression (found by the real-browser e2e run): StrictMode's unmount/remount used to close the BroadcastChannel for good.
    const registry = new Set<FakeChannel>();
    class FakeChannel {
      private listeners = new Set<(e: { data: unknown }) => void>();
      readonly name: string;
      constructor(name: string) { this.name = name; registry.add(this); }
      postMessage(data: unknown) { for (const c of registry) if (c !== this && c.name === this.name) for (const l of c.listeners) l({ data }); }
      addEventListener(_t: string, l: (e: { data: unknown }) => void) { this.listeners.add(l); }
      removeEventListener(_t: string, l: (e: { data: unknown }) => void) { this.listeners.delete(l); }
      close() { this.listeners.clear(); registry.delete(this); }
    }
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const s = server({ cookie: true });
    vi.stubGlobal("fetch", s.fetchMock);
    render(<StrictMode><Tab name="a" /><Tab name="b" /></StrictMode>);
    expect(await screen.findByText("a:authenticated")).toBeInTheDocument();
    expect(await screen.findByText("b:authenticated")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "a sign out" }));
    await waitFor(() => expect(screen.getByText("b:anonymous")).toBeInTheDocument());
    expect(screen.getByText(`b-notice:${NOTICES.signedOutElsewhere}`)).toBeInTheDocument();
  });
});
