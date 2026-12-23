import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/chat/presentation/providers/story_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/practice/presentation/pages/practice_lab_page.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Strings extends AssetLoader {
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Auth extends Fake with ChangeNotifier implements AuthProvider {
  @override
  bool get isAuthenticated => false;
  @override
  Null get user => null;
}

class _Rewards extends Fake
    with ChangeNotifier
    implements GamificationProvider {
  @override
  Future<Null> loadPendingStarterReward() async => null;
}

class _Story extends Fake with ChangeNotifier implements StoryProvider {
  @override
  Future<void> preWarmRecents(String userId) async {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  testWidgets(
    'Practice stays selected and scrolled across bottom bar and both rails',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(839, 700);
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        EasyLocalization(
          path: 'assets/i18n',
          assetLoader: _Strings(),
          supportedLocales: const [Locale('en')],
          startLocale: const Locale('en'),
          child: Builder(
            builder: (context) => MultiProvider(
              providers: [
                ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth()),
                ChangeNotifierProvider<StoryProvider>(create: (_) => _Story()),
                ChangeNotifierProvider<GamificationProvider>(
                  create: (_) => _Rewards(),
                ),
                ChangeNotifierProvider(create: (_) => ProficiencyProvider()),
              ],
              child: MaterialApp(
                locale: context.locale,
                localizationsDelegates: context.localizationDelegates,
                supportedLocales: context.supportedLocales,
                home: const MainScreen(initialIndex: 3),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      final practice = find.byType(PracticeLabPage);
      final original = tester.state(practice);
      final scroll = find.descendant(
        of: practice,
        matching: find.byType(Scrollable),
      );
      double offset() => tester.state<ScrollableState>(scroll).position.pixels;
      await tester.drag(scroll, const Offset(0, -120));
      await tester.pumpAndSettle();
      final distance = offset();
      expect(distance, greaterThan(0));

      final rail = find.byType(NavigationRail);
      final selectedPractice = find.byWidgetPredicate(
        (widget) =>
            widget is Semantics &&
            widget.properties.label == 'Practice' &&
            widget.properties.selected == true,
      );
      expect(selectedPractice, findsOneWidget);
      for (final size in const [
        Size(840, 700),
        Size(1100, 280),
        Size(1139, 280),
        Size(1140, 280),
        Size(1152, 280),
        Size(1440, 280),
        Size(839, 700),
      ]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(tester.state(practice), same(original));
        expect(offset(), closeTo(distance, 0.01));
        if (size.width < 840) {
          expect(rail, findsNothing);
          expect(selectedPractice, findsOneWidget);
        } else {
          final nav = tester.widget<NavigationRail>(rail);
          expect(nav.selectedIndex, 3);
          if (size.width >= 1100) {
            expect(tester.getSize(practice).width, greaterThanOrEqualTo(960));
          }
          final extended = size.width >= 1140;
          expect(nav.extended, extended);
          expect(
            nav.labelType,
            extended
                ? NavigationRailLabelType.none
                : NavigationRailLabelType.selected,
          );
          for (final (index, tab) in nav.destinations.indexed) {
            final fade = find
                .ancestor(
                  of: find.byWidget(tab.label),
                  matching: find.byType(FadeTransition),
                )
                .first;
            expect(
              tester.widget<FadeTransition>(fade).opacity.value,
              extended || index == 3 ? 1 : 0,
            );
          }
        }
      }
      // Let the deferred prefetch discover that this is a signed-out session.
      await tester.pump(const Duration(seconds: 5));
    },
  );
}
