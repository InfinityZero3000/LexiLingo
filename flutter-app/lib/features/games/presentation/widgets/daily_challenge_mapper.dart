import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:easy_localization/easy_localization.dart';

String _haystack(DailyChallengeEntity challenge) => [
  challenge.category,
  challenge.title,
  challenge.description,
  challenge.icon,
].join(' ').toLowerCase();

const _gameWords = [
  'grammar',
  'listening',
  'blank',
  'voice',
  'speak',
  'pronunciation',
  'match',
  'hangman',
  'vocab',
  'word',
];

/// A video or reading quest is not something a game can finish, so the hub
/// must not offer it as its challenge.
bool isGameDailyChallenge(DailyChallengeEntity challenge) {
  final haystack = _haystack(challenge);
  return _gameWords.any(haystack.contains);
}

String localizedChallengeDescription(DailyChallengeEntity challenge) {
  final key = 'home.challengeTexts.${challenge.id}.description';
  final text = key.tr(namedArgs: {'target': '${challenge.target}'});
  return text == key ? challenge.description.trim() : text;
}

GameType gameTypeForDailyChallenge(DailyChallengeEntity challenge) {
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
