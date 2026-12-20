// Run the same file on both revisions in a fresh process. Isolates image
// decode cost from network, login and application startup.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';

// Five pages of 12 distinct bundled images. Match the achievement grid's
// logical icon size and use the same 3x display density on both runs.
const _slugs = [
  'first_steps',
  'knowledge_seeker',
  'scholar',
  'professor',
  'getting_started',
  'week_warrior',
  'two_weeks_strong',
  'month_master',
  'quarterly_champion',
  'year_legend',
  'word_collector',
  'vocab_builder',
  'vocab_master',
  'walking_dictionary',
  'first_perfect_score',
  'accuracy_master',
  'flawless',
  'quiz_champion',
  'course_explorer',
  'course_champion',
  'voice_beginner',
  'voice_talent',
  'pronunciation_master',
  'level_25',
  'level_50',
  'level_100',
  'level_150',
  'level_200',
  'level_300',
  'level_500',
  'night_owl',
  'early_bird',
  'speed_demon',
  'grammar_guardian',
  'culture_explorer',
  'writing_wizard',
  'listening_legend',
  'social_butterfly',
  'conversation_champion',
  'feedback_friend',
  'challenge_crusher',
  'milestone_maker',
  'comeback_king',
  'game_starter',
  'game_adept',
  'game_champion',
  'review_starter',
  'review_keeper',
  'news_starter',
  'news_explorer',
  'news_scholar',
  'reading_starter',
  'reading_explorer',
  'reading_scholar',
  'mistake_reviewer',
  'mistake_keeper',
  'podcast_explorer',
  'podcast_regular',
  'video_explorer',
  'video_regular',
];

Widget _badge(String slug) => AchievementBadge(
  size: 50,
  isUnlocked: true,
  achievement: AchievementEntity(
    id: slug,
    name: slug,
    description: '',
    conditionType: '',
    conditionValue: 1,
    category: 'lesson',
    xpReward: 0,
    gemsReward: 0,
    rarity: 'common',
  ),
);

Future<void> main() async {
  final binding = WidgetsFlutterBinding.ensureInitialized();
  final cache = PaintingBinding.instance.imageCache;
  final page = ValueNotifier(0);
  runApp(
    MaterialApp(
      home: MediaQuery(
        data: const MediaQueryData(devicePixelRatio: 3),
        child: Center(
          child: ValueListenableBuilder<int>(
            valueListenable: page,
            builder: (_, offset, _) => Wrap(
              children: _slugs.skip(offset).take(12).map(_badge).toList(),
            ),
          ),
        ),
      ),
    ),
  );
  for (var offset = 0; offset < _slugs.length; offset += 12) {
    page.value = offset;
    await binding.endOfFrame;
    final deadline = Stopwatch()..start();
    while (cache.pendingImageCount > 0 || cache.currentSize < offset + 12) {
      if (deadline.elapsed > const Duration(seconds: 15)) {
        throw StateError(
          'Loaded ${cache.currentSize} of ${offset + 12} badges',
        );
      }
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    await binding.endOfFrame;
  }
  await binding.waitUntilFirstFrameRasterized;
  stdout.writeln(
    jsonEncode({
      'fixture': 'badges-3x',
      'decodedImages': cache.currentSize,
      'imageCacheBytes': cache.currentSizeBytes,
      'peakRssBytes': ProcessInfo.maxRss,
    }),
  );
  if (Platform.environment['FLUTTER_TESTER_BENCH'] == '1') exit(0);
}
