# REB Report Viewer manual
<!-- role: REB_REPORT_VIEWER -->

This manual is for the **REB report viewer** role. A REB report viewer reads reports, data flags, forecasts and master data for the PBS that a REB administrator or Super Admin has granted to the account.

Your account belongs to BREB and has no PBS of its own. You see only the PBS granted to you, and only for as long as each grant lasts. Everything you can do is read-only.

## Your role at a glance

| You can | You cannot |
|---|---|
| Read and export reports for the PBS granted to you | See PBS that are not granted to you |
| Read data flags of those PBS | See individual entries (Entry review) |
| Read forecasts, models, training runs and target definitions | Enter, approve or review anything |
| View the map and the master data lists | Change master data, accounts or settings |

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
| Operations | Map, Reports, Data flags |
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

The **Profile** page shows your **Email**, your role, and your **Data scope**: the PBS granted to you, or "No PBS granted yet".

If your data scope says "No PBS granted yet", the pages open but show no data until a PBS is granted to you.

- **Change password**: change your password at any time (see "A temporary password" for the steps). You are signed out everywhere afterwards.
- **Signed-in devices**: every browser that is signed in to your account. Select **Sign out** next to a device to end its session, or **Sign out all other devices**. A device that was signed out may keep working for a few minutes.
- **Permissions**: the permissions of your account. The menu follows them, but the server checks every request independently.

If you do not recognise a device in the list, sign it out, change your password and tell your REB administrator.

## Forecast dashboard
<!-- route: /forecast -->
<!-- requires: forecast:read -->

The [Forecast dashboard](/forecast) shows the demand forecast of one PBS.

1. Choose one of the **PBS** granted to you.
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

1. Choose a **Zone** (only Zones in which every PBS has been granted to you are offered).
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

The [BREB forecast](/forecasting/breb) is the sum of all PBS forecasts, so it is shown only to accounts that can see every PBS. With access to granted PBS only, the page explains this and shows no figure; use the [Zone forecast](/forecasting/zones) for the Zones you can read.

## Grid forecast
<!-- route: /forecasting/grids -->
<!-- requires: forecast:grid_read -->

The [Grid forecast](/forecasting/grids) adds up the hourly forecasts of the feeders of one Grid. A Grid's feeders can serve several PBS, so Grid forecasts are shown only to accounts that can see every PBS. With access to granted PBS only, the page explains this and shows no Grid; use the [Zone forecast](/forecasting/zones) or the [Forecast dashboard](/forecast) instead.

## Models
<!-- route: /forecasting/models -->
<!-- requires: forecast:read -->

[Models](/forecasting/models) lists the forecast models. Filter by **PBS** and **Status** (CANDIDATE, ACTIVE, ARCHIVED, REJECTED) and select **Details** to see how a model was evaluated. Training creates a CANDIDATE; only an ACTIVE model produces forecasts. Models are trained per feeder; their details are shown only to accounts that can see every PBS. Earlier PBS models are kept as history but no longer produce forecasts. Evaluation figures come from tests on historical data and are not a guarantee.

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

## Reports
<!-- route: /reports -->
<!-- requires: reports:read -->

Use [Reports](/reports) to read the measured values. Reports include only the PBS granted to you. Choose a tab:

| Tab | What it shows |
|---|---|
| PBS / Grid / Zone | Values by PBS, Grid, Zone or Feeder (**Report on**); **Detail** Daily (average, maximum, peak demand), Monthly, Hourly or Whole period (one row each for the whole date range) |
| Time of use | Values by tariff band (peak, off-peak, super off-peak) for each PBS, Grid, Zone or Feeder; **Breakdown** Whole period, By day, By month or By hour of day |
| Completeness | How many of the expected values were entered, grouped by PBS, Grid or Zone |
| Missing data | Feeder-days with missing periods |
| Data quality | Data quality by PBS |

There is no **Late entries** tab for your role: it shows operators' late reasons, which only roles that can read entries may see.

### Running a report

1. Choose the tab.
2. Choose the **From** and **To** dates. The page tells you if the range is too long for the chosen detail.
3. Optionally tick **Entry statuses to include**. With nothing ticked, the statuses of the eligibility policy in force are used (the page names them).
4. Optionally narrow the report with **Zone** (shown when the PBS granted to you are in more than one Zone), **PBS**, **Grid** and **Feeder**. Figures include only the feeders of the PBS granted to you.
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
- Filter by **Status** (Open, Dismissed, Confirmed, All), **Kind**, **Measure**, **From** and **To**. Only flags of the PBS granted to you are listed.

If a flag points to a value that looks wrong, tell the PBS concerned or your administrator. Your role can read flags but not confirm or dismiss them.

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
| Pages show no data | No PBS is granted to you, or a grant has ended. Ask your REB administrator. |
| "Choose a PBS you have been granted" | Choose one of your granted PBS in the PBS field. |
| "You do not have permission to do that." | The action is not part of your role. Ask your REB administrator. |
| "You do not have access to this information" | The data is outside your scope or role. Ask your REB administrator if you need it. |
| "Too many attempts. Please wait a moment and try again." | Wait a minute before trying again. |
| "The server had a problem" | Try again. If it continues, send the reference shown to the system administrator. |
| "At most N days are allowed" | Choose a shorter date range. |
| A save fails because someone else changed the record | Reload the page and try again. |

## Frequently asked questions

### Why do I see no data?

No PBS is granted to you yet, or your grants have ended. Ask your REB administrator.

### Why can I not open Entry review?

Your role reads reports, not individual entries.

### Can a grant end by itself?

Yes. A grant can have an end date, and it is revoked automatically if your account's role or status changes.

## Security guidelines

- Never share your password or let someone else work under your account. Every change is recorded under your name.
- Use a password of at least 12 characters that you do not use anywhere else.
- Sign out when you leave a shared computer.
- Check **Signed-in devices** on your Profile from time to time and sign out any device you do not recognise.
- Report a suspected misuse of your account to your REB administrator at once, and change your password.
