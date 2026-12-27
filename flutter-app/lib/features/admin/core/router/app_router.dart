import '../../features/console/monitor_screen.dart';
import '../../features/console/partner_screen.dart';
import '../../features/console/prerequisite_screen.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import '../../features/auth/presentation/admin_gate_screens.dart';
import '../../features/auth/presentation/auth_provider.dart';
import '../../features/dashboard/presentation/dashboard_screen.dart';
import '../../features/curriculum/presentation/curriculum_screen.dart';
import '../../features/curriculum/presentation/course_detail_screen.dart';
import '../../features/curriculum/presentation/units_lessons_screen.dart';
import '../../features/users/presentation/users_screen.dart';
import '../../features/users/presentation/user_detail_screen.dart';
import '../../features/gem_ledger/presentation/gem_ledger_screen.dart';
import '../../features/settings/presentation/settings_screen.dart';
import '../../features/analytics/presentation/analytics_screen.dart';
import '../../features/vocabulary/presentation/vocabulary_screen.dart';
import '../../features/grammar/presentation/grammar_tests_screen.dart';
import '../../features/gamification/presentation/achievements_shop_screen.dart';
import '../../features/super_admin/presentation/super_dashboard_screen.dart';
import '../../features/super_admin/presentation/system_health_screen.dart';
import '../../features/super_admin/presentation/admin_management_screen.dart';
import '../../features/system_logs/presentation/logs_screen.dart';
import '../../features/ads/presentation/ads_screen.dart';
import '../../features/topics/presentation/topics_screen.dart';
import '../../features/categories/presentation/categories_screen.dart';
import '../../features/ielts/presentation/ielts_screen.dart';
import '../../features/system_settings/presentation/system_settings_screen.dart';
import '../../features/content_lab/presentation/content_lab_screen.dart';
import '../../features/content_qa/presentation/content_qa_screen.dart';
import '../../features/notification_campaign/presentation/notification_campaign_screen.dart';
import '../../features/ranking_agent/presentation/ranking_agent_screen.dart';
import '../../features/lesson_exercises/presentation/lesson_exercises_screen.dart';
import '../../features/system/presentation/screens/ai_quality_screen.dart';
import '../../features/system/presentation/screens/ops_center_screen.dart';
import '../../features/system/presentation/screens/roles_screen.dart';
import '../../shared/widgets/admin_shell.dart';
import '../navigation/admin_access.dart';
import '../permissions/admin_permissions.dart';
import '../../features/auth/data/auth_repository.dart' show AdminUser;

final _rootNavigatorKey = GlobalKey<NavigatorState>();
final _shellNavigatorKey = GlobalKey<NavigatorState>();

const _gatePaths = {'/splash', '/no-access', '/load-error'};

/// Where to send the admin from [location], or null to let them stay.
///
/// There is no login: the panel borrows the learner session. While the
/// account is being checked (or the panel is closing, with no session) it
/// waits on /splash; an account without an admin role gets /no-access; a
/// failed check gets /load-error. Once signed in as an admin, a route the
/// role may not open (a super-admin page, a permission it lacks) goes to
/// /dashboard.
@visibleForTesting
String? adminRedirect({
  required AuthState state,
  required String location,
  required AdminUser? user,
  required AdminPermissions permissions,
}) {
  String gate(String path) => location == path ? '' : path;
  switch (state) {
    case AuthState.unknown:
    case AuthState.unauthenticated:
      final to = gate('/splash');
      return to.isEmpty ? null : to;
    case AuthState.forbidden:
      final to = gate('/no-access');
      return to.isEmpty ? null : to;
    case AuthState.failed:
      final to = gate('/load-error');
      return to.isEmpty ? null : to;
    case AuthState.authenticated:
      break;
  }
  if (_gatePaths.contains(location)) return '/dashboard';
  if (adminAccessPending(location, permissions)) return null;
  final allowed = adminMayOpen(
    location,
    isSuperAdmin: user?.isSuperAdmin ?? false,
    permissions: permissions,
  );
  return allowed ? null : '/dashboard';
}

