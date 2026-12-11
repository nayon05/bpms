# User manuals

One manual per role, shown to the signed-in user under **Help** in the application. Each user receives only the manual of their own
role, from `GET /api/v1/help/manual` (see `docs/api-guide.md`); the manuals are not part of the frontend bundle.

The manuals live with the API that serves them: `backend/app/features/help/manuals/<role>.md`.

In the application: **Help** at the bottom of the left menu (also in the collapsed menu and the mobile drawer; hidden while a
temporary password must be changed) opens `/help` (`frontend/src/features/help/HelpPage.tsx`, loaded on demand). It shows the
manual title and role, a table of contents, the sections, a search over the sections already received, and "Back to dashboard"
(the user's landing page). Links inside a manual are clickable only for pages the user may open; the server's fallback
(`not_available`, `no_single_role`) is shown as a plain message.

| Role | File | Status |
|---|---|---|
| SUPER_ADMIN | `super-admin.md` | written 2026-12-11 |
| REB_ADMIN | `reb-admin.md` | written 2026-12-11 |
| REB_OPERATOR | `reb-operator.md` | written 2026-12-11 |
| REB_REPORT_VIEWER | `reb-report-viewer.md` | written 2026-12-11 |
| PBS_ADMIN | `pbs-admin.md` | written 2026-12-11 |
| PBS_OPERATOR | `pbs-operator.md` | written 2026-12-11 |
| PBS_REPORT_VIEWER | `pbs-report-viewer.md` | written 2026-12-11 |

Every role has a manual. If a file were missing, that role would see "not available" under Help, never another role's manual, and `npm run check:manuals` would fail.

## Format

A restricted Markdown subset, described at the top of `backend/app/features/help/manual.py`. Anything outside it fails the tests, so
the manual never reaches a user half-broken.

- One `# Title`, then `<!-- role: ROLE -->`, then `##` and `###` sections.
- Under a section heading: `<!-- route: /path -->` names the page it documents; `<!-- requires: perm[, perm] -->` shows the section
  only to an account holding ANY of them. A hidden `##` hides its `###` sections.
- Paragraphs, one-line list items (no nesting), tables, `> notes`, **bold**, `code`, and links to app routes only. No HTML, no images.

## Writing rules

- Document only what the role can do. Take every page name, button, label and message from the page's source code.
- Every page the role can open in the menu needs exactly one section with the menu's rule as `requires` (for example
  `<!-- requires: entries:read -->` for Entry review); `/profile` and `/help` may also be documented.
- Actions inside a page that need a further permission (approve, lock, promote, manage...) go in their own section with `requires`.
- Describe limits that administrators can change (PBS admin delegation, report-viewer grants, the statuses reports count) as
  configurable, never as fixed values.

## Checks

- `cd backend; uv run pytest tests/unit/test_help_manuals.py` parses every manual and checks that each names only permissions its role holds.
- `cd frontend; npm run check:manuals` (also part of `npm run check:docs`) checks every manual against the menu (`NAV_ITEMS`) and the
  role contract: one section per page the role can open, none for pages it cannot, correct `requires`, and links only to pages it can
  open. Roles still to be written are listed in `PENDING_MANUALS` (`frontend/src/lib/manualCheck.ts`), which must end up empty.
