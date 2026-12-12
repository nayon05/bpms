# REB Operator manual
<!-- role: REB_OPERATOR -->

This manual is for the **REB operator** role. A REB operator follows the data of every PBS for BREB: you enter and submit hourly values for any PBS, read entries, reports and forecasts of all PBS and review the data flags that the automatic scan raises.

Your account belongs to BREB, has no PBS of its own and sees every PBS. You do not approve, correct or lock values and you do not manage accounts or master data.

## Your role at a glance

| You can | You cannot |
|---|---|
| Enter and submit hourly values for any PBS | Approve, correct, lock or unlock entries |
| Read every PBS's entries and their history | Change master data or assignments |
| Read and export reports for every PBS | Manage user accounts |
| Review (confirm or dismiss) data flags | Start training or change models |
| Read forecasts, models, training runs and target definitions | Change any setting |
| View the map and the master data lists | |

## Signing in and out

### Signing in

1. Open the BPMS address your administrator gave you.
2. Enter your **Email** and **Password**.
3. Select **Sign in**.

After signing in you land on the first page of the menu that your role may open: the **Forecast dashboard**.

> After several wrong passwords an account is locked for a few minutes. If you cannot sign in, wait a little or ask your REB administrator.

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
| Forecasting | Forecast dashboard, Zone forecast, Models, Training runs, Target definitions |
| Operations | Map, Entry review, Reports, Data flags |
| Master data | Zones, PBS, Grids, Feeders, Feeder assignments |

- Select a group name to fold or unfold it. The group of the page you are on always opens.
- Select the sidebar icon at the top left (**Collapse sidebar**) to shrink the menu to icons; point at an icon to see the page name. Select the same icon (**Expand sidebar**) to expand it again.
- On a phone or a narrow window, open the menu with the menu button at the top left, and close it with the close button, by tapping outside it, or by choosing a page.
- The bar at the top shows the group and the page you are on.
- Select your initials at the top right to open your **Profile**; on a wide screen your email, role and data scope are shown next to them.
- The bell next to your initials shows work waiting for you that your role can act on, if any, built from live data. A number on the bell counts the notifications you have not read; select one to open its page, or select **Mark all as read**. Read status is remembered on that device only.
- Select **Help** to open this manual.

If a yellow notice about the business timezone appears at the top of every page, tell your REB administrator: times are shown in Asia/Dhaka time.

## Your profile
<!-- route: /profile -->

The **Profile** page shows your **Email**, your role, and your **Data scope** (all PBS organizations).

- **Change password**: change your password at any time (see "A temporary password" for the steps). You are signed out everywhere afterwards.
- **Signed-in devices**: every browser that is signed in to your account. Select **Sign out** next to a device to end its session, or **Sign out all other devices**. A device that was signed out may keep working for a few minutes.
- **Permissions**: the permissions of your account. The menu follows them, but the server checks every request independently.

If you do not recognise a device in the list, sign it out, change your password and tell your REB administrator.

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

## Target definitions
<!-- route: /forecasting/targets -->
<!-- requires: forecast:read -->

[Target definitions](/forecasting/targets) states exactly what "demand" means for forecasting. No model can be trained until one is approved.

- The **Definitions** tab lists each definition with its formula and **Status** (DRAFT, APPROVED, RETIRED).
- The **Data quality** tab shows how complete the data behind a definition is: choose the **Definition**, a **PBS**, **From** and **To**, then select **Show data quality**.

## Map
<!-- route: /map -->
<!-- requires: master_data:read -->

The [Map](/map) shows PBS offices and service areas and Grid sites and boundaries where they are recorded. Nothing is estimated: a place without a recorded, valid location is not drawn.

- Filter by **Zone** or search by **Name, code, district or upazila**.
- Tick **Only what is in the current map view** to limit the table to the visible area.
- Turn **Layers** on or off: PBS offices, PBS service areas, Grid sites, Grid site boundaries (not coverage).
- **Fit to data** zooms to everything that is drawn.

A grid site boundary is not the area a grid supplies: being close on the map says nothing about electrical connection.

## Hourly entry

<!-- route: /entries/enter -->
<!-- requires: entries:write -->

Use [Hourly entry](/entries/enter) to record the values of the feeders of one Zone's PBS, for the chosen hours of an operational day. You can enter for any PBS.

### What you record

For each feeder and each period of the day you can record:

