import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/games/presentation/theme/game_palette.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';

/// Game selection card used in the hub grid.
///
/// Shows game icon, name, description, and best score.
/// Gradient background is determined by game type.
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

  static const Map<GameType, List<Color>> _gradients = {
    GameType.wordScramble: GamePalette.skyGradient,
    GameType.fillBlank: GamePalette.fillBlankGradient,
    GameType.matching: GamePalette.matchingGradient,
    GameType.spellingBee: GamePalette.spellingBeeGradient,
    GameType.grammarQuiz: GamePalette.grammarQuizGradient,
    GameType.hangman: GamePalette.hangmanGradient,
  };

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final colors =
        _gradients[gameType] ?? [AppColors.primary, AppColors.primary];
    const foregroundColor = AppColors.textInverted;
    const textShadows = [
      Shadow(color: Colors.black54, blurRadius: 3, offset: Offset(0, 1)),
    ];

    final playChipBg = isDark
        ? Theme.of(context).shadowColor.withValues(alpha: 0.30)
        : AppColors.textInverted.withValues(alpha: 0.92);
    final playChipFg = isDark ? AppColors.textInverted : AppColors.textDark;

    final radius = BorderRadius.circular(AppRadius.lg);
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: radius,
        boxShadow: [
          BoxShadow(
            color: colors.first.withValues(alpha: .35),
            blurRadius: 10,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: radius,
        child: Stack(
          fit: StackFit.passthrough,
          children: [
            // A 15% photo over the opaque gradient reproduces the original
            // 85% tint while keeping the card painted during image decode.
            Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    colors: colors,
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                  ),
                ),
                child: Image.asset(
                  'assets/game-covers/${gameType.apiKey}.jpg',
                  fit: BoxFit.cover,
                  opacity: const AlwaysStoppedAnimation(.15),
                  excludeFromSemantics: true,
                  errorBuilder: (_, _, _) => const SizedBox.shrink(),
                ),
              ),
            ),
            Material(
              color: Colors.transparent,
              child: Semantics(
                button: true,
                enabled: onTap != null,
                child: InkWell(
                  onTap: onTap,
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Icon(
                              gameType.icon,
                              color: foregroundColor,
                              size: 28,
                              shadows: textShadows,
                            ),
                            if (bestScore != null)
                              Flexible(
                                child: FittedBox(
                                  fit: BoxFit.scaleDown,
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: AppSpacing.sm,
                                      vertical: 2,
                                    ),
                                    decoration: BoxDecoration(
                                      color: foregroundColor.withValues(
                                        alpha: .2,
                                      ),
                                      borderRadius: BorderRadius.circular(
                                        AppRadius.sm,
                                      ),
                                    ),
                                    child: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        Icon(
                                          Icons.star,
                                          color: foregroundColor,
                                          size: 11,
                                        ),
                                        const SizedBox(width: 2),
                                        Text(
                                          '$bestScore',
                                          style: Theme.of(context)
                                              .textTheme
                                              .labelSmall
                                              ?.copyWith(
                                                color: foregroundColor,
                                                fontWeight: FontWeight.bold,
                                              ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: AppSpacing.sm),
                        Expanded(
                          child: Text.rich(
                            TextSpan(
                              children: [
                                TextSpan(
                                  text: '${gameType.displayName}\n',
                                  style: Theme.of(context).textTheme.bodyMedium
                                      ?.copyWith(
                                        color: foregroundColor,
                                        fontWeight: FontWeight.bold,
                                        height: 1.6,
                                        shadows: textShadows,
                                      ),
                                ),
                                TextSpan(
                                  text: gameType.description,
                                  style: Theme.of(context).textTheme.labelSmall
                                      ?.copyWith(
                                        color: foregroundColor,
                                        height: 1.4,
                                        shadows: textShadows,
                                      ),
                                ),
                              ],
                            ),
                            overflow: TextOverflow.fade,
                          ),
                        ),
                        const SizedBox(height: AppSpacing.sm),
                        Align(
                          alignment: AlignmentDirectional.centerEnd,
                          child: Opacity(
                            opacity: onTap == null ? .5 : 1,
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppSpacing.sm,
                                vertical: AppSpacing.xs,
                              ),
                              decoration: BoxDecoration(
                                color: playChipBg,
                                borderRadius: BorderRadius.circular(
                                  AppRadius.md,
                                ),
                              ),
                              child: Text(
                                'games.play'.tr(),
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(
                                      color: playChipFg,
                                      fontWeight: FontWeight.bold,
                                    ),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
