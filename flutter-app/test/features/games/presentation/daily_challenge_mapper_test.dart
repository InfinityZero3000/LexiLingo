import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/daily_challenge_mapper.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';

DailyChallengeEntity _challenge({
  required String id,
  required String title,
  required String description,
  required String category,
  String icon = 'star',
}) => DailyChallengeEntity(
  id: id,
  title: title,
  description: description,
  icon: icon,
  category: category,
  target: 15,
  current: 0,
  xpReward: 35,
  isCompleted: false,
  isClaimed: false,
  expiresAt: DateTime(2030),
);

void main() {
  test('a video quest is not offered as a game challenge', () {
    final video = _challenge(
      id: 'watch_video',
      title: 'Video Enthusiast',
      description: 'Watch 15 minute(s) of English video',
      category: 'content',
      icon: 'video',
    );
    expect(isGameDailyChallenge(video), isFalse);
  });

  test('only quests a game can advance are game challenges', () {
    DailyChallengeEntity quest(String id, String category) =>
        _challenge(id: id, title: id, description: id, category: category);
    for (final id in ['grammar_drill', 'earn_xp']) {
      expect(isGameDailyChallenge(quest(id, 'skill')), isTrue, reason: id);
    }
    expect(isGameDailyChallenge(quest('listening_drill', 'skill')), isFalse);
    for (final id in ['review_flashcards', 'review_vocab', 'new_words']) {
      expect(
        isGameDailyChallenge(quest(id, 'vocabulary')),
        isFalse,
        reason: id,
      );
    }
  });

  test('without a translation the server description is kept', () {
    final c = _challenge(
      id: 'unknown_quest',
      title: 'Odd',
      description: '  Do the thing ',
      category: 'vocabulary',
    );
    expect(localizedChallengeDescription(c), 'Do the thing');
  });
}
