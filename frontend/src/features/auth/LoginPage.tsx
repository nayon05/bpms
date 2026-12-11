import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { z } from "zod";
import { ApiError } from "../../api/http";
import { useAuth } from "../../app/providers/AuthProvider";
import { Alert } from "../../components/feedback/Alert";
import { Field } from "../../components/forms/Field";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { homePath } from "../../lib/permissions";
import { safeRedirect } from "../../lib/redirect";

const schema = z.object({
  email: z.string().trim().min(3, "Enter your email").max(255),
  password: z.string().min(1, "Enter your password").max(256),
});
type FormValues = z.infer<typeof schema>;

export function LoginPage() {
  const { status, user, login, notice } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<FormValues>({ resolver: zodResolver(schema) });

  if (status === "authenticated") return <Navigate to={homePath(user)} replace />;

  async function onSubmit(values: FormValues) {
    setError(null);
    try {
      await login(values.email, values.password);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(safeRedirect(from), { replace: true });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Sign-in failed");
    }
  }

  return (
    <main className="mx-auto mt-16 max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="mb-4 text-xl font-semibold">Sign in</h1>
      {notice && !error && <div className="mb-3"><Alert kind="warning">{notice}</Alert></div>}
      {error && <div className="mb-3"><Alert kind="error">{error}</Alert></div>}
      <form onSubmit={(e) => void handleSubmit(onSubmit)(e)} noValidate>
        <Field id="email" label="Email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="username" aria-invalid={!!errors.email} aria-describedby={errors.email ? "email-error" : undefined} {...register("email")} />
        </Field>
        <Field id="password" label="Password" error={errors.password?.message}>
          <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!errors.password} aria-describedby={errors.password ? "password-error" : undefined} {...register("password")} />
        </Field>
        <Button type="submit" disabled={isSubmitting} className="w-full justify-center">{isSubmitting ? "Signing in…" : "Sign in"}</Button>
      </form>
      <p className="mt-3 text-xs text-slate-600">
        After several wrong passwords an account is locked for a few minutes. If you cannot sign in, wait a little or ask your administrator.
      </p>
    </main>
  );
}
