import React, { Suspense, lazy } from "react";
import { Routes, Route } from "react-router-dom";
import { I18nProvider, useI18n } from "./lib/i18n";
import { ConfirmProvider } from "./components/ConfirmDialog";
import { AuthProvider, useAuth } from "./components/AuthProvider";
import { RequireAuth } from "./components/RequireAuth";
import { RequireRole } from "./components/RequireRole";
import { AppShell, NavItem } from "./components/AppShell";
import { usePermissions } from "./lib/usePermissions";
import {
  LayoutDashboard, Users, BookOpen, GraduationCap, Layers, FileText,
  PenTool, BarChart3, Languages, Trophy, ShoppingBag,
  Megaphone, ScrollText, Activity, Settings,
  Shield, Database, Bot, ArrowRight, ArrowLeft, MessageSquare, Swords, Bell,
  ClipboardCheck, GitBranch, Scale, ListChecks, Gauge, KeyRound, Radar, Tags, Handshake, Gem, Filter,
  Flag,
} from "lucide-react";

// Lazy-loaded components
const LoginPage = lazy(() => import("./pages/LoginPage").then(m => ({ default: m.LoginPage })));
const RoleRedirectPage = lazy(() => import("./pages/RoleRedirectPage").then(m => ({ default: m.RoleRedirectPage })));
const EnhancedAdminDashboard = lazy(() => import("./pages/EnhancedAdminDashboard").then(m => ({ default: m.EnhancedAdminDashboard })));
const SuperAdminDashboard = lazy(() => import("./pages/SuperAdminDashboard").then(m => ({ default: m.SuperAdminDashboard })));
const CoursesPage = lazy(() => import("./pages/CoursesPage").then(m => ({ default: m.CoursesPage })));
const IeltsTestsPage = lazy(() => import("./pages/IeltsTestsPage").then(m => ({ default: m.IeltsTestsPage })));
const UnitsPage = lazy(() => import("./pages/UnitsPage").then(m => ({ default: m.UnitsPage })));
const LessonsPage = lazy(() => import("./pages/LessonsPage").then(m => ({ default: m.LessonsPage })));
const LessonExercisesPage = lazy(() => import("./pages/LessonExercisesPage").then(m => ({ default: m.LessonExercisesPage })));
const TopicsPage = lazy(() => import("./pages/TopicsPage").then(m => ({ default: m.TopicsPage })));
const VocabularyPage = lazy(() => import("./pages/VocabularyPage").then(m => ({ default: m.VocabularyPage })));
const AchievementsPage = lazy(() => import("./pages/AchievementsPage").then(m => ({ default: m.AchievementsPage })));
const ShopPage = lazy(() => import("./pages/ShopPage").then(m => ({ default: m.ShopPage })));
const AdsPage = lazy(() => import("./pages/AdsPage").then(m => ({ default: m.AdsPage })));
const UserManagementPage = lazy(() => import("./pages/UserManagementPage"));
const LogsPage = lazy(() => import("./pages/LogsPage").then(m => ({ default: m.LogsPage })));
const CategoriesPage = lazy(() => import("./pages/CategoriesPage").then(m => ({ default: m.CategoriesPage })));
const GemLedgerPage = lazy(() => import("./pages/GemLedgerPage").then(m => ({ default: m.GemLedgerPage })));
const PartnerKeysPage = lazy(() => import("./pages/PartnerKeysPage").then(m => ({ default: m.PartnerKeysPage })));
const RolesPermissionsPage = lazy(() => import("./pages/RolesPermissionsPage").then(m => ({ default: m.RolesPermissionsPage })));
const OpsCenterPage = lazy(() => import("./pages/OpsCenterPage").then(m => ({ default: m.OpsCenterPage })));
const MonitoringPage = lazy(() => import("./pages/MonitoringPage").then(m => ({ default: m.MonitoringPage })));
const ContentLabPage = lazy(() => import("./pages/ContentLabPage").then(m => ({ default: m.ContentLabPage })));
const ContentQaQueuePage = lazy(() => import("./pages/ContentQaQueuePage").then(m => ({ default: m.ContentQaQueuePage })));
const ProductiveLabelingPage = lazy(() => import("./pages/ProductiveLabelingPage").then(m => ({ default: m.ProductiveLabelingPage })));
const AiReportsPage = lazy(() => import("./pages/AiReportsPage").then(m => ({ default: m.AiReportsPage })));
const ProductiveLabelReportPage = lazy(() => import("./pages/ProductiveLabelReportPage").then(m => ({ default: m.ProductiveLabelReportPage })));
const KgPrerequisitesPage = lazy(() => import("./pages/KgPrerequisitesPage").then(m => ({ default: m.KgPrerequisitesPage })));
const DatabasePage = lazy(() => import("./pages/DatabasePage").then(m => ({ default: m.DatabasePage })));
const AiModelsPage = lazy(() => import("./pages/AiModelsPage").then(m => ({ default: m.AiModelsPage })));
const ActivationFunnelPage = lazy(() => import("./pages/ActivationFunnelPage").then(m => ({ default: m.ActivationFunnelPage })));
const ContentAnalyticsPage = lazy(() => import("./pages/ContentAnalyticsPage").then(m => ({ default: m.ContentAnalyticsPage })));
const AiMonitoringPage = lazy(() => import("./pages/AiMonitoringPage").then(m => ({ default: m.AiMonitoringPage })));
const AiQualityDashboardPage = lazy(() => import("./pages/AiQualityDashboardPage").then(m => ({ default: m.AiQualityDashboardPage })));
const SystemSettingsPage = lazy(() => import("./pages/SystemSettingsPage").then(m => ({ default: m.SystemSettingsPage })));
const AdminManagementPage = lazy(() => import("./pages/AdminManagementPage").then(m => ({ default: m.AdminManagementPage })));
const RankingAgentPage = lazy(() => import("./pages/RankingAgentPage").then(m => ({ default: m.RankingAgentPage })));
const NotificationCampaignPage = lazy(() => import("./pages/NotificationCampaignPage").then(m => ({ default: m.NotificationCampaignPage })));
const NoAccessPage = lazy(() => import("./pages/NoAccessPage").then(m => ({ default: m.NoAccessPage })));
const NotFoundPage = lazy(() => import("./pages/NotFoundPage").then(m => ({ default: m.NotFoundPage })));

