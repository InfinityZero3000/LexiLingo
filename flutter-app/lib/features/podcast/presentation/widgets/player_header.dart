import 'package:flutter/material.dart';

import '../../../../core/widgets/cefr_badge.dart';
import '../../../../core/widgets/content_kit.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

/// The "now playing" head of the player: the artwork on a blurred copy of
/// itself, or a themed waveform panel when artwork is absent.
class PlayerHeader extends StatelessWidget {
  final String title;
  final String podcastTitle;
  final String artworkUrl;
  final String level;
  final bool compact;

  const PlayerHeader({
    super.key,
    required this.title,
    required this.podcastTitle,
    required this.artworkUrl,
    required this.level,
    this.compact = false,
  });

  static const _maxArtwork = 280.0;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final hasArtwork = artworkUrl.trim().isNotEmpty;
    return LayoutBuilder(
      builder: (context, bounds) {
        final width = bounds.maxWidth;
        final limit = compact
            ? (MediaQuery.sizeOf(context).height * .34).clamp(
                120.0,
                _maxArtwork,
              )
            : _maxArtwork;
        final artwork = (width - (compact ? 64 : 96)).clamp(112.0, limit);
        return ClipRRect(
          borderRadius: BorderRadius.circular(AppRadius.xl),
          child: Stack(
            children: [
              Positioned.fill(
                child: hasArtwork
                    ? ContentBackdrop(url: artworkUrl)
                    : ColoredBox(color: colors.surface),
              ),
              Padding(
                padding: EdgeInsets.fromLTRB(20, compact ? 22 : 32, 20, 22),
                child: SizedBox(
                  width: double.infinity,
                  child: Column(
                    children: [
                      DecoratedBox(
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(AppRadius.xl),
                          boxShadow: !hasArtwork
                              ? null
                              : const [
                                  BoxShadow(
                                    color: Color(0x66000000),
                                    blurRadius: 28,
                                    offset: Offset(0, 14),
                                  ),
                                ],
                        ),
                        child: ClipRRect(
                          borderRadius: BorderRadius.circular(AppRadius.xl),
                          child: SizedBox.square(
                            dimension: artwork,
                            child: !hasArtwork
                                ? ColoredBox(
                                    color: colors.primaryContainer,
                                    child: Icon(
                                      Icons.graphic_eq_rounded,
                                      color: colors.onPrimaryContainer,
                                      size: artwork * .5,
                                    ),
                                  )
                                : ContentImage(url: artworkUrl),
                          ),
                        ),
                      ),
                      const SizedBox(height: AppSpacing.xl),
                      Text(
                        title,
                        textAlign: TextAlign.center,
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                        style: contentDisplay(
                          context,
                          size: width < 420 ? 19 : 22,
                          color: hasArtwork
                              ? AppColors.onGradient
                              : colors.onSurface,
                        ),
                      ),
                      if (podcastTitle.isNotEmpty) ...[
                        const SizedBox(height: 6),
                        Text(
                          podcastTitle,
                          textAlign: TextAlign.center,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                color: hasArtwork
                                    ? const Color(0xE6FFFFFF)
                                    : colors.onSurfaceVariant,
                              ),
                        ),
                      ],
                      if (level.isNotEmpty) ...[
                        const SizedBox(height: AppSpacing.md),
                        CefrBadge(
                          level: level,
                          size: CefrBadgeSize.medium,
                          onColored: true,
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}
