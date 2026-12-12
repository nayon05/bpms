# REB Admin manual
<!-- role: REB_ADMIN -->

This manual is for the **REB admin** role. A REB admin works for BREB across every PBS: you maintain the master data and feeder assignments, review and approve entries, review data flags, run forecast training and prepare target definitions, and manage the accounts of PBS staff and REB operators and report viewers.

Your account belongs to BREB, has no PBS of its own and sees every PBS. Some settings (schedules, global policies, model promotion, target approval, the audit log) are kept for Super Admins.

## Your role at a glance

| You can | You cannot |
|---|---|
| Read every PBS's entries, reports, flags and forecasts | Enter or submit hourly values |
| Approve, return, correct and lock entries | Unlock locked entries |
| Maintain Zones, PBS, Grids, Feeders and feeder assignments | Administer schedules or the holiday calendar |
| Review (confirm or dismiss) data flags | Promote models or approve target definitions |
| Request training and create or edit draft target definitions | Change global policies or read the audit log |
| Manage PBS staff, REB operator and report viewer accounts, and grant PBS to report viewers | Manage Super Admin or REB admin accounts |

## Signing in and out

### Signing in

1. Open the BPMS address your administrator gave you.
2. Enter your **Email** and **Password**.
3. Select **Sign in**.

After signing in you land on the first page of the menu that your role may open: the **Forecast dashboard**.

> After several wrong passwords an account is locked for a few minutes. If you cannot sign in, wait a little or ask a Super Admin.

### A temporary password

When an administrator creates your account or resets your password, you receive a temporary password. After signing in with it, only the **Profile** page is available, with the notice "Change your temporary password to continue".

1. Under **Change password**, enter the temporary password as **Current password**.
2. Enter your own password in **New password** and again in **Repeat the new password**. Use 12 to 128 characters.
3. Select **Change password**.
4. You are signed out everywhere. Sign in again with the new password.

### Signing out

Select **Sign out** at the top right of the page (on a narrow screen it is the arrow icon next to your initials). Signing out in one tab signs you out in every tab of that browser.

> **On a shared office computer, always select Sign out before you leave.** Closing the tab or the browser does NOT sign you out: the next person who opens BPMS on that computer would be signed in as you.

### Staying signed in and session expiry

- You stay signed in when you reload the page, open BPMS in another tab, or close and reopen the browser, until you sign out or the session ends.
- A session ends when you sign out, when you change your password, when an administrator resets your password or deactivates your account, when you end it from **Signed-in devices**, or when it reaches its time limit.
- When a session has ended, the next action takes you to the sign-in page with the message "Your session has expired. Please sign in again." Every open tab of that browser does the same. Sign in again; work you had not saved is not kept.
- The first time you open BPMS after the sign-in upgrade, you see "Sign-in has been upgraded for security. Please sign in again." This happens once.

## Finding your way around

The left menu shows only the pages your role may open, in groups:

| Group | Pages |
|---|---|
| Forecasting | Forecast dashboard, Zone forecast, Models, Training runs, Target definitions, Pipeline status |
| Operations | Map, Entry review, Reports, Data flags |
| Master data | Zones, PBS, Grids, Feeders, Feeder assignments |
| System | Users |

- Select a group name to fold or unfold it. The group of the page you are on always opens.
- Select the sidebar icon at the top left (**Collapse sidebar**) to shrink the menu to icons; point at an icon to see the page name. Select the same icon (**Expand sidebar**) to expand it again.
- On a phone or a narrow window, open the menu with the menu button at the top left, and close it with the close button, by tapping outside it, or by choosing a page.
- The bar at the top shows the group and the page you are on.
- Select your initials at the top right to open your **Profile**; on a wide screen your email, role and data scope are shown next to them.
- The bell next to your initials shows work waiting for you that your role can act on, if any, built from live data. A number on the bell counts the notifications you have not read; select one to open its page, or select **Mark all as read**. Read status is remembered on that device only.
- Select **Help** to open this manual.

If a yellow notice about the business timezone appears at the top of every page, tell a Super Admin: times are shown in Asia/Dhaka time.

## Your profile
<!-- route: /profile -->

The **Profile** page shows your **Email**, your role, and your **Data scope** (all PBS organizations).

