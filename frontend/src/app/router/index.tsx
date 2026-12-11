import { lazy, Suspense, type ReactNode } from "react";
import { createBrowserRouter, Navigate, type RouteObject } from "react-router-dom";
import { NotFound, PlaceholderPage } from "../../components/feedback/NotFound";
import { AppLayout } from "../../components/layout/AppLayout";
import { LoginPage } from "../../features/auth/LoginPage";
import { ProfilePage } from "../../features/auth/ProfilePage";
import { homePath, NAV_ITEMS } from "../../lib/permissions";
import { useAuth } from "../providers/AuthProvider";
import { Guarded, RequireAuth } from "./Guards";

// Heavy screens are code-split. Add each new screen here as its stage is delivered; anything still missing
// falls back to a visible placeholder so the menu never leads to a dead end.
const ForecastDashboardPage = lazy(() => import("../../features/forecasting/ForecastDashboardPage").then((m) => ({ default: m.ForecastDashboardPage })));

const lazyPage = <K extends string>(load: () => Promise<Record<K, () => ReactNode>>, name: K) =>
  lazy(() => load().then((m) => ({ default: m[name] })));
const ZonesPage = lazyPage(() => import("../../features/master-data/ZonesPage"), "ZonesPage");
const PbsPage = lazyPage(() => import("../../features/master-data/PbsPage"), "PbsPage");
const GridsPage = lazyPage(() => import("../../features/master-data/GridsPage"), "GridsPage");
const FeedersPage = lazyPage(() => import("../../features/master-data/FeedersPage"), "FeedersPage");
const EntryGridPage = lazyPage(() => import("../../features/data-entry/EntryGridPage"), "EntryGridPage");
const EntryReviewPage = lazyPage(() => import("../../features/data-entry/EntryReviewPage"), "EntryReviewPage");
const ReportsPage = lazyPage(() => import("../../features/reports/ReportsPage"), "ReportsPage");
const AnomaliesPage = lazyPage(() => import("../../features/anomalies/AnomaliesPage"), "AnomaliesPage");
const ZoneForecastPage = lazyPage(() => import("../../features/forecasting/ZoneForecastPage"), "ZoneForecastPage");
const GridForecastPage = lazyPage(() => import("../../features/forecasting/GridForecastPage"), "GridForecastPage");
const BrebForecastPage = lazyPage(() => import("../../features/forecasting/BrebForecastPage"), "BrebForecastPage");
const ModelsPage = lazyPage(() => import("../../features/forecasting/ModelsPage"), "ModelsPage");
const TrainingRunsPage = lazyPage(() => import("../../features/forecasting/TrainingRunsPage"), "TrainingRunsPage");
const TargetsPage = lazyPage(() => import("../../features/forecasting/TargetsPage"), "TargetsPage");
const PipelineStatusPage = lazyPage(() => import("../../features/forecasting/PipelineStatusPage"), "PipelineStatusPage");
const MapPage = lazyPage(() => import("../../features/map/MapPage"), "MapPage");
const UsersPage = lazyPage(() => import("../../features/users/UsersPage"), "UsersPage");
const AuditPage = lazyPage(() => import("../../features/audit/AuditPage"), "AuditPage");
const AssignmentsPage = lazyPage(() => import("../../features/master-data/AssignmentsPage"), "AssignmentsPage");
const SchedulesPage = lazyPage(() => import("../../features/schedules/SchedulesPage"), "SchedulesPage");
const TouPage = lazyPage(() => import("../../features/schedules/TouPage"), "TouPage");
const HelpPage = lazyPage(() => import("../../features/help/HelpPage"), "HelpPage");

const IMPLEMENTED: Record<string, ReactNode> = {
  "/forecast": <ForecastDashboardPage />,
  "/forecasting/zones": <ZoneForecastPage />,
  "/forecasting/grids": <GridForecastPage />,
  "/forecasting/breb": <BrebForecastPage />,
  "/forecasting/models": <ModelsPage />,
  "/forecasting/training": <TrainingRunsPage />,
  "/forecasting/status": <PipelineStatusPage />,
  "/map": <MapPage />,
  "/admin/users": <UsersPage />,
  "/admin/audit": <AuditPage />,
  "/forecasting/targets": <TargetsPage />,
  "/admin/zones": <ZonesPage />,
  "/admin/pbs": <PbsPage />,
  "/admin/grids": <GridsPage />,
  "/admin/feeders": <FeedersPage />,
  "/admin/assignments": <AssignmentsPage />,
  "/admin/schedules": <SchedulesPage />,
  "/admin/tou": <TouPage />,
  "/entries/enter": <EntryGridPage />,
  "/entries/review": <EntryReviewPage />,
  "/reports": <ReportsPage />,
  "/anomalies": <AnomaliesPage />,
};

function Home() {
  const { user } = useAuth();
  return <Navigate to={homePath(user)} replace />;
}

function page(element: ReactNode): ReactNode {
  return (
    <Guarded>
      <Suspense fallback={<p role="status" className="p-4 text-sm">Loading…</p>}>{element}</Suspense>
    </Guarded>
  );
}

const navRoutes: RouteObject[] = NAV_ITEMS.map((item) => ({
  path: item.path.replace(/^\//, ""),
  element: page(IMPLEMENTED[item.path] ?? <PlaceholderPage title={item.label} />),
}));

export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage /> },
  {
    path: "/",
    element: <RequireAuth><AppLayout /></RequireAuth>,
    children: [
      { index: true, element: <Home /> },
      { path: "profile", element: <ProfilePage /> },
      { path: "help", element: page(<HelpPage />) },   // the caller's own manual; not a menu item (no permission of its own)
      ...navRoutes,
      { path: "*", element: <NotFound /> },
    ],
  },
];

export const router = createBrowserRouter(routes);
