import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';

const _timedQuizPowerUps = [
  ShopItemEntity.effectTimeFreeze,
  ShopItemEntity.effectExtraTime,
  ShopItemEntity.effectSkipToken,
  ShopItemEntity.effectRevealHint,
  ShopItemEntity.effectLuckyClover,
  ShopItemEntity.effectScoreMultiplier,
];

List<String> gamePowerUpsFor(GameType game) => switch (game) {
  GameType.wordScramble => const [
    ShopItemEntity.effectTimeFreeze,
    ShopItemEntity.effectExtraTime,
    ShopItemEntity.effectSkipToken,
    ShopItemEntity.effectRevealHint,
    ShopItemEntity.effectTranslateHint,
    ShopItemEntity.effectScoreMultiplier,
  ],
  GameType.fillBlank || GameType.grammarQuiz => _timedQuizPowerUps,
  GameType.matching => const [
    ShopItemEntity.effectTimeFreeze,
    ShopItemEntity.effectExtraTime,
    ShopItemEntity.effectPairSwap,
    ShopItemEntity.effectLuckyClover,
    ShopItemEntity.effectScoreMultiplier,
  ],
  GameType.spellingBee => const [
    ShopItemEntity.effectMistakeShield,
    ShopItemEntity.effectTranslateHint,
    ShopItemEntity.effectSkipToken,
    ShopItemEntity.effectScoreMultiplier,
  ],
  GameType.hangman => const [
    ShopItemEntity.effectRevealHint,
    ShopItemEntity.effectTranslateHint,
    ShopItemEntity.effectMistakeShield,
    ShopItemEntity.effectExtraHeart,
    ShopItemEntity.effectSkipToken,
  ],
};

Iterable<GameType> gamesUsingPowerUp(String? effectType) =>
    GameType.values.where((game) => gamePowerUpsFor(game).contains(effectType));