| Measure | Meaning |
|---|---|
| Received from grid (MW) | Power received from the grid |
| Local generation (MW) | Power generated locally |
| Load-shedding (MW) | Load shed in that period |
| System loss (MW) | Transformer, line and other losses |
| Demand (MW) | Calculated by the server; you cannot type it |

Demand is always calculated as **local generation + received from grid + load shed + loss**. It stays blank while any of those values is missing; a missing value is never counted as zero. A demand marked "entered" is a historical value typed before this rule; correcting any other value of that entry replaces it with the calculated demand.

A new entry starts with 0 MW system loss. Enter a positive value where a loss is measured. Older entries recorded before loss was introduced show a dash (not recorded), never 0.

### Entering values

1. Choose the **Zone**. Hourly entry works one Zone at a time; the page remembers your last Zone on this device.
2. Choose **All PBS in this zone**, or one **PBS**. Optionally choose a **Grid**.
3. Choose the **Date** (the operational day) and the **Hour**. The page starts on the hour that ended most recently; to work on several hours choose **Up to hour**, or select **Whole day**.
4. Optionally choose one **Feeder**, or a **Status** such as **Needs entry** (periods that have ended without a value, and drafts).
5. With several PBS in view, each PBS is a collapsed section with a one-line summary: feeders, not entered, late, drafts, submitted, approved and not open yet. Select a PBS to open it, then a Grid to see its rows. **Collapse all** closes every section and **Jump to** moves to an open PBS. With one PBS chosen, it opens with its Grids.
6. Each row is one feeder and one period. Type **Received from grid**, **Local generation**, **Load shed** and **Loss** in the same row; **Demand** is calculated as you type and shows a dash while a value is missing. A new row's blank loss is saved as 0 MW.
7. Select **Save drafts**. The button shows how many rows will be saved.
8. Read the save result. Rejected values stay in the form with their reason so that you can correct them and save again.

A Grid with more than 25 feeders is shown 25 feeders at a time: use **Next feeders** and **Previous feeders**. To keep the page fast, at most 1,000 rows are drawn at once; a Grid that would pass that limit says **Not drawn**: collapse another section or narrow the filters. Unsaved values are kept when you collapse a section, change the feeder page, the PBS, the Grid, the hours or the filters, and they are all saved together; the toolbar counts the unsaved rows and says how many are not shown.

