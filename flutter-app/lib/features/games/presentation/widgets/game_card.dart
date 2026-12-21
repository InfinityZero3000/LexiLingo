import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';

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
    final tone = switch (gameType) {
      GameType.wordScramble => Colors.indigo,
      GameType.fillBlank => Colors.teal,
      GameType.matching => Colors.deepOrange,
      GameType.spellingBee => Colors.blue,
      GameType.grammarQuiz => Colors.purple,
      GameType.hangman => Colors.pink,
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
                  Icon(gameType.icon, size: 38, color: accent),
                  if (bestScore == null)
                    const Spacer()
                  else
                    Expanded(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text('$bestScore'),
                      ),
                    ),
                  Icon(
                    Icons.play_circle_fill_rounded,
                    size: 28,
                    color: accent,
                    semanticLabel: 'games.play'.tr(),
                  ),
                ],
              ),
              // The hub uses intrinsic rows. In a fixed-height cell the
              // title and description share the space below the controls.
              Flexible(
                child: Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(
                        text: '${gameType.displayName}\n',
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.w800,
                          height: 1.6,
                        ),
                      ),
                      TextSpan(
                        text: gameType.description,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: scheme.onSurfaceVariant,
                          height: 1.4,
                        ),
                      ),
                    ],
                  ),
                  overflow: TextOverflow.fade,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
