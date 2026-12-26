import 'package:lexilingo_app/features/admin/core/theme/admin_theme_controller.dart';
import 'dart:convert';
import 'dart:io';
import 'package:lexilingo_app/features/admin/features/dashboard/presentation/dashboard_screen.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../content/fake_admin_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:lexilingo_app/features/admin/core/permissions/admin_permissions.dart';
import 'package:lexilingo_app/features/admin/features/auth/data/auth_repository.dart';
import 'package:lexilingo_app/features/admin/features/auth/presentation/auth_provider.dart';
import 'package:lexilingo_app/features/admin/shared/admin_exit_scope.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_shell.dart';
import 'package:provider/provider.dart';

class _Repo implements AuthRepository {
  _Repo(this.user);
  final AdminUser user;
  @override
  Future<AdminUser?> getMe() async => user;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

AdminUser _user({bool superAdmin = false}) => AdminUser(
  id: '1',
  email: 'a@b.c',
  displayName: 'Ada Admin',
  roleSlug: superAdmin ? 'super_admin' : 'admin',
  roleLevel: superAdmin ? 2 : 1,
  isSuperAdmin: superAdmin,
  isAdmin: true,
  hasUserAccount: true,
);

class FixtureLoader extends AssetLoader {
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('assets/i18n/vi.json').readAsStringSync());
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    dotenv.loadFromString(isOptional: true);
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  Future<FakeAdminApi> pump(
    WidgetTester tester, {
    required Size size,
    required List<String> slugs,
    bool superAdmin = false,
    ThemeMode themeMode = ThemeMode.light,
    VoidCallback? onExit,
    AdminPermissions? permissions,
  }) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = size;
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);

    final auth = AuthProvider(repository: _Repo(_user(superAdmin: superAdmin)));
    await auth.init();
    final perms =
        permissions ??
        (AdminPermissions()..apply({'all': superAdmin, 'permissions': slugs}));

    final api = FakeAdminApi(
      (o) => o.path.endsWith('/kpis')
          ? (
              200,
              {
                'kpis': {
                  'active_users_7d': 534,
                  'total_courses': 13,
                  'total_users': 2489,
                  'total_lessons_completed_today': 98,
                  'avg_dau_30d': 165,
                },
              },
            )
          : (
              200,
              {
                'data': [
                  {'total_users': 2, 'dau': 4},
                  {'total_users': 5, 'dau': 6},
                ],
              },
            ),
    );
    final router = GoRouter(
      initialLocation: '/dashboard',
      routes: [
        ShellRoute(
          builder: (_, __, child) => AdminShell(child: child),
          routes: [
            GoRoute(
              path: '/dashboard',
              builder: (_, __) => DashboardScreen(api: api.client),
            ),
            GoRoute(
              path: '/shop',
              builder: (_, __) => const Center(child: Text('shop body')),
            ),
          ],
        ),
      ],
    );
    await tester.pumpWidget(
      EasyLocalization(
        assetLoader: FixtureLoader(),
        startLocale: const Locale('vi'),
        supportedLocales: const [Locale('vi')],
        path: 'assets/i18n',
        child: Builder(
          builder: (context) => AdminExitScope(
            onExit: onExit ?? () {},
            child: MultiProvider(
              providers: [
                ChangeNotifierProvider(create: (_) => AdminThemeController()),
                ChangeNotifierProvider<AuthProvider>.value(value: auth),
                ChangeNotifierProvider<AdminPermissions>.value(value: perms),
              ],
              child: MaterialApp.router(
                locale: context.locale,
                localizationsDelegates: context.localizationDelegates,
                supportedLocales: context.supportedLocales,
                debugShowCheckedModeBanner: false,
                theme: ThemeData(
                  colorScheme: ColorScheme.fromSeed(
                    seedColor: const Color(0xffff4d00),
                  ),
                ),
                darkTheme: ThemeData(brightness: Brightness.dark),
                themeMode: themeMode,
                routerConfig: router,
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    return api;
  }

  testWidgets(
    'Vietnamese dashboard and phone menu fit a 320px dark screen at 150%',
    (tester) async {
      tester.platformDispatcher.textScaleFactorTestValue = 1.5;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      final api = await pump(
        tester,
        size: const Size(320, 640),
        themeMode: ThemeMode.dark,
        slugs: [],
        superAdmin: true,
      );
      expect(api.requests, hasLength(3));
      expect(find.text('Duyệt bài'), findsOneWidget);
      expect(find.text('2.5K'), findsOneWidget);
      AdminShell.openDrawer();
      await tester.pumpAndSettle();
      expect(find.text('Tìm công cụ'), findsOneWidget);
      final system = find.byTooltip('Tự động');
      expect(system, findsOneWidget);
      expect(tester.getSize(system).height, greaterThanOrEqualTo(48));
      await tester.tap(system);
      await tester.pumpAndSettle();
      expect(
        tester.element(system).read<AdminThemeController>().mode,
        ThemeMode.system,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a limited admin can use shortcuts without requesting analytics',
    (tester) async {
      final api = await pump(
        tester,
        size: const Size(390, 844),
        slugs: ['shop:read'],
      );
      expect(api.requests, isEmpty);
      expect(find.text('Cửa hàng'), findsOneWidget);
      expect(find.text('Duyệt bài'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a failed permission load says so and can be retried', (
    tester,
  ) async {
    var calls = 0;
    final perms = AdminPermissions(
      fetch: () async => ++calls == 1
          ? throw StateError('offline')
          : {
              'permissions': ['analytics:read', 'shop:read'],
            },
    );
    await perms.load();
    final api = await pump(
      tester,
      size: const Size(390, 844),
      slugs: const [],
      permissions: perms,
    );
    expect(api.requests, isEmpty);
    expect(find.byIcon(Icons.error_outline), findsOneWidget);
    await tester.tap(find.byType(TextButton).last);
    await tester.pumpAndSettle();
    expect(calls, 2);
    expect(find.byIcon(Icons.error_outline), findsNothing);
    expect(find.text('Cửa hàng'), findsWidgets);
    expect(api.requests, hasLength(3), reason: 'the KPIs load exactly once');
  });

  testWidgets('pull to refresh reloads permissions and the KPIs', (
    tester,
  ) async {
    var calls = 0;
    final perms = AdminPermissions(
      fetch: () async {
        calls++;
        return {
          'permissions': ['analytics:read'],
        };
      },
    );
    await perms.load();
    final api = await pump(
      tester,
      size: const Size(390, 844),
      slugs: const [],
      permissions: perms,
    );
    expect(api.requests, hasLength(3));
    await tester.fling(
      find.byType(CustomScrollView).first,
      const Offset(0, 400),
      1000,
    );
    await tester.pumpAndSettle();
    expect(calls, 2);
    expect(api.requests, hasLength(6));
  });
}
