import { useState, type FormEvent } from "react";
import { useAuth } from "../../app/providers/AuthProvider";
import { Alert } from "../../components/feedback/Alert";
import { useToast } from "../../components/feedback/Toast";
import { Field } from "../../components/forms/Field";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { LIMITS } from "../../contract/generated";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { validatePasswordChange, type PasswordErrors, type PasswordForm } from "../../lib/users";

const EMPTY: PasswordForm = { current: "", next: "", confirm: "" };

/** Changing the password ends every session (the server revokes them all), so the person signs in again afterwards. */
export function ChangePasswordCard() {
  const api = useApi();
  const { logout } = useAuth();
  const toast = useToast();
  const [form, setForm] = useState<PasswordForm>(EMPTY);
  const [errors, setErrors] = useState<PasswordErrors>({});

  const change = useApiMutation<PasswordForm, void>({
    mutationFn: (f) => api.auth.changePassword(f.current, f.next),
    onSuccess: () => {
      setForm(EMPTY);                                    // the secrets must not linger in the page state
      toast.push("success", "Password changed. Please sign in again with the new password.");
      void logout();
    },
  });

  const set = (key: keyof PasswordForm, value: string) => setForm((p) => ({ ...p, [key]: value }));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validatePasswordChange(form);
    setErrors(found);
    if (Object.keys(found).length === 0) change.mutate(form);
  };

  return (
    <Card title="Change password">
      <form onSubmit={submit} className="space-y-2" aria-label="Change password" noValidate>
        <p className="text-sm text-slate-700">
          Use {LIMITS.passwordMinLength} to {LIMITS.passwordMaxLength} characters. You will be signed out everywhere afterwards.
        </p>
        {change.formError && <Alert kind="error">{change.formError}</Alert>}
        <Field id="pw-current" label="Current password" error={errors.current}>
          <Input id="pw-current" type="password" autoComplete="current-password" value={form.current} onChange={(e) => set("current", e.target.value)} aria-invalid={errors.current ? true : undefined} />
        </Field>
        <Field id="pw-new" label="New password" error={errors.next}>
          <Input id="pw-new" type="password" autoComplete="new-password" value={form.next} onChange={(e) => set("next", e.target.value)} aria-invalid={errors.next ? true : undefined} />
        </Field>
        <Field id="pw-confirm" label="Repeat the new password" error={errors.confirm}>
          <Input id="pw-confirm" type="password" autoComplete="new-password" value={form.confirm} onChange={(e) => set("confirm", e.target.value)} aria-invalid={errors.confirm ? true : undefined} />
        </Field>
        <Button type="submit" disabled={change.isPending}>{change.isPending ? "Changing…" : "Change password"}</Button>
      </form>
    </Card>
  );
}
