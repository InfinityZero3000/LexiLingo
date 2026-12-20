import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';

/// Local artwork is decorative. Only the Achievements screen denotes ownership.
class GameCard extends StatelessWidget {
  final GameType gameType;
  final int? bestScore;
  final VoidCallback? onTap;
  const GameCard({
    super.key,
    required this.gameType,
    this.bestScore,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final (art, tone) = switch (gameType) {
      GameType.wordScramble => ('common-vocabulary', Colors.indigo),
      GameType.fillBlank => ('writing-wizard', Colors.teal),
      GameType.matching => ('game-adept', Colors.deepOrange),
      GameType.spellingBee => ('listening-legend', Colors.blue),
      GameType.grammarQuiz => ('grammar-guardian', Colors.purple),
      GameType.hangman => ('quiz-champion', Colors.pink),
    };
    final accent = Color.lerp(
      tone,
      scheme.onSurface,
      theme.brightness == Brightness.dark ? .52 : .24,
    )!;
    return Material(
      borderRadius: BorderRadius.circular(20),
      color: Color.alphaBlend(tone.withValues(alpha: .085), scheme.surface),
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisAlignment: MainAxisAlignment.start,
            spacing: 10,
            children: [
              Row(
                children: [
                  Image.asset(
                    'assets/badges/$art.png',
                    width: 62,
                    height: 62,
                    cacheWidth: 160,
                    excludeFromSemantics: true,
                  ),
                  const Spacer(),
                  if (bestScore != null) Flexible(child: Text('$bestScore')),
                  Icon(
                    Icons.play_circle_fill_rounded,
                    size: 28,
                    color: accent,
                    semanticLabel: 'games.play'.tr(),
                  ),
                ],
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 5,
                children: [
                  Text(
                    gameType.displayName,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  Text(
                    gameType.description,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                      height: 1.4,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
