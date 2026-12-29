import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/achievements/data/models/achievement_model.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/admin/features/gem_ledger/data/gem_models.dart';
import 'package:lexilingo_app/features/admin/features/users/presentation/gift_gems_sheet.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/streak_indicator.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/league_card.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/features/mistakes/presentation/pages/mistake_notebook_page.dart';
import 'package:lexilingo_app/features/notifications/domain/entities/notification_entity.dart';
import 'package:lexilingo_app/features/notifications/presentation/pages/notifications_page.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/pronunciation_evaluation_entity.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/vocabulary_speaking_practice_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FileLoader extends AssetLoader {
  const _FileLoader();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async {
    final code = locale.languageCode;
    return jsonDecode(File('$path/$code.json').readAsStringSync())
        as Map<String, dynamic>;
  }
}

Future<void> _pump(WidgetTester tester, Widget home) async {
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en'), Locale('vi')],
      startLocale: const Locale('vi'),
      saveLocale: false,
      path: 'assets/i18n',
      assetLoader: const _FileLoader(),
      child: Builder(
        builder: (context) => MaterialApp(
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          home: home,
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

class _Mistakes extends MistakeNotebookRepository {
  final List<MistakeNotebookEntry> entries;

  const _Mistakes(this.entries);

  @override
  Future<List<MistakeNotebookEntry>> getEntries({
    bool localOnly = false,
  }) async => entries;
}

NotificationEntity _notification(
  NotificationType type,
  Map<String, dynamic> data,
) => NotificationEntity(
  id: 'notification-id',
  type: type,
  title: 'Server title',
  body: 'Server body',
  timestamp: DateTime(2026),
  data: data,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  testWidgets('league and streak labels use Vietnamese copy', (tester) async {
    await _pump(
      tester,
      const Scaffold(
        body: Column(
          children: [
            LeagueCard(
              status: LeagueStatusEntity(
                league: 'bronze',
                currentRank: 1,
                xpEarned: 50,
              ),
              selectedEntry: LeaderboardEntryEntity(
                rank: 1,
                userId: 'me',
                username: 'me',
                displayName: 'Learner',
                xpEarned: 50,
                isCurrentUser: true,
              ),
            ),
            StreakIndicator(streakDays: 2),
          ],
        ),
      ),
    );

    expect(find.text('Giải hạng Đồng'), findsOneWidget);
    expect(find.text('BẠN'), findsOneWidget);
    expect(find.text('chuỗi ngày'), findsOneWidget);
  });

  testWidgets('legacy and current mistake titles translate at display time', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1000, 2200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    const entries = [
      ('topic_chat', 'Topic Chat'),
      ('topic_chat', 'topic_chat'),
      ('game_grammar_quiz', 'Grammar Quiz - Modal Verbs'),
      ('game_grammar_quiz', 'game_grammar_quiz:Modal Verbs'),
      ('book_quiz', 'An authored book title'),
      ('book_quiz', 'Book quiz'),
      ('news_quiz', 'news_quiz'),
    ];
    await _pump(
      tester,
      MistakeNotebookPage(
        repository: _Mistakes([
          for (final (index, (type, title)) in entries.indexed)
            MistakeNotebookEntry(
              id: 'mistake-$index',
              sourceId: 'source-$index',
              sourceType: type,
              sourceTitle: title,
              question: 'Choose the correct answer',
              selectedAnswer: 'a',
              correctAnswer: 'b',
              explanation: '',
              skill: 'grammar',
              createdAt: DateTime(2026),
            ),
        ]),
      ),
    );

    expect(find.text('Trò chuyện theo chủ đề'), findsNWidgets(2));
    expect(find.textContaining('– Modal Verbs'), findsNWidgets(2));
    expect(find.text('An authored book title'), findsOneWidget);
    expect(find.text('Book quiz'), findsNothing);
    expect(find.text('news_quiz'), findsNothing);
    expect(find.text('Quiz tin tức'), findsNWidgets(2));
  });

  testWidgets('gem gift reason hint interpolates the minimum length', (
    tester,
  ) async {
    await _pump(
      tester,
      Scaffold(
        body: GiftGemsSheet(
          recipientName: 'Learner',
          loadUsage: () async => const GemUsage(
            role: 'admin',
            maxPerAction: 50,
            dailyBudget: 500,
            spentToday: 0,
            remainingToday: 500,
            itemGiftMaxQty: 1,
          ),
          send: (_, _) async {},
        ),
      ),
    );

    expect(
      find.textContaining('Ít nhất $giftReasonMinLength ký tự.'),
      findsOneWidget,
    );
    expect(find.textContaining('{min}'), findsNothing);
  });

  testWidgets(
    'achievement slug resolves catalog text and preserves custom copy',
    (tester) async {
      await _pump(tester, const Scaffold());
      final serverBadge = {
        'id': '5ab4c850-aafe-4db6-9d2e-043834904329',
        'name': 'Server badge',
        'description': 'Server description',
        'condition_type': 'game_complete',
        'condition_value': 1,
        'category': 'games',
        'rarity': 'common',
        'xp_reward': 20,
        'gems_reward': 10,
      };
      final builtIn = AchievementModel.fromJson({
        ...serverBadge,
        'slug': 'game_starter',
      });
      expect(builtIn.localizedName(), 'Tân thủ trò chơi');
      expect(builtIn.localizedDescription(), 'Hoàn thành trò chơi đầu tiên.');
      final unlocked = UnlockedAchievementModel.fromJson({
        ...serverBadge,
        'slug': 'game_starter',
      });
      expect(unlocked.localizedName(), 'Tân thủ trò chơi');

      for (final slug in [null, 'custom_badge']) {
        final custom = AchievementModel.fromJson({
          ...serverBadge,
          'slug': slug,
        });
        expect(custom.localizedName(), 'Server badge');
        expect(custom.localizedDescription(), 'Server description');
      }
    },
  );

  testWidgets('notification copy uses payload data and server fallback', (
    tester,
  ) async {
    await _pump(tester, const Scaffold());
    final gift = _notification(NotificationType.system, {
      'gift_type': 'gems',
      'gift_desc': '25 Gems',
      'amount': 25,
      'reason': 'Great work!',
    });
    expect(gift.localizedTitle(), 'Quà tặng từ LexiLingo');
    expect(
      gift.localizedBody(),
      'Bạn nhận được 25 đá quý. Lời nhắn: Great work!',
    );

    final legacyGift = _notification(NotificationType.system, {
      'gift_type': 'gems',
      'gift_desc': '25 Gems',
    });
    expect(legacyGift.localizedBody(), 'Server body');

    final follower = _notification(NotificationType.social, {
      'follower_id': 'id',
      'follower_username': 'Minh',
    });
    expect(follower.localizedTitle(), 'Người theo dõi mới');
    expect(follower.localizedBody(), 'Minh đã bắt đầu theo dõi bạn.');

    final generic = _notification(NotificationType.social, {});
    expect(generic.localizedTitle(), 'Server title');
    expect(generic.localizedBody(), 'Server body');
  });

  testWidgets('pronunciation copy follows stars with server fallback', (
    tester,
  ) async {
    await _pump(tester, const Scaffold());
    const labels = {3: 'Tuyệt vời', 2: 'Tốt', 1: 'Thử lại nhé', 0: 'Server'};
    for (final entry in labels.entries) {
      final evaluation = PronunciationEvaluationEntity(
        vocabularyId: 'word-id',
        targetWord: 'word',
        score: 75,
        stars: entry.key,
        feedbackLabel: 'Server',
      );
      expect(evaluation.localizedFeedback(), entry.value);
    }
  });
}
