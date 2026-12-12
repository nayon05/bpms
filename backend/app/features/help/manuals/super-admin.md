# Super Admin manual
<!-- role: SUPER_ADMIN -->

This manual is for the **Super admin** role. A Super Admin runs BPMS for the whole country: you manage accounts of every role, the master data, the entry schedules and time-of-use (TOU) schedules, the forecasting models and their business definitions, and the global settings, and you read the audit log.

Your account has no PBS of its own and sees every PBS. Several settings can be changed only by a Super Admin; every change you make is recorded in the audit log under your name.

## Your role at a glance

| You can | You cannot |
|---|---|
| Manage accounts of every role, PBS admin delegation and report-viewer grants | Approve an entry you submitted or last corrected |
| Approve, return, correct, lock and unlock entries | Change an existing account's role |
| Maintain Zones, PBS, Grids, Feeders and feeder assignments | Delete history: assignments with measurements, used master data |
| Administer operational and TOU schedules, the holiday calendar and the grace period | Change an operational schedule version once created |
| Approve target definitions and promote, reject or roll back models | Change an active TOU version's bands |
| Set the eligibility policy and the flat-run threshold, and read the audit log | Change or delete audit log entries |

## Signing in and out

### Signing in

1. Open the BPMS address your administrator gave you.
2. Enter your **Email** and **Password**.
3. Select **Sign in**.

After signing in you land on the first page of the menu that your role may open: the **Forecast dashboard**.

> After several wrong passwords an account is locked for a few minutes. If you cannot sign in, wait a little or ask another Super Admin.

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
| Operations | Map, Hourly entry, Entry review, Reports, Data flags |
| Master data | Zones, PBS, Grids, Feeders, Feeder assignments |
| Schedules | Operational schedules, TOU schedules |
| System | Users, Audit log |

- Select a group name to fold or unfold it. The group of the page you are on always opens.
- Select the sidebar icon at the top left (**Collapse sidebar**) to shrink the menu to icons; point at an icon to see the page name. Select the same icon (**Expand sidebar**) to expand it again.
- On a phone or a narrow window, open the menu with the menu button at the top left, and close it with the close button, by tapping outside it, or by choosing a page.
- The bar at the top shows the group and the page you are on.
- Select your initials at the top right to open your **Profile**; on a wide screen your email, role and data scope are shown next to them.
- The bell next to your initials shows work waiting for you that your role can act on, if any, built from live data. A number on the bell counts the notifications you have not read; select one to open its page, or select **Mark all as read**. Read status is remembered on that device only.
- Select **Help** to open this manual.

If a yellow notice about the business timezone appears at the top of every page, tell another Super Admin: times are shown in Asia/Dhaka time.

## Your profile
<!-- route: /profile -->

The **Profile** page shows your **Email**, your role, and your **Data scope** (all PBS organizations).

- **Change password**: change your password at any time (see "A temporary password" for the steps). You are signed out everywhere afterwards.
- **Signed-in devices**: every browser that is signed in to your account. Select **Sign out** next to a device to end its session, or **Sign out all other devices**. A device that was signed out may keep working for a few minutes.
- **Permissions**: the permissions of your account. The menu follows them, but the server checks every request independently.

If you do not recognise a device in the list, sign it out, change your password and tell another Super Admin.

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

### Promoting, rejecting and rolling back models
<!-- requires: forecast:promote -->

- **Promote** (on a CANDIDATE): enter the acceptance criteria and select **Promote**. The agreed criteria are: WAPE at least 5 % better than the strongest seasonal baseline at the 1 h and 24 h horizons, absolute bias at most 5 %, at least 4 evaluation folds and at least 500 test rows. If the model does not meet them, the dialog says so and nothing changes.
- **Reject** (on a CANDIDATE): give a reason of at least 5 characters.
- **Roll back** (on an ACTIVE model that replaced another): makes the previous model active again.

Every promotion, rejection and rollback is recorded in the audit log.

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

### Holiday calendar coverage for forecasting
<!-- requires: schedules:read -->