- **Change password**: change your password at any time (see "A temporary password" for the steps). You are signed out everywhere afterwards.
- **Signed-in devices**: every browser that is signed in to your account. Select **Sign out** next to a device to end its session, or **Sign out all other devices**. A device that was signed out may keep working for a few minutes.
- **Permissions**: the permissions of your account. The menu follows them, but the server checks every request independently.

If you do not recognise a device in the list, sign it out, change your password and tell a Super Admin.

## Forecast dashboard
<!-- route: /forecast -->
<!-- requires: forecast:read -->

The [Forecast dashboard](/forecast) shows the demand forecast of one PBS.

1. Choose the **PBS**.
2. Choose a **Horizon** (how many hours ahead) or **All horizons**.
3. Read the cards:

| Card | What it tells you |
|---|---|
| Feeder models | How many feeders of this PBS have an active model, and for which target definition |
| Last forecast | When the latest forecast was made |
| Input data quality | Whether recent data had gaps or delays when the forecast was made |
| Actual vs forecast | Actual demand against the forecast, as a chart and a table |
| Forecast values | The latest forecast for each horizon, with its status and the forecast of each feeder of this PBS |
| Accuracy of past forecasts (last 14 days) | How close past forecasts were to actual demand |

The PBS forecast is the sum of the forecasts of the feeders assigned to this PBS in each hour. If a feeder moved to another PBS, its forecast counts for the PBS it was assigned to in that hour. Each hour is **Complete** (every feeder has a forecast: the PBS total), **Partial** (some feeders have none: the value adds up only the feeders that do and is **not** a PBS total; the missing feeders are listed) or **Missing** (no value; never zero). The chart draws only complete hours. No forecast range is shown: feeder ranges cannot be added up into a valid PBS range. Accuracy is measured on complete hours only.

If **Input data quality** reports missing or late data, the forecast may be less reliable. A forecast is never a guarantee; read it together with its accuracy.

## Zone forecast
<!-- route: /forecasting/zones -->
<!-- requires: forecast:zone_read -->

The [Zone forecast](/forecasting/zones) adds up the hourly forecasts of the PBS of one Zone. Each PBS forecast is the sum of the feeders assigned to that PBS in that hour.

1. Choose a **Zone**.
2. Choose a **Target definition**, a **Forecast date** and a **Lead time** (how many hours before each hour the feeder forecasts were made; 1 hour unless you change it). Every feeder is counted with the forecast made at that same lead time.
3. Read the **Hourly** table. Each hour has its own status:

| Status | What it means |
|---|---|
| Complete | Every expected feeder of the Zone's PBS has a forecast: the value is the Zone total |
| Partial | Some feeders have no forecast: the value adds up only the feeders that do, and is **not** a Zone total. The missing feeders and their PBS are listed |
| Missing | No feeder has a forecast for that hour: there is no value. A missing forecast is never counted as zero |

