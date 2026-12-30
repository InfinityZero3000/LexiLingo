import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/deferred_library.dart';
import 'package:lexilingo_app/core/navigation/account_screens.dart'
    deferred as account;
import 'package:lexilingo_app/core/navigation/deferred_page.dart';
import 'package:lexilingo_app/core/navigation/study_screens.dart'
    deferred as study;
import 'package:lexilingo_app/core/widgets/app_splash.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart'
    deferred as main_screen;

/// Screens opened from several places. Building one directly puts all of its
/// code, and all it can reach, into the file the web runs before its first page.
/// Three downloads, not one per screen: every separate library multiplies the
/// shared parts the browser has to fetch (19 of them made 328 for the first).
abstract final class DeferredScreens {
  static final mainLibrary = DeferredLibrary(main_screen.loadLibrary);
  static final _study = DeferredLibrary(study.loadLibrary);
  static final _account = DeferredLibrary(account.loadLibrary);

  /// What a learner opens next from the main screen, most likely first.
  static final afterMain = <DeferredLibrary>[_study, _account];

  static Timer? _mainSoon;

  /// For a visitor who has yet to sign in: the main screen's code comes while
  /// they read the first page, after its opening animation.
  static void fetchMainSoon() {
    if (!kIsWeb) return;
    _mainSoon ??= Timer(
      const Duration(seconds: 3),
      () => mainLibrary.load().ignore(),
    );
  }

  /// Off the web nothing is fetched: loading up front lets every page, and its
  /// hero, be built in the frame it is opened.
  static Future<void> loadAll() => Future.wait([
    for (final library in [mainLibrary, ...afterMain]) library.load(),
  ]);

  static Widget mainScreen({
    int initialIndex = 0,
    Widget? placeholder,
    VoidCallback? onSettled,
  }) => DeferredPage(
    library: mainLibrary,
    placeholder: placeholder ?? const Scaffold(body: AppSplash()),
    onSettled: onSettled,
    builder: (_) => main_screen.MainScreen(initialIndex: initialIndex),
  );

  static Widget achievementsScreen() => DeferredPage(
    library: _account,
    builder: (_) => account.AchievementsScreen(),
  );

  static Widget courseDetail({
    required String courseId,
    String? heroTag,
    String? initialThumbnailUrl,
    String? fallbackThumbnailUrl,
  }) => DeferredPage(
    library: _study,
    builder: (_) => study.CourseDetailScreen(
      courseId: courseId,
      heroTag: heroTag,
      initialThumbnailUrl: initialThumbnailUrl,
      fallbackThumbnailUrl: fallbackThumbnailUrl,
    ),
  );

  static Widget courseList() =>
      DeferredPage(library: _study, builder: (_) => study.CourseListScreen());

  static Widget editProfile() => DeferredPage(
    library: _account,
    builder: (_) => account.EditProfileScreen(),
  );

  static Widget flashcardReview() => DeferredPage(
    library: _study,
    builder: (_) => study.FlashcardReviewScreen(),
  );

  static Widget leaderboardScreen() => DeferredPage(
    library: _account,
    builder: (_) => account.LeaderboardScreen(),
  );

  static Widget learningSession({
    required String lessonId,
    required String courseId,
    bool newlyEnrolled = false,
  }) => DeferredPage(
    library: _study,
    builder: (_) => study.LearningSessionScreen(
      lessonId: lessonId,
      courseId: courseId,
      newlyEnrolled: newlyEnrolled,
    ),
  );

  static Widget legalPage({required bool terms}) => DeferredPage(
    library: _account,
    builder: (_) => account.LegalPage(
      type: terms
          ? account.LegalPageType.termsOfService
          : account.LegalPageType.privacyPolicy,
    ),
  );

  static Widget levelExam() =>
      DeferredPage(library: _account, builder: (_) => account.LevelExamPage());

  static Widget lexiChat() =>
      DeferredPage(library: _account, builder: (_) => account.LexiChatPage());

  static Widget lexiHub({required bool isActive}) => DeferredPage(
    library: _account,
    builder: (_) => account.LexiHubPage(isActive: isActive),
  );

  static Widget paywallScreen() =>
      DeferredPage(library: _account, builder: (_) => account.PaywallScreen());

  static Widget placementTest() => DeferredPage(
    library: _account,
    builder: (_) => account.PlacementTestPage(),
  );

  static Widget practiceLab() => DeferredPage(
    library: _account,
    builder: (_) => account.PracticeLabPage(),
  );

  static Widget profilePage({required bool isActive}) => DeferredPage(
    library: _account,
    builder: (_) => account.ProfilePage(isActive: isActive),
  );

  static Widget settingsPage() =>
      DeferredPage(library: _account, builder: (_) => account.SettingsPage());

  static Widget shopScreen() =>
      DeferredPage(library: _account, builder: (_) => account.ShopScreen());

  static Widget socialScreen() =>
      DeferredPage(library: _account, builder: (_) => account.SocialScreen());

  static Widget wordOfDay() =>
      DeferredPage(library: _study, builder: (_) => study.WordOfDayScreen());
}