The card **Holiday calendar for forecasting** shows the dates the holiday calendar is declared complete for. Outside them, training and holiday-aware forecasts are refused rather than treating a date as "no holiday".

### Declaring holiday coverage
<!-- requires: schedules:manage -->

After completing the holiday calendar (TOU schedules, Holiday calendar tab), declare the **First covered date** and the **Last covered date (inclusive)** with a **Reason** naming the official source. It applies to the next training run and forecast.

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

### Approving and retiring definitions
<!-- requires: forecast:target_approve -->

1. Select **Approve** on a DRAFT.
2. Check the summary, answer **What does an entry's hour number mean?** if asked, and enter the **Business sign-off reference** (who approved it and where it is recorded; at least 10 characters).
3. Select **Approve permanently**. Approval cannot be undone.

**Retire** an approved definition that should no longer be used for new training.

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

## Hourly entry
<!-- route: /entries/enter -->
<!-- requires: entries:write -->

Use [Hourly entry](/entries/enter) to record the values of the feeders of one Zone's PBS, for the chosen hours of an operational day. You can enter for any PBS.

### What is recorded

| Measure | Meaning |
|---|---|
| Received from grid (MW) | Power received from the grid |
| Local generation (MW) | Power generated locally |
| Load-shedding (MW) | Load shed in that period |
| System loss (MW) | Transformer, line and other losses |
| Demand (MW) | Calculated by the server; nobody can type it |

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

Submitted entries are approved or returned by a different person: nobody approves an entry they submitted.

### Importing a CSV file

1. Select **Import CSV**.
2. Select **Download template (hourly)**. Use **Download template (by period start)** only for a PBS whose schedule is not hourly from 00:00.
3. Fill one row per feeder and period: `feeder_code` (or `feeder_id`), `date` (YYYY-MM-DD), `hour` (0-23) and the value columns. Write `GRID/FEEDER` when a feeder code exists in several grids.
4. Leave the demand column blank or remove it.
5. Choose the file under **CSV file** and read the **Preview**.
6. If some rows are late, write a **Reason for late rows** (10 to 200 characters). Late rows without a reason are rejected; the rest are still imported.
7. Select **Import** and read the **Import result** (created, updated, unchanged, rejected).

Blank value cells are left unchanged; an import never clears a value. Entries that are no longer drafts are never overwritten. If the file has problems, nothing is imported: fix the lines listed and choose the file again.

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

### Submitting from the review list
<!-- requires: entries:submit -->

- Select **Submit** in the **Actions** column of a DRAFT entry, then confirm.
- To submit several, tick them in the **Select** column and select **Submit (n of m)** in the bar above the table.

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

### Unlocking an entry
<!-- requires: entries:unlock -->

Select **Unlock** on a LOCKED entry and write a **Reason**. The entry becomes CORRECTED, so it can be corrected and must be approved again.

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

### Setting the entry eligibility policy
<!-- requires: eligibility:configure -->

The card **Entry eligibility policy (global)** decides which entry statuses count in reports and forecasting datasets when nobody chooses otherwise. DRAFT can never count.

1. Select **Schedule a change**.
2. Tick the **Statuses that count**.
3. Choose when it **Takes effect (Asia/Dhaka)**. It must be in the future and after any change already scheduled.
4. Write a **Reason** (recorded in the audit trail) and select **Schedule**.

A change that has not started yet can be withdrawn with **Cancel change**. Earlier versions stay in the history.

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

### Setting the flat-run threshold
<!-- requires: anomalies:configure -->

The card **Flat-run threshold (global)** sets how long the same value must repeat before a "Repeated value" flag is raised.

1. Select **Schedule a change**.
2. Enter the **Threshold (minutes)** and when it **Takes effect (Asia/Dhaka)** (in the future and after any change already scheduled).
3. Write a **Reason** and select **Schedule**.

**Cancel change** withdraws a change that has not started. Each scan records the threshold it used.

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

## Operational schedules
<!-- route: /admin/schedules -->
<!-- requires: schedules:read -->

[Operational schedules](/admin/schedules) defines the operational day of each PBS: when it starts, how long each period is (15, 30 or 60 minutes) and whether periods are labelled by their start or end time. Without a schedule, no entries can be made for a PBS.