GoRouter createRouter(AuthProvider authProvider, AdminPermissions permissions) {
  return GoRouter(
    navigatorKey: _rootNavigatorKey,
    initialLocation: '/splash',
    refreshListenable: Listenable.merge([authProvider, permissions]),
    redirect: (context, state) => adminRedirect(
      state: authProvider.state,
      location: state.matchedLocation,
      user: authProvider.user,
      permissions: permissions,
    ),
    routes: [
      GoRoute(
        path: '/splash',
        parentNavigatorKey: _rootNavigatorKey,
        builder: (_, __) => const AdminSplashScreen(),
      ),
      GoRoute(
        path: '/no-access',
        parentNavigatorKey: _rootNavigatorKey,
        builder: (_, __) => const AdminNoAccessScreen(),
      ),
      GoRoute(
        path: '/load-error',
        parentNavigatorKey: _rootNavigatorKey,
        builder: (_, __) => const AdminLoadErrorScreen(),
      ),
      ShellRoute(
        navigatorKey: _shellNavigatorKey,
        builder: (context, state, child) => AdminShell(child: child),
        routes: [
          GoRoute(
            path: '/shop',
            builder: (_, __) => const AchievementsShopScreen(startShop: true),
          ),
          GoRoute(
            path: '/kg/prerequisites',
            builder: (_, __) => const PrerequisiteScreen(),
          ),
          GoRoute(
            path: '/content-analytics',
            builder: (_, __) => AnalyticsScreen(initialTab: 1),
          ),
          GoRoute(
            path: '/activation',
            builder: (_, __) => AnalyticsScreen(initialTab: 2),
          ),
          GoRoute(
            path: '/ai-monitoring',
            builder: (_, __) => const MonitorScreen(MonitorMode.chat),
          ),
          GoRoute(
            path: '/super/partner-keys',
            builder: (_, __) => const PartnerScreen(),
          ),
          GoRoute(
            path: '/super/ai-models',
            builder: (_, __) => const MonitorScreen(MonitorMode.models),
          ),
          GoRoute(
            path: '/super/db',
            builder: (_, __) => const MonitorScreen(MonitorMode.database),
          ),
          // ── Overview ──────────────────────────────────────────────────────
          GoRoute(
            path: '/dashboard',
            builder: (_, __) => const DashboardScreen(),
          ),

          // ── Content ───────────────────────────────────────────────────────
          GoRoute(
            path: '/curriculum',
            builder: (_, __) => const CurriculumScreen(),
            routes: [
              GoRoute(
                path: 'course/:id',
                parentNavigatorKey: _rootNavigatorKey,
                builder: (_, state) =>
                    CourseDetailScreen(courseId: state.pathParameters['id']!),
              ),
              GoRoute(
                path: 'units',
                parentNavigatorKey: _rootNavigatorKey,
                builder: (_, state) {
                  final args = state.extra as Map<String, dynamic>? ?? {};
                  return UnitsLessonsScreen(
                    unitId: args['unitId'] ?? '',
                    unitTitle: args['unitTitle'] ?? 'Unit',
                  );
                },
              ),
              GoRoute(
                path: 'lesson/:id',
                parentNavigatorKey: _rootNavigatorKey,
                builder: (_, state) {
                  final args = state.extra as Map<String, dynamic>? ?? {};
                  return LessonExercisesScreen(
                    lessonId: state.pathParameters['id']!,
                    lessonTitle: args['lessonTitle'] ?? 'Lesson',
                  );
                },
              ),
            ],
          ),
          GoRoute(
            path: '/categories',
            builder: (_, __) => const CategoriesScreen(),
          ),
          GoRoute(path: '/topics', builder: (_, __) => const TopicsScreen()),
          GoRoute(path: '/ielts', builder: (_, __) => const IeltsScreen()),
          GoRoute(
            path: '/vocabulary',
            builder: (_, __) => const VocabularyScreen(),
          ),
          GoRoute(
            path: '/grammar',
            builder: (_, __) => const GrammarTestsScreen(),
          ),
          GoRoute(
            path: '/content-lab',
            builder: (_, __) => const ContentLabScreen(),
          ),
          GoRoute(path: '/analytics', builder: (_, __) => AnalyticsScreen()),

          // ── Users ─────────────────────────────────────────────────────────
          GoRoute(
            path: '/users',
            builder: (_, __) => const UsersScreen(),
            routes: [
              GoRoute(
                path: ':id',
                parentNavigatorKey: _rootNavigatorKey,
                builder: (_, state) =>
                    UserDetailScreen(userId: state.pathParameters['id']!),
              ),
            ],
          ),
          GoRoute(
            path: '/gem-ledger',
            builder: (_, __) => const GemLedgerScreen(),
          ),

          // ── Gamification ──────────────────────────────────────────────────
          GoRoute(
            path: '/achievements',
            builder: (_, __) => const AchievementsShopScreen(),
          ),

          // ── System ────────────────────────────────────────────────────────
          GoRoute(path: '/ads', builder: (_, __) => const AdsScreen()),
          GoRoute(path: '/logs', builder: (_, __) => LogsScreen()),
          GoRoute(
            path: '/content-qa',
            builder: (_, __) => const ContentQaScreen(),
          ),
          GoRoute(
            path: '/notification-campaign',
            builder: (_, __) => const NotificationCampaignScreen(),
          ),
          GoRoute(
            path: '/ranking-agent',
            builder: (_, __) => const RankingAgentScreen(),
          ),
          GoRoute(path: '/ops', builder: (_, __) => OpsCenterScreen()),
          GoRoute(path: '/ai-quality', builder: (_, __) => AiQualityScreen()),
          GoRoute(path: '/roles', builder: (_, __) => RolesScreen()),
          GoRoute(
            path: '/system-health',
            builder: (_, __) => SystemHealthScreen(),
          ),
          GoRoute(
            path: '/system-settings',
            builder: (_, __) => SystemSettingsScreen(),
          ),
          GoRoute(
            path: '/settings',
            builder: (_, __) => const SettingsScreen(),
          ),

          // ── Super Admin ───────────────────────────────────────────────────
          GoRoute(
            path: '/super/dashboard',
            builder: (_, __) => const SuperDashboardScreen(),
          ),
          GoRoute(
            path: '/super/admins',
            builder: (_, __) => AdminManagementScreen(),
          ),
        ],
      ),
    ],
  );
}