Keyboard: Arrow Up/Down and Enter move between rows in the same column, and Esc restores the saved value. You can paste a block copied from a spreadsheet (rows down, the four measures across in the table's order); the page tells you how many values were pasted and how many were skipped.

**Discard edits** throws away all unsaved changes. If you change the date or the Zone, or leave the page, with unsaved changes, BPMS asks before discarding them.

### Which periods are open

- The note under the toolbar shows the server time (Asia/Dhaka). Each PBS keeps its own operational schedule, so its periods and deadlines are its own.
- A period opens for entry when it has **ended**. Rows of periods that have not ended are read-only and say when they open.
- Values entered more than the grace period after a period ended are **late**; such rows are marked **Late**. When you edit one, the page shows a **Reason for late entry** box: write 10 to 200 characters explaining why. The reason is saved with those entries and their history.
- Rows that are no longer drafts (submitted, approved, corrected or locked) are read-only here; they change only through the approval workflow.
- Values cannot be entered for a date that has not started yet. A PBS without an operational schedule on that date says so in its section and cannot be entered.

### Submitting for approval
<!-- requires: entries:submit -->

When the values are saved (no unsaved edits):

- **Submit drafts (n)** on a PBS's header submits that PBS's drafts in view: its feeders that match the Grid and feeder filters, in the chosen hours.
- **Submit drafts in view** in the toolbar does the same for every open PBS.

Read the submit result: how many entries were submitted, how many empty drafts were skipped, and any that failed.

Submitted entries can no longer be edited by you. A different person (the PBS's administrator, a REB administrator or a Super Admin) approves them or returns them to draft with a reason. You cannot approve entries, not even someone else's.

### Importing a CSV file

1. Select **Import CSV**.
2. Select **Download template (hourly)** to get a file with the right columns. Use **Download template (by period start)** only if the PBS's schedule is not hourly from 00:00.
3. Fill one row per feeder and period: `feeder_code` (or `feeder_id`), `date` (YYYY-MM-DD), `hour` (0-23) and the value columns. Write `GRID/FEEDER` when a feeder code exists in several grids.
4. Leave the demand column blank or remove it.
5. Choose the file under **CSV file** and read the **Preview**.
6. If some rows are late, write a **Reason for late rows** (10 to 200 characters). Late rows without a reason are rejected; the rest are still imported.
7. Select **Import** and read the **Import result** (created, updated, unchanged, rejected).

Blank value cells are left unchanged; an import never clears a value. Entries that are no longer drafts are never overwritten. If the file has problems, nothing is imported: fix the lines listed and choose the file again.

The PBS's own operators can work on the same day. If you both edit the same draft, the second save is refused with "modified by someone else": reload the page and enter your change again.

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

### Submitting from the review list

<!-- requires: entries:submit -->

- Select **Submit** in the **Actions** column of a DRAFT entry, then confirm.
- To submit several at once, tick them in the **Select** column and select **Submit (n of m)** in the bar above the table. Entries that cannot be submitted are skipped and counted.

### Viewing the history of an entry

Select **History** on any entry to see every change: who made it, when, the old and new values, and any reason (a late-entry, return, correction or unlock reason).

## Reports
<!-- route: /reports -->
<!-- requires: reports:read -->

Use [Reports](/reports) to read the measured values. You can report on every PBS. Choose a tab:

| Tab | What it shows |
|---|---|
| PBS / Grid / Zone | Values by PBS, Grid, Zone or Feeder (**Report on**); **Detail** Daily (average, maximum, peak demand), Monthly, Hourly or Whole period (one row each for the whole date range) |
| Time of use | Values by tariff band (peak, off-peak, super off-peak) for each PBS, Grid, Zone or Feeder; **Breakdown** Whole period, By day, By month or By hour of day |
| Completeness | How many of the expected values were entered, grouped by PBS, Grid or Zone |
| Missing data | Feeder-days with missing periods; **Enter** on a row opens Hourly entry on that feeder's missing hours with the **Needs entry** filter |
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

[Zones](/admin/zones) lists the Zones by **Code** and **Name**. Search by code or name. You can view this list but not change it.

## PBS
<!-- route: /admin/pbs -->
<!-- requires: master_data:read -->

[PBS](/admin/pbs) lists the PBS organizations with their Zone, district, location and status. Search by code, name or district, or filter by **Zone** and **Status**. You can view this list but not change it.

## Grids
<!-- route: /admin/grids -->
<!-- requires: master_data:read -->

[Grids](/admin/grids) lists the grid substations with their district, location and status. Search by code, name or district. You can view this list but not change it.

## Feeders
<!-- route: /admin/feeders -->
<!-- requires: master_data:read -->

[Feeders](/admin/feeders) lists the feeders and the Grid each belongs to. Search by code or name, or filter by **Grid** and **Status**. You can view this list but not change it.

## Feeder assignments
<!-- route: /admin/assignments -->
<!-- requires: master_data:read -->

[Feeder assignments](/admin/assignments) shows which PBS each feeder belongs to and from when to when (**Effective from**, **Effective to (inclusive)**). Dates are inclusive. A feeder serves one PBS at a time, and past measurements stay with the PBS that owned the feeder at the time.

## Common problems

| Message or symptom | What to do |
|---|---|
| "You do not have permission to do that." | The action is not part of your role. Ask your REB administrator. |
| "You do not have access to this information" | The data is outside your scope or role. Ask your REB administrator if you need it. |
| "Too many attempts. Please wait a moment and try again." | Wait a minute before trying again. |
| "The server had a problem" | Try again. If it continues, send the reference shown to the system administrator. |
| "At most N days are allowed" | Choose a shorter date range. |
| A save fails because someone else changed the record | Reload the page and try again. |

## Frequently asked questions

### Can I correct a wrong value I found?

Only while it is a DRAFT: change it on Hourly entry and save. Once it is submitted or approved you cannot change it; confirm the data flag if there is one, and tell the PBS concerned or a REB admin, who can return or correct it.

### Why are some reports empty?

The chosen statuses or dates may include no entries. Check the Entry statuses to include and the date range.

### What does confirming a flag change?

Nothing in the entry. It records that the value needs attention.

## Security guidelines

- Never share your password or let someone else work under your account. Every change is recorded under your name.
- Use a password of at least 12 characters that you do not use anywhere else.
- Sign out when you leave a shared computer.
- Check **Signed-in devices** on your Profile from time to time and sign out any device you do not recognise.
- Report a suspected misuse of your account to your REB administrator at once, and change your password.