const PageLoader = () => (
  <div className="flex items-center justify-center h-full p-8">
    <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
  </div>
);

const AppRoutes = () => {
  const { t } = useI18n();
  const { role } = useAuth();
  const { can } = usePermissions();

  const { learners, content, growth, system } = t.nav.groups;
  // Units and lessons are reached from Courses; their routes stay, the sidebar entries do not.
  const adminNav: NavItem[] = [
    { to: "/admin", label: t.nav.dashboard, icon: <LayoutDashboard size={18} /> },
    { to: "/admin/users", permission: "users:read", label: t.nav.userManagement, icon: <Users size={18} />, group: learners },
    { to: "/admin/achievements", permission: "achievements:read", label: t.nav.achievements, icon: <Trophy size={18} />, group: learners },
    { to: "/admin/ranking-agent", permission: "ranking:read", label: t.nav.rankingAgent, icon: <Swords size={18} />, group: learners },
    { to: "/admin/courses", permission: "courses:read", label: t.nav.courses, icon: <BookOpen size={18} />, group: content },
    { to: "/admin/categories", permission: "categories:read", label: t.nav.categories, icon: <Tags size={18} />, group: content },
    { to: "/admin/ielts", permission: "ielts:read", label: t.nav.ieltsTests, icon: <GraduationCap size={18} />, group: content },
    { to: "/admin/topics", permission: "topics:read", label: t.nav.topics, icon: <MessageSquare size={18} />, group: content },
    { to: "/admin/vocabulary", permission: "content:read", label: t.nav.vocabulary, icon: <Languages size={18} />, group: content },
    { to: "/admin/content-lab", permission: "content:read", label: t.nav.grammarTest, icon: <PenTool size={18} />, group: content },
    { to: "/admin/content-qa", permission: "content_agent:read", label: t.nav.contentQaQueue, icon: <ClipboardCheck size={18} />, group: content },
    { to: "/admin/kg/prerequisites", permission: "knowledge_graph:read", label: t.nav.kgPrerequisites, icon: <GitBranch size={18} />, group: content },
    { to: "/admin/productive-labels", permission: "productive_labels:rate", label: t.nav.productiveLabels, icon: <Scale size={18} />, group: content },
    { to: "/admin/productive-labels/report", permission: "productive_labels:read", label: t.nav.productiveLabelReport, icon: <ListChecks size={18} />, group: content },
    { to: "/admin/content-analytics", permission: "analytics:read", label: t.nav.contentAnalytics, icon: <BarChart3 size={18} />, group: content },
    { to: "/admin/activation", permission: "analytics:read", label: t.nav.activationFunnel, icon: <Filter size={18} />, group: growth },
    { to: "/admin/shop", permission: "shop:read", label: t.nav.shop, icon: <ShoppingBag size={18} />, group: growth },
    { to: "/admin/notification-campaign", permission: "notifications:read", label: t.nav.notificationCampaign, icon: <Bell size={18} />, group: growth },
    { to: "/admin/ads", permission: "banners:read", label: t.nav.bannerAds, icon: <Megaphone size={18} />, group: growth },
    { to: "/admin/gem-ledger", permission: "gifts:read", label: t.nav.gemLedger, icon: <Gem size={18} />, group: growth },
    { to: "/admin/ai-quality", permission: "ops:read", label: t.nav.aiQuality, icon: <Gauge size={18} />, group: system },
    { to: "/admin/ai-reports", permission: "ai_reports:read", label: t.nav.aiReports, icon: <Flag size={18} />, group: system },
    { to: "/admin/ai-monitoring", permission: "ops:read", label: t.nav.aiMonitoring, icon: <Bot size={18} />, group: system },
    { to: "/admin/logs", permission: "rbac:read", label: t.nav.logs, icon: <ScrollText size={18} />, group: system },
    { to: "/admin/roles", permission: "rbac:read", label: t.nav.roles, icon: <KeyRound size={18} />, group: system },
    { to: "/admin/ops", permission: "ops:read", label: t.nav.opsCenter, icon: <Radar size={18} />, group: system },
    { to: "/admin/monitoring", permission: "ops:read", label: t.nav.monitoring, icon: <Activity size={18} />, group: system },
    { to: "/admin/settings", permission: "ops:read", label: t.nav.settings, icon: <Settings size={18} />, group: system },
    ...(role === "super_admin" ? [{ to: "/super", label: t.nav.superDashboard, icon: <ArrowLeft size={18} />, group: system }] : []),
  ];

  const superNav: NavItem[] = [
    { to: "/super", label: t.nav.superDashboard, icon: <Shield size={18} /> },
    { to: "/super/admins", label: t.nav.adminManagement, icon: <Users size={18} /> },
    { to: "/super/partner-keys", label: t.nav.partnerKeys, icon: <Handshake size={18} /> },
    { to: "/super/db", label: t.nav.database, icon: <Database size={18} /> },
    { to: "/super/ai-models", label: t.nav.aiModels, icon: <Bot size={18} /> },
    { to: "/admin", label: t.nav.adminZone, icon: <ArrowRight size={18} /> },
  ];

  return (
    <Suspense fallback={<PageLoader />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/no-access" element={<NoAccessPage />} />

        <Route element={<RequireAuth />}>
          <Route path="/" element={<RoleRedirectPage />} />

          <Route element={<RequireRole allowed={["admin", "super_admin"]} />}>
            <Route element={<AppShell title={t.appShell.adminDashboard} role="admin" navItems={adminNav.filter((item) => !item.permission || can(item.permission))} />}>
              <Route path="/admin" element={<EnhancedAdminDashboard />} />
              <Route path="/admin/users" element={<UserManagementPage />} />
              <Route path="/admin/courses" element={<CoursesPage />} />
              <Route path="/admin/categories" element={<CategoriesPage />} />
              <Route path="/admin/gem-ledger" element={<GemLedgerPage />} />
              <Route path="/admin/ielts" element={<IeltsTestsPage />} />
              <Route path="/admin/courses/:courseId/units" element={<UnitsPage />} />
              <Route path="/admin/courses/:courseId/units/:unitId/lessons" element={<LessonsPage />} />
              <Route path="/admin/courses/:courseId/units/:unitId/lessons/:lessonId/exercises" element={<LessonExercisesPage />} />
              <Route path="/admin/units" element={<UnitsPage />} />
              <Route path="/admin/lessons" element={<LessonsPage />} />
              <Route path="/admin/topics" element={<TopicsPage />} />
              <Route path="/admin/content-lab" element={<ContentLabPage />} />
              <Route path="/admin/content-qa" element={<ContentQaQueuePage />} />
              <Route path="/admin/kg/prerequisites" element={<KgPrerequisitesPage />} />
              <Route path="/admin/ai-reports" element={<AiReportsPage />} />
              <Route path="/admin/productive-labels" element={<ProductiveLabelingPage />} />
              <Route path="/admin/productive-labels/report" element={<ProductiveLabelReportPage />} />
              <Route path="/admin/content-analytics" element={<ContentAnalyticsPage />} />
              <Route path="/admin/activation" element={<ActivationFunnelPage />} />
              <Route path="/admin/ai-quality" element={<AiQualityDashboardPage />} />
              <Route path="/admin/ai-monitoring" element={<AiMonitoringPage />} />
              <Route path="/admin/vocabulary" element={<VocabularyPage />} />
              <Route path="/admin/achievements" element={<AchievementsPage />} />
              <Route path="/admin/shop" element={<ShopPage />} />
              <Route path="/admin/ranking-agent" element={<RankingAgentPage />} />
              <Route path="/admin/notification-campaign" element={<NotificationCampaignPage />} />
              <Route path="/admin/ads" element={<AdsPage />} />
              <Route path="/admin/logs" element={<LogsPage />} />
              <Route path="/admin/roles" element={<RolesPermissionsPage />} />
              <Route path="/admin/ops" element={<OpsCenterPage />} />
              <Route path="/admin/monitoring" element={<MonitoringPage />} />
              <Route path="/admin/settings" element={<SystemSettingsPage />} />
            </Route>
          </Route>

          <Route element={<RequireRole allowed={["super_admin"]} />}>
            <Route element={<AppShell title={t.appShell.superAdmin} role="super_admin" navItems={superNav} />}>
              <Route path="/super" element={<SuperAdminDashboard />} />
              <Route path="/super/admins" element={<AdminManagementPage />} />
              <Route path="/super/partner-keys" element={<PartnerKeysPage />} />
              <Route path="/super/db" element={<DatabasePage />} />
              <Route path="/super/ai-models" element={<AiModelsPage />} />
            </Route>
          </Route>
        </Route>

        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
};

const App = () => {
  return (
    <I18nProvider>
      <ConfirmProvider>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </ConfirmProvider>
    </I18nProvider>
  );
};

export default App;
