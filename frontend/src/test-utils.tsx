import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import type { Api } from "./api/endpoints";
import { AuthContext, type AuthState } from "./app/providers/AuthProvider";
import { ToastProvider } from "./components/feedback/Toast";
import type { CurrentUser } from "./lib/permissions";

/** Component tests never touch the network: pass only the endpoint functions a screen uses. */
export function fakeApi(partial: Record<string, unknown> = {}): Api {
  return partial as unknown as Api;
}

export interface RenderOptions {
  user?: CurrentUser | null;
  api?: Api;
  route?: string;
  status?: AuthState["status"];
  login?: AuthState["login"];
  logout?: AuthState["logout"];
  /** Needed by screens that use data-router hooks such as useBlocker. */
  dataRouter?: boolean;
}

export function renderWithProviders(ui: ReactElement, opts: RenderOptions = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const auth: AuthState = {
    status: opts.status ?? (opts.user ? "authenticated" : "anonymous"),
    user: opts.user ?? null,
    api: opts.api ?? fakeApi(),
    login: opts.login ?? (async () => undefined),
    logout: opts.logout ?? (async () => undefined),
  };
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <AuthContext.Provider value={auth}>
          <ToastProvider>
            {opts.dataRouter ? (
              <RouterProvider router={createMemoryRouter([{ path: "*", element: ui }], { initialEntries: [opts.route ?? "/"] })} />
            ) : (
              <MemoryRouter initialEntries={[opts.route ?? "/"]}>{ui}</MemoryRouter>
            )}
          </ToastProvider>
        </AuthContext.Provider>
      </QueryClientProvider>,
    ),
  };
}