- **PBS without a schedule** lists PBS that have no schedule on a date. Nothing is ever assigned automatically.
- **Grace period (global)** shows how long after a period ends an entry still counts as on time.
- **Schedule versions** are read-only; a version never changes once created.
- **PBS assignments** shows which schedule version each PBS uses, and from when.

### Managing schedules
<!-- requires: schedules:manage -->

- **New schedule** creates a schedule key (for example HALF-HOURLY-0600); then **New schedule version** defines its period length, when the day starts (on the period grid) and how periods are labelled.
- **Add assignment** gives a PBS a schedule version from a date. It must be after today, except for a PBS's first assignment when it has no entries.
- **Change a PBS schedule**: the current assignment ends the day before the new one starts; entries already made keep the schedule they were recorded under.
- **Assign to PBS without a schedule** assigns one version to every PBS that has none; each PBS that cannot be assigned is listed with the reason.
- **Delete** removes only an assignment that has not started yet.
- On **Grace period (global)**, select **Schedule a change**, enter the **Grace period (minutes)**, when it **Takes effect (Asia/Dhaka)** and a **Reason**. The grace that applies to a period is the one in force when the period ends. **Cancel change** withdraws a change that has not started.

Every change needs a reason and is audited.

## TOU schedules
<!-- route: /admin/tou -->
<!-- requires: schedules:read -->

[TOU schedules](/admin/tou) holds the time-of-use tariff bands (PEAK, OFF_PEAK, SUPER_OFF_PEAK), the national holiday calendar, and which TOU schedule each PBS uses. Reports' Time of use tab classifies values with them. It has three tabs: **Schedules**, **Holiday calendar** and **PBS assignments**.

### Managing TOU schedules
<!-- requires: schedules:manage -->

- **Schedules** tab: **New TOU schedule** creates a schedule key; **New version** starts a DRAFT (optionally copied from an existing version with **Start from**). Edit its bands: each band has a **Day type**, a **Category** and **From (HH:MM)** / **To (HH:MM)**; each day type must cover the 24 hours exactly once. Select **Activate** when the server check passes; once active, bands can never be changed. **Retire** a version that is no longer used.
- **Holiday calendar** tab: **Add holiday** with its **Date** and **Name**, or **Revoke** one. A change for today or a past date is retroactive and needs a reason. Every change is kept in the **Calendar change log**.
- **PBS assignments** tab: **Add assignment** (an active version, **Effective from**, optional **Effective to (inclusive)**), **Change a PBS TOU schedule**, **Assign to PBS without a TOU schedule**, or **Cancel** an assignment with a reason. The **Assignment history** keeps every change.

## Users
<!-- route: /admin/users -->
<!-- requires: users:read -->

[Users](/admin/users) lists accounts with their **Name**, **Email**, **Role**, **Organization / PBS**, **Status** and **Created** date. You see all accounts and can manage every role, including Super Admins and REB admins.

Filter by **Role** and **Status** (Active and inactive, Active, Inactive), by **PBS**, or **Search email or name**. "Password change pending" marks an account that still has a temporary password.

### Managing accounts
<!-- requires: users:manage -->

1. **New user**: enter the **Email** and **Full name** and choose the **Role** and, for a PBS role, the **PBS**. A REB account belongs to BREB automatically and has no PBS.
2. A temporary password is shown **only now**: select **Copy password**, give it to the person by a safe channel, then select **I have saved it**. The person must change it at first sign-in.
3. **Edit** changes the name. You can also move a user to another PBS. The email and the role of an existing account cannot be changed: create a new account instead.
4. **Deactivate** signs the account out everywhere and blocks sign-in; **Reactivate** allows it again.
5. **Reset password** issues a new temporary password and ends all the person's sessions.
6. **Unlock** lifts a lock caused by wrong passwords.

On your own account you can change only your name: you cannot deactivate it, move it to a PBS or reset its password here (use **Change password** on your Profile). The last active Super Admin cannot be deactivated.

### Granting PBS to REB report viewers
<!-- requires: report_access:manage -->