**Feeders with a forecast** shows how many feeders were added up out of how many were expected (the active feeders assigned to the Zone's PBS in that hour). **PBS (own status)** shows each PBS's own status and value; they add up to the Zone value. The **Daily** tab explains why there is no daily Zone figure: forecasts are hourly MW values, and MW values are never added up into a daily figure.

If the target definition is not APPROVED, the values are not official demand forecasts. A forecast is never a guarantee.

## BREB forecast
<!-- route: /forecasting/breb -->
<!-- requires: forecast:zone_read -->

The [BREB forecast](/forecasting/breb) is the sum of all PBS forecasts: every feeder forecast is counted once, under the PBS the feeder was assigned to in that hour.

1. Choose a **Target definition**, a **Forecast date** and a **Lead time** (1 hour unless you change it).
2. Read the hourly table. Each hour is **Complete** (the BREB total), **Partial** (some feeders have no forecast: **not** a BREB total; the missing feeders and their PBS are listed) or **Missing** (no value; never zero). **Zones (own status)** shows each Zone's own status and value; they add up to the BREB value.

A feeder without a PBS assignment in an hour counts in no total. There is no daily BREB figure: forecasts are hourly MW values. If the target definition is not APPROVED, the values are not official demand forecasts.

## Grid forecast
<!-- route: /forecasting/grids -->
<!-- requires: forecast:grid_read -->

The [Grid forecast](/forecasting/grids) adds up the hourly forecasts of the feeders of one Grid. Each feeder has its own forecast model; PBS forecasts are never used.

1. Choose a **Grid**.
2. Choose a **Target definition**, a **Forecast date** and a **Lead time** (how many hours before each hour the feeder forecasts were made; 1 hour unless you change it). Every feeder is counted with the forecast made at that same lead time.
3. Read the hourly table. Each hour has its own status:

| Status | What it means |
|---|---|
| Complete | Every expected feeder of the Grid has a forecast: the value is the Grid total |
| Partial | Some feeders have no forecast: the value adds up only the feeders that do, and is **not** a Grid total. The missing feeders are listed |
| Missing | No feeder has a forecast for that hour: there is no value. A missing forecast is never counted as zero |

The expected feeders are the active feeders of the Grid that are assigned to a PBS in that hour. An inactive feeder counts only in an hour for which it has a forecast. A feeder without a PBS assignment in an hour counts in no total at all; its forecast is listed under **Forecasts of unassigned feeders were left out**. A Grid and a PBS are two views of the same feeders: never add Grid totals to PBS totals. **Feeder values (MW)** shows each feeder's forecast that went into the hour. There is no daily Grid figure: forecasts are hourly MW values.

Grid forecasts appear only once feeder models have been trained and promoted. If the target definition is not APPROVED, the values are not official demand forecasts. A forecast is never a guarantee.

## Models
<!-- route: /forecasting/models -->
<!-- requires: forecast:read -->

[Models](/forecasting/models) lists the forecast models. Filter by **PBS** and **Status** (CANDIDATE, ACTIVE, ARCHIVED, REJECTED) and select **Details** to see how a model was evaluated. Training creates a CANDIDATE; only an ACTIVE model produces forecasts. Models are trained per feeder; earlier PBS models are kept as history but no longer produce forecasts. Evaluation figures come from tests on historical data and are not a guarantee.

## Training runs
<!-- route: /forecasting/training -->
<!-- requires: forecast:read -->

[Training runs](/forecasting/training) shows the background jobs that train models, with their status, outcome and duration. Filter by **PBS** and **Status**. Training always produces a candidate model, which is promoted separately.

### Requesting a training run
<!-- requires: forecast:train -->

1. Select **Request training**.
2. Choose the **Feeder** (models are trained per feeder; PBS, Zone, Grid and BREB forecasts add up feeder forecasts), the **Target definition (approved only)** and the **Model**.
3. Optionally limit the history with **History from (optional)** and **History to (optional)**, and open **Advanced evaluation settings (optional)**; blank fields use the server defaults.
4. Select **Queue training** and follow the run in the list.

Training is blocked until a target definition is approved, and new training fails while no holiday calendar coverage is declared.

## Target definitions
<!-- route: /forecasting/targets -->
<!-- requires: forecast:read -->

[Target definitions](/forecasting/targets) states exactly what "demand" means for forecasting. No model can be trained until one is approved.

- The **Definitions** tab lists each definition with its formula and **Status** (DRAFT, APPROVED, RETIRED).
- The **Data quality** tab shows how complete the data behind a definition is: choose the **Definition**, a **PBS**, **From** and **To**, then select **Show data quality**.

### Preparing a draft definition
<!-- requires: forecast:target_manage -->

1. Select **New definition**.
2. Enter a **Name** and a **Description** of at least 10 characters (what is measured, by whom, where the figure comes from).
3. Under **How is demand obtained?**, select **Use the official demand formula** (local generation + received from grid + load shed + loss).
4. Answer **How are feeder values combined into one PBS value?** and choose the **Entry statuses whose values may be used**.
5. Select **Save draft**. Check its **Data quality** before asking for approval.

A draft can be changed with **Edit** or removed with **Delete**. An approved definition never changes: select **New version** to prepare a changed copy. A definition may not read the stored demand column; use the official formula.

## Pipeline status
<!-- route: /forecasting/status -->
<!-- requires: forecast:train -->

[Pipeline status](/forecasting/status) shows whether the forecasting background work is healthy:

- **Alerts** raised by the monitoring ("No alerts are currently raised." when all is well).
- **Workers**: the background processes. If no worker has reported, queued and scheduled work will not run.
- Figures such as **Jobs ready to run**, **Failed jobs, last 24 h**, **Last successful training**, **Last successful forecast** and **Last data-flag scan**.
- **Model drift monitoring**: whether active models still forecast as well as when they were evaluated. Drift is an alert only; nothing is retrained automatically.

Report persistent alerts or a missing worker to the system administrator.

## Map
<!-- route: /map -->
<!-- requires: master_data:read -->

The [Map](/map) shows PBS offices and service areas and Grid sites and boundaries where they are recorded. Nothing is estimated: a place without a recorded, valid location is not drawn.

- Filter by **Zone** or search by **Name, code, district or upazila**.
- Tick **Only what is in the current map view** to limit the table to the visible area.
- Turn **Layers** on or off: PBS offices, PBS service areas, Grid sites, Grid site boundaries (not coverage).
- **Fit to data** zooms to everything that is drawn.

A grid site boundary is not the area a grid supplies: being close on the map says nothing about electrical connection.

## Entry review
<!-- route: /entries/review -->
<!-- requires: entries:read -->

Use [Entry review](/entries/review) to check entries over a period and follow their workflow status.

### Finding entries

1. Choose filters: **Zone** (then **PBS** lists that Zone's PBS), **PBS**, **Grid**, **Feeder** (the chosen Grid's feeders), **Hour** and **Up to hour**, **Status**, and the **From** and **To** dates (at most 31 days). **Hour** picks one clock hour of every day in the range, **Up to hour** widens it to a range, **Whole day** removes it. You can choose any PBS.
2. The table lists each entry with its date, period, feeder, the four measures, the calculated **Demand*** and its **Status**.
3. Use the page controls under the table to move between pages.

### Entry statuses

| Status | Meaning |
|---|---|
| DRAFT | Saved but not yet submitted; still editable on Hourly entry |
| SUBMITTED | Waiting for approval |
| APPROVED | Approved by a different person than the submitter |
| CORRECTED | Changed after approval, with a reason; needs approval again |
| LOCKED | Closed; no further changes except an unlock by a Super Admin |

Which statuses count in reports is set by the eligibility policy (see Reports).

### Viewing the history of an entry

Select **History** on any entry to see every change: who made it, when, the old and new values, and any reason (a late-entry, return, correction or unlock reason).

### Approving and returning entries
<!-- requires: entries:approve -->

> Rule: an entry must be approved by a different person than the one who submitted it. A corrected entry must also be approved by someone other than the person who corrected it.

1. Filter **Status** to SUBMITTED (or CORRECTED).
2. Check the values. Use **History** when in doubt.
3. Select **Approve** on the entry and confirm, or tick several entries and select **Approve (n of m)**. Entries the rule does not allow you to approve fail and are listed with the reason; ask a colleague to approve those.
4. To send a SUBMITTED entry back, select **Return to draft** and write a **Reason**. The entry becomes a DRAFT again and the reason appears in its history.

Actions that need a reason are done one entry at a time, never in bulk.

### Correcting an approved entry
<!-- requires: entries:correct -->

1. Select **Correct** on an APPROVED or CORRECTED entry.
2. Under **New values (change at least one)**, change the measures that are wrong. Demand is recalculated by the server.
3. Write a **Reason**. It is recorded with the revision and in the audit trail.
4. Select **Correct**. The entry becomes CORRECTED and needs approval again by someone other than you.

The old values are never lost: every correction is kept in the entry's history.

### Locking entries
<!-- requires: entries:lock -->

Select **Lock** on an APPROVED or CORRECTED entry (or tick several and select **Lock (n of m)**) to close it. A LOCKED entry cannot be corrected; only a Super Admin can unlock it.

## Reports
<!-- route: /reports -->
<!-- requires: reports:read -->

Use [Reports](/reports) to read the measured values. You can report on every PBS. Choose a tab:

| Tab | What it shows |
|---|---|
| PBS / Grid / Zone | Values by PBS, Grid, Zone or Feeder (**Report on**); **Detail** Daily (average, maximum, peak demand), Monthly, Hourly or Whole period (one row each for the whole date range) |
| Time of use | Values by tariff band (peak, off-peak, super off-peak) for each PBS, Grid, Zone or Feeder; **Breakdown** Whole period, By day, By month or By hour of day |
| Completeness | How many of the expected values were entered, grouped by PBS, Grid or Zone |
| Missing data | Feeder-days with missing periods |
| Data quality | Data quality by PBS |
| Late entries | For each PBS and day: entries, how many were first recorded late, the late share, late edits and the latest late reasons. Counts every status unless you tick some. Entries recorded before lateness was tracked are shown as not judged and left out of the share |

### Running a report

1. Choose the tab.
2. Choose the **From** and **To** dates. The page tells you if the range is too long for the chosen detail.
3. Optionally tick **Entry statuses to include**. With nothing ticked, the statuses of the eligibility policy in force are used (the page names them).
4. Optionally narrow the report with **Zone**, **PBS**, **Grid** and **Feeder**. Choosing a Zone limits the PBS list to that Zone; choosing a Grid limits the feeder list to that Grid. The filters combine: for example a Grid report for one Zone shows only the feeders of that Zone's PBS.
5. Optionally choose **Hour** and **Up to hour** to see only those clock hours (Asia/Dhaka time of the period start; an end before the start runs past midnight). Averages, maximums and completeness then cover those hours only, and the highest demand is labelled **Highest in selected hours**, because it is not the day's peak demand.
6. Read the table. **Clear filters** removes the place and hour filters. The page address keeps every filter, so you can bookmark a report or send its link; a person who opens the link sees only what they may read.

### Exporting reports

- **Download visible rows (CSV)** saves only the rows shown on the current page.
- **Download full report (Excel)**, **(PDF)** and **(CSV)** are on every tab and cover every row for the selected period and filters, not only the page shown.
- A full download can hold up to 200,000 rows in CSV, 20,000 in Excel and 5,000 in PDF. Above that you are asked to narrow the dates or filters.
- The file lists the filters you chose, the data your account may read and the caveats; in Excel they are also on the **About** sheet. Every full download is recorded in the audit log.

## Data flags
<!-- route: /anomalies -->
<!-- requires: reports:read -->

[Data flags](/anomalies) lists values that look unusual, found by an automatic scan. A flag is a prompt to check a value, not proof that it is wrong: a value can be unusual and still be correct (a real outage, a holiday).

- **Kind**: "Unusual value" (much higher or lower than usual) or "Repeated value" (the same value for a long time).
- Filter by **Status** (Open, Dismissed, Confirmed, All), **Kind**, **Measure**, **From** and **To**. Flags of every PBS are listed; use **PBS** to narrow them.

### Reviewing a flag
<!-- requires: anomalies:review -->

1. Select **Review** on an open flag.
2. Choose the **Decision**: **Confirm** when the value looks wrong and needs attention, or **Dismiss** when the value is fine (for example a real outage or a holiday).
3. Add a **Note** and select **Save decision**.

A decision is final and is recorded in the audit log with your name. Confirming a flag does not change the entry: a wrong value is corrected through the normal entry workflow.

## Zones
<!-- route: /admin/zones -->
<!-- requires: master_data:read -->

[Zones](/admin/zones) lists the Zones by **Code** and **Name**. Search by code or name.

## PBS
<!-- route: /admin/pbs -->
<!-- requires: master_data:read -->

[PBS](/admin/pbs) lists the PBS organizations with their Zone, district, location and status. Search by code, name or district, or filter by **Zone** and **Status**.

## Grids
<!-- route: /admin/grids -->
<!-- requires: master_data:read -->

[Grids](/admin/grids) lists the grid substations with their district, location and status. Search by code, name or district.

## Feeders
<!-- route: /admin/feeders -->
<!-- requires: master_data:read -->

[Feeders](/admin/feeders) lists the feeders and the Grid each belongs to. Search by code or name, or filter by **Grid** and **Status**.

### Changing master data
<!-- requires: master_data:manage -->

On Zones, PBS, Grids and Feeders:

- **Add zone**, **Add PBS**, **Add grid** or **Add feeder** opens a form; fill the fields and save.
- **Edit** changes a record. A PBS always belongs to exactly one Zone, and a feeder to exactly one Grid.
- **Delete** asks for confirmation. Records that are still in use cannot be deleted.

Locations (office latitude and longitude, service areas and site boundaries as GeoJSON) are optional: enter only verified values, never estimates.

## Feeder assignments
<!-- route: /admin/assignments -->
<!-- requires: master_data:read -->

[Feeder assignments](/admin/assignments) shows which PBS each feeder belongs to and from when to when (**Effective from**, **Effective to (inclusive)**). Dates are inclusive. A feeder serves one PBS at a time, and past measurements stay with the PBS that owned the feeder at the time.

### Changing assignments
<!-- requires: master_data:manage -->

- **Reassign a feeder** moves a feeder to another PBS: choose the **Grid**, the **Feeder**, the **New PBS**, the day the **New assignment starts on** and a **Reason**. Read **What will happen**, then select **Reassign**. The current assignment ends the day before; history is kept.
- **Add assignment** gives a feeder its first (or a further) PBS period, with **Effective from** and optionally **Ends on (inclusive, optional)**.
- **Correct dates** fixes the dates of an assignment. The PBS of an assignment never changes (use Reassign), and dates cannot be changed so that existing measurements fall outside them.
- **Delete** removes an assignment created by mistake. The server refuses it when measurements exist.

The server makes the final check of every change.

## Users
<!-- route: /admin/users -->
<!-- requires: users:read -->

[Users](/admin/users) lists accounts with their **Name**, **Email**, **Role**, **Organization / PBS**, **Status** and **Created** date. You see all accounts. You can manage PBS admin, PBS operator, PBS report viewer, REB operator and REB report viewer accounts, never Super Admin or REB admin accounts.

Filter by **Role** and **Status** (Active and inactive, Active, Inactive), by **PBS**, or **Search email or name**. "Password change pending" marks an account that still has a temporary password.

### Managing accounts
<!-- requires: users:manage -->

1. **New user**: enter the **Email** and **Full name** and choose the **Role** and, for a PBS role, the **PBS**. A REB account belongs to BREB automatically and has no PBS.
2. A temporary password is shown **only now**: select **Copy password**, give it to the person by a safe channel, then select **I have saved it**. The person must change it at first sign-in.
3. **Edit** changes the name. Only a Super Admin can move a user to another PBS. The email and the role of an existing account cannot be changed: create a new account instead.
4. **Deactivate** signs the account out everywhere and blocks sign-in; **Reactivate** allows it again.
5. **Reset password** issues a new temporary password and ends all the person's sessions.
6. **Unlock** lifts a lock caused by wrong passwords.

A REB admin cannot change its own account here at all; use your Profile to change your password.

### Granting PBS to REB report viewers
<!-- requires: report_access:manage -->

A REB report viewer sees only the PBS granted to it. On the card **Report viewer access to other PBS**:

1. Select **Grant a PBS**.
2. Choose the **Report viewer** and the **PBS (read-only)**.
3. Optionally set **Until (optional, Asia/Dhaka, inclusive)**; leave it empty to keep the grant until revoked.
4. Write a **Reason** (recorded in the audit trail) and select **Grant**.

**Revoke** ends a grant, with a reason; it stops on the viewer's next request. Grants are never deleted: the list keeps Active, Ended and Revoked ones. A grant is revoked automatically when the viewer's role or active status changes.

## Common problems

| Message or symptom | What to do |
|---|---|
| Approving an entry fails | You submitted or last corrected it. Another person must approve it. |
| A training run fails at once | Check that an approved target definition exists and that holiday coverage is declared (Training runs page). |
| "You may not assign this role" | Your role cannot create accounts with that role. |
| "You do not have permission to do that." | The action is not part of your role. Ask a Super Admin. |
| "You do not have access to this information" | The data is outside your scope or role. Ask a Super Admin if you need it. |
| "Too many attempts. Please wait a moment and try again." | Wait a minute before trying again. |
| "The server had a problem" | Try again. If it continues, send the reference shown to the system administrator. |
| "At most N days are allowed" | Choose a shorter date range. |
| A save fails because someone else changed the record | Reload the page and try again. |

## Frequently asked questions

### Why can I not approve this entry?

You last corrected it. Someone other than the submitter and the latest corrector must approve.

### Why can I not create a REB admin?

Only a Super Admin can create Super Admin and REB admin accounts.

### How do I get a model promoted?

Request training, check the candidate on Models, and ask a Super Admin to promote it.

### Can I change an assignment's PBS?

No. Use Reassign a feeder; the old assignment ends and history is kept.

## Security guidelines

- Never share your password or let someone else work under your account. Every change is recorded under your name.
- Use a password of at least 12 characters that you do not use anywhere else.
- Sign out when you leave a shared computer.
- Check **Signed-in devices** on your Profile from time to time and sign out any device you do not recognise.
- Give temporary passwords only to the person concerned, by a safe channel, and never by a shared chat group.
- Deactivate an account as soon as its owner leaves or changes job.
- Write clear reasons: they are kept in the audit trail and read later.
- Report a suspected misuse of your account to a Super Admin at once, and change your password.
