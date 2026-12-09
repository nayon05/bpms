import { useState } from "react";
import { TabPanel, Tabs } from "../../components/ui/Tabs";
import { useCurrentUser } from "../../hooks/useApi";
import { can, PERM } from "../../lib/permissions";
import { TouAssignmentsTab } from "./TouAssignmentsTab";
import { TouHolidaysTab } from "./TouHolidaysTab";
import { TouSchedulesTab } from "./TouSchedulesTab";

const TABS = [
  { id: "schedules", label: "Schedules" },
  { id: "holidays", label: "Holiday calendar" },
  { id: "assignments", label: "PBS assignments" },
] as const;

/** TOU administration: schedules and their versions/bands, the national holiday calendar, and PBS assignments.
 *  Reading needs schedules:read; every change needs schedules:manage AND the SUPER_ADMIN role (the server enforces both). */
export function TouPage() {
  const user = useCurrentUser();
  const canManage = can(user, PERM.SCHEDULES_MANAGE);
  const [tab, setTab] = useState<string>("schedules");
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">TOU schedules</h1>
      <Tabs tabs={TABS} active={tab} onChange={setTab} label="TOU administration" />
      <TabPanel id="schedules" active={tab}><TouSchedulesTab canManage={canManage} /></TabPanel>
      <TabPanel id="holidays" active={tab}><TouHolidaysTab canManage={canManage} /></TabPanel>
      <TabPanel id="assignments" active={tab}><TouAssignmentsTab canManage={canManage} /></TabPanel>
    </div>
  );
}
