// Entry workflow HINTS derived from the generated backend contract. The server decides what is actually allowed.
import { WORKFLOW_TRANSITIONS } from "../contract/generated.ts";
import { can, type CurrentUser, type Permission } from "./permissions.ts";

export type EntryAction = (typeof WORKFLOW_TRANSITIONS)[number]["action"];
export type EntryStatus = (typeof WORKFLOW_TRANSITIONS)[number]["from"] | "DRAFT";

export interface ActionHint {
  action: EntryAction;
  to: string;
  permission: Permission;
  reasonRequired: boolean;
  editsValues: boolean;
}

export const ACTION_LABELS: Record<EntryAction, string> = {
  SUBMIT: "Submit",
  APPROVE: "Approve",
  RETURN: "Return to draft",
  CORRECT: "Correct",
  LOCK: "Lock",
  UNLOCK: "Unlock",
};

/** Actions the current user may attempt on an entry in `status` (permission-filtered, UI only). */
export function actionsFor(status: string, user: CurrentUser | null | undefined): ActionHint[] {
  return WORKFLOW_TRANSITIONS.filter((t) => t.from === status && can(user, t.permission as Permission)).map((t) => ({
    action: t.action,
    to: t.to,
    permission: t.permission as Permission,
    reasonRequired: t.reasonRequired,
    editsValues: t.editsValues,
  }));
}

export function canEditValues(status: string): boolean {
  return status === "DRAFT";
}
