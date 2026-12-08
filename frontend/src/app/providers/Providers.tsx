import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ApiError } from "../../api/http";
import { API_BASE_URL } from "../config/env";
import { ToastProvider } from "../../components/feedback/Toast";
import { AuthProvider } from "./AuthProvider";

function makeClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        // Client errors (4xx) will not succeed on retry; transient failures get a couple of attempts.
        retry: (count, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500) && count < 2,
        refetchOnWindowFocus: false,
      },
    },
  });
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(makeClient);
  return (
    <QueryClientProvider client={client}>
      <AuthProvider baseUrl={API_BASE_URL}><ToastProvider>{children}</ToastProvider></AuthProvider>
    </QueryClientProvider>
  );
}
