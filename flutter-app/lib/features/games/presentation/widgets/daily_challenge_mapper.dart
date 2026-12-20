import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:easy_localization/easy_localization.dart';

String _haystack(DailyChallengeEntity challenge) => [
  challenge.category,
  challenge.title,
  challenge.description,
  challenge.icon,
].join(' ').toLowerCase();

/// Mirrors GAME_TYPE_SKILL in the proficiency service. Even Spelling Bee
/// measures vocabulary, so no current game advances a listening drill.
const _gameQuestIds = {'grammar_drill', 'earn_xp'};

bool isGameDailyChallenge(DailyChallengeEntity challenge) =>
    _gameQuestIds.contains(challenge.id);

String localizedChallengeDescription(DailyChallengeEntity challenge) {
  final key = 'home.challengeTexts.${challenge.id}.description';
  final text = key.tr(namedArgs: {'target': '${challenge.target}'});
  return text == key ? challenge.description.trim() : text;
}

GameType gameTypeForDailyChallenge(DailyChallengeEntity challenge) {
  // Stable quest IDs take precedence over localized descriptions.
  if (challenge.id == 'grammar_drill') return GameType.grammarQuiz;
  final haystack = _haystack(challenge);

  if (haystack.contains('grammar')) return GameType.grammarQuiz;
  if (haystack.contains('listening') || haystack.contains('blank')) {
    return GameType.fillBlank;
  }
  if (haystack.contains('voice') ||
      haystack.contains('speak') ||
      haystack.contains('pronunciation')) {
    return GameType.spellingBee;
  }
  if (haystack.contains('match')) return GameType.matching;
  if (haystack.contains('hangman')) return GameType.hangman;
  if (haystack.contains('vocab') || haystack.contains('word')) {
    return GameType.wordScramble;
  }
  return GameType.fillBlank;
}

DailyChallenge toGameDailyChallenge(DailyChallengeEntity challenge) {
  final gameType = gameTypeForDailyChallenge(challenge);
  final localized = localizedChallengeDescription(challenge);
  final description = localized.isNotEmpty ? localized : challenge.title.trim();

  return DailyChallenge(
    gameType: gameType.apiKey,
    description: description.isNotEmpty
        ? description
        : 'games.completeTodayChallenge'.tr(),
    targetScore: challenge.target,
    bonusMultiplier: challenge.xpReward >= 40 ? 2 : 1,
    completed: challenge.isCompleted,
    resetsAt: challenge.expiresAt,
  );
}
