import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useState } from "react";
import { useToast } from "../components/feedback/Toast";
import { classify, describeError, fieldErrorsFromDetails, isErrorLike } from "../lib/apiErrors";

export interface ApiMutationOptions<TVars, TData> {
  mutationFn: (vars: TVars) => Promise<TData>;
  /** Query keys (prefixes) to refetch after success. */
  invalidate?: QueryKey[];
  successMessage?: string | ((data: TData, vars: TVars) => string);
  onSuccess?: (data: TData, vars: TVars) => void;
  /** Receives {field: message} for 422 responses so forms can mark the right inputs. */
  onFieldErrors?: (errors: Record<string, string>) => void;
  /** Keep the result in the mutation cache for this many ms (0 = drop it as soon as nothing observes it). Use 0 for secrets. */
  gcTime?: number;
}

/** useMutation + consistent error mapping: 422 -> field errors, everything else -> one banner message. */
export function useApiMutation<TVars, TData>(opts: ApiMutationOptions<TVars, TData>) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [formError, setFormError] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);

  const mutation = useMutation<TData, unknown, TVars>({
    mutationFn: opts.mutationFn,
    ...(opts.gcTime !== undefined ? { gcTime: opts.gcTime } : {}),
    onSuccess: async (data, vars) => {
      setFormError(null);
      setRequestId(null);
      await Promise.all((opts.invalidate ?? []).map((queryKey) => queryClient.invalidateQueries({ queryKey })));
      const msg = typeof opts.successMessage === "function" ? opts.successMessage(data, vars) : opts.successMessage;
      if (msg) toast.push("success", msg);
      opts.onSuccess?.(data, vars);
    },
    onError: (error) => {
      setRequestId(isErrorLike(error) ? ((error as { requestId?: string | null }).requestId ?? null) : null);
      if (isErrorLike(error) && classify(error) === "validation") {
        const fields = fieldErrorsFromDetails(error.details);
        opts.onFieldErrors?.(fields);
        setFormError(fields["_form"] ?? (Object.keys(fields).length > 0 ? "Please correct the highlighted fields." : describeError(error)));
      } else {
        setFormError(describeError(error));
      }
    },
  });

  return { ...mutation, formError, requestId, clearError: () => { setFormError(null); setRequestId(null); } };
}
