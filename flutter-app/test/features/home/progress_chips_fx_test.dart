import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/progress_chips_row.dart';
import 'package:lexilingo_app/features/level/level.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/home_header.dart';
import 'package:lexilingo_app/features/notifications/presentation/providers/notification_provider.dart';
import 'package:provider/provider.dart';

class _Auth extends Fake with ChangeNotifier implements AuthProvider {
  @override
  Null get currentUser => null;
}

class _Notifications extends Fake
    with ChangeNotifier
    implements NotificationProvider {
  @override
  int unreadCount = 1;

  void update(int count) {
    unreadCount = count;
    notifyListeners();
  }
}

class _Status extends Fake implements LevelStatus {
  _Status(this.totalXP);

  @override
  final int totalXP;
}

class _Level extends ChangeNotifier implements LevelProvider {
  @override
  LevelStatus get levelStatus => _Status(totalXP);

  @override
  int displayLevel = 3;

  @override
  int totalXP = 50;
  @override
  bool isLoading = false;
  @override
  Map<String, dynamic> rawLevelFull = {'total_xp': 50};

  void update(int value, {bool pending = false}) {
    totalXP = value;
    isLoading = pending;
    if (!pending) rawLevelFull = {'total_xp': value};
    notifyListeners();
  }

  void setLevel(int value) {
    displayLevel = value;
    notifyListeners();
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Challenges extends Fake
    with ChangeNotifier
    implements DailyChallengesProvider {
  @override
  List<Never> get challenges => const [];
}

class _Shop extends Fake with ChangeNotifier implements GamificationProvider {
  @override
  List<Never> get activeBoosts => const [];
}

void main() {
  testWidgets('header keeps its gradient avatar ring, XP pill and bell frame', (
    tester,
  ) async {
    final notifications = _Notifications();
    final level = _Level();
    addTearDown(level.dispose);
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<LevelProvider>.value(value: level),
          ChangeNotifierProvider<AuthProvider>.value(value: _Auth()),
          ChangeNotifierProvider<NotificationProvider>.value(
            value: notifications,
          ),
        ],
        child: const MaterialApp(home: Scaffold(body: HomeHeader())),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('50 XP'), findsOneWidget);
    expect(find.bySemanticsLabel('home.openProfile'), findsOneWidget);
    expect(
      find.bySemanticsLabel('home.notificationsSemantics'),
      findsOneWidget,
    );
    expect(
      find.byWidgetPredicate(
        (w) =>
            w is Container &&
            w.decoration is BoxDecoration &&
            (w.decoration! as BoxDecoration).gradient is SweepGradient,
      ),
      findsOneWidget,
    );
    level.update(75);
    await tester.pumpAndSettle();
    expect(find.text('75 XP'), findsOneWidget);
  });

  testWidgets('header shows a dash, not 0 XP, until the total is known', (
    tester,
  ) async {
    final level = _Level()
      ..totalXP = 0
      ..rawLevelFull = {};
    addTearDown(level.dispose);
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<LevelProvider>.value(value: level),
          ChangeNotifierProvider<AuthProvider>.value(value: _Auth()),
          ChangeNotifierProvider<NotificationProvider>.value(
            value: _Notifications(),
          ),
        ],
        child: const MaterialApp(home: Scaffold(body: HomeHeader())),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('—'), findsOneWidget);
    expect(find.text('0 XP'), findsNothing);
  });

  testWidgets('level chip counts changes but only pops upward', (tester) async {
    final level = _Level();
    addTearDown(level.dispose);
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<LevelProvider>.value(value: level),
          ChangeNotifierProvider<DailyChallengesProvider>.value(
            value: _Challenges(),
          ),
          ChangeNotifierProvider<GamificationProvider>.value(value: _Shop()),
        ],
        child: const MaterialApp(home: Scaffold(body: ProgressChipsRow())),
      ),
    );
    expect(FxFrameMonitor.instance.activeEffects, 0);
    level.rawLevelFull = {};
    level.setLevel(1);
    await tester.pump();
    expect(tester.widget<FxCount>(find.byType(FxCount)).value, isNull);
    level.rawLevelFull = {'total_xp': 50};
    level.setLevel(3);
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 0);
    level.setLevel(4);
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 2);
    await tester.pumpAndSettle();
    level.setLevel(4);
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 0);
    level.setLevel(3);
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
  });
}