A REB report viewer sees only the PBS granted to it. On the card **Report viewer access to other PBS**:

1. Select **Grant a PBS**.
2. Choose the **Report viewer** and the **PBS (read-only)**.
3. Optionally set **Until (optional, Asia/Dhaka, inclusive)**; leave it empty to keep the grant until revoked.
4. Write a **Reason** (recorded in the audit trail) and select **Grant**.

**Revoke** ends a grant, with a reason; it stops on the viewer's next request. Grants are never deleted: the list keeps Active, Ended and Revoked ones. A grant is revoked automatically when the viewer's role or active status changes.

### Setting what PBS admins may do
<!-- requires: admin_delegation:manage -->

The card **What PBS admins may do** is a matrix of account roles (PBS operator, PBS report viewer) and actions (Create, Edit name or role, Deactivate / reactivate, Reset password, Unlock).

1. Tick or untick the cells.
2. Write a **Reason for the change** (recorded in the audit trail).
3. Select **Save new version**. It applies to PBS admins on their next request. **Undo changes** discards unsaved ticks.

Earlier versions stay in the **Delegation history**. PBS admins can never manage admin accounts, whatever the matrix says.

## Audit log
<!-- route: /admin/audit -->
<!-- requires: audit:read -->

The [Audit log](/admin/audit) records who did what and when: sign-ins, account changes, entry workflow actions, master data, schedule and setting changes, training and promotions. It cannot be changed or deleted.

1. Fill the **Audit filters**: **From date**, **To date**, **Action starts with** (for example `user.` or `auth.`), **Subject type** (for example `user`, `pbs`), **Subject id**, **Actor user id** or **Request id**.
2. Select **Apply filters** (**Clear** resets them).
3. Select **Details** on a row to see the **Before** and **After** values, the IP address and the browser.

Passwords and tokens are never recorded.

## Common problems

| Message or symptom | What to do |
|---|---|
| "No feeders are assigned to this PBS on this date." | Check the date and the feeder assignments. |
| "No operational schedule" | No entry schedule applies to the PBS on that date. A Super Admin must assign one. |
| "Future date" | Values can only be entered for a day that has started (Asia/Dhaka time). |
| The late-entry reason is refused | Write 10 to 200 meaningful characters. |
| "Some values are not valid" | "Use a non-negative number with at most 3 decimals": fix the values listed. |
| Approving an entry fails | You submitted or last corrected it. Another person must approve it. |
| A training run fails at once | Check that an approved target definition exists and that holiday coverage is declared (Training runs page). |
| "You may not assign this role" | Your role cannot create accounts with that role. |
| "You do not have permission to do that." | The action is not part of your role. Ask another Super Admin. |
| "You do not have access to this information" | The data is outside your scope or role. Ask another Super Admin if you need it. |
| "Too many attempts. Please wait a moment and try again." | Wait a minute before trying again. |
| "The server had a problem" | Try again. If it continues, send the reference shown to the system administrator. |
| "At most N days are allowed" | Choose a shorter date range. |
| A save fails because someone else changed the record | Reload the page and try again. |

## Frequently asked questions

### Why can I not approve this entry?

You submitted it or made the latest correction. Separation of duties applies to everyone, including Super Admins.

### Can I change a schedule version that is wrong?

No. Versions never change once created. Create a new version and assign it from a future day.

### Why does new training fail?

Holiday coverage may not be declared, or no target definition is approved. Check the Training runs page.

### How do I give a REB report viewer more PBS?

On Users, card Report viewer access to other PBS, select Grant a PBS.

## Security guidelines

- Never share your password or let someone else work under your account. Every change is recorded under your name.
- Use a password of at least 12 characters that you do not use anywhere else.
- Sign out when you leave a shared computer.
- Check **Signed-in devices** on your Profile from time to time and sign out any device you do not recognise.
- Give temporary passwords only to the person concerned, by a safe channel, and never by a shared chat group.
- Deactivate an account as soon as its owner leaves or changes job.
- Write clear reasons: they are kept in the audit trail and read later.
- Report a suspected misuse of your account to another Super Admin at once, and change your password.
