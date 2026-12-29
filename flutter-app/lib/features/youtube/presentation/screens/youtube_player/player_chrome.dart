part of '../youtube_player_screen.dart';

/// What surrounds the video: header, live subtitle, info, actions and tabs.
extension _PlayerChrome on _YouTubePlayerScreenState {
  Widget _buildTopHeader(bool isDark) {
    return Container(
      color: isDark ? AppColors.backgroundDark : AppColors.textInverted,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: 4,
      ),
      child: Row(
        children: [
          AppBackButton(
            onPressed: () => Navigator.pop(context),
            color: isDark
                ? AppColors.textInverted
                : Theme.of(context).colorScheme.onSurface,
            iconSize: 18,
          ),
          const Icon(
            Icons.smart_display_rounded,
            size: 27,
            color: Color(0xffe43842),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              'youtube.learnThroughVideo'.tr(),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
                letterSpacing: -0.2,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPlayerArea(bool isDark) {
    return AspectRatio(
      key: _playerKey,
      aspectRatio: 16 / 9,
      child: Container(
        // Letterbox behind the video must be pure black in both themes.
        color: Colors.black,
        child: YoutubePlayer(controller: _ytController, autoFullScreen: false),
      ),
    );
  }

  Widget _buildActiveSubtitleCard(bool isDark) {
    return Consumer<YouTubeProvider>(
      builder: (context, provider, _) {
        if (provider.isLoadingCaptions) {
          return const SizedBox.shrink();
        }
        final captions = provider.captions;
        final hasActive =
            _activeCaptionIndex >= 0 && _activeCaptionIndex < captions.length;
        final activeText = hasActive ? captions[_activeCaptionIndex].text : '';

        return Container(
          margin: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            AppSpacing.sm,
            AppSpacing.lg,
            AppSpacing.xs,
          ),
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.lg,
            vertical: AppSpacing.md,
          ),
          decoration: BoxDecoration(
            color: isDark
                ? AppColors.textInverted.withValues(alpha: 0.05)
                : Theme.of(context).colorScheme.primary.withValues(alpha: 0.05),
            borderRadius: BorderRadius.circular(AppRadius.md),
            border: Border.all(
              color: isDark
                  ? AppColors.textInverted.withValues(alpha: 0.1)
                  : Theme.of(
                      context,
                    ).colorScheme.primary.withValues(alpha: 0.1),
            ),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(
                Icons.subtitles_rounded,
                color: hasActive
                    ? Theme.of(context).colorScheme.primary
                    : (isDark
                          ? AppColors.textInverted.withValues(alpha: 0.3)
                          : AppColors.grey400),
                size: 20,
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: hasActive
                    ? QuickSaveLongPress(
                        key: ValueKey(_activeCaptionIndex),
                        sourceType: 'youtube',
                        sourceReference: widget.video.videoId,
                        contextSentence: activeText,
                        child: Wrap(
                          spacing: 5,
                          runSpacing: 4,
                          children: captions[_activeCaptionIndex].words.map((
                            word,
                          ) {
                            return GestureDetector(
                              onTap: () =>
                                  _onWordTap(word, contextSentence: activeText),
                              child: Text(
                                word,
                                style: Theme.of(context).textTheme.bodyLarge
                                    ?.copyWith(
                                      fontWeight: FontWeight.w700,
                                      color: isDark
                                          ? AppColors.textInverted
                                          : Theme.of(
                                              context,
                                            ).colorScheme.onSurface,
                                      decoration: TextDecoration.underline,
                                      decorationColor: Theme.of(context)
                                          .colorScheme
                                          .primary
                                          .withValues(alpha: 0.4),
                                      decorationStyle:
                                          TextDecorationStyle.dashed,
                                    ),
                              ),
                            );
                          }).toList(),
                        ),
                      )
                    : Text(
                        (switch (provider.captionsStatus) {
                          CaptionsStatus.none => 'youtube.noSubtitles',
                          CaptionsStatus.unavailable =>
                            'youtube.subtitlesUnavailable',
                          _ => 'youtube.subtitlePlaceholder',
                        }).tr(),
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          fontStyle: FontStyle.italic,
                          color: isDark
                              ? AppColors.textInverted.withValues(alpha: 0.3)
                              : Theme.of(context).colorScheme.onSurfaceVariant,
                        ),
                      ),
              ),
              if (provider.captionsStatus == CaptionsStatus.unavailable)
                IconButton(
                  tooltip: 'common.retry'.tr(),
                  visualDensity: VisualDensity.compact,
                  onPressed: () => provider.loadCaptions(widget.video.videoId),
                  icon: const Icon(Icons.refresh_rounded, size: 20),
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _buildInfoBar(bool isDark) {
    return Container(
      color: isDark ? AppColors.backgroundDark : AppColors.textInverted,
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        10,
        AppSpacing.lg,
        AppSpacing.sm,
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Channel avatar
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              color: Theme.of(
                context,
              ).colorScheme.primary.withValues(alpha: 0.1),
              shape: BoxShape.circle,
            ),
            child: Icon(
              Icons.ondemand_video_rounded,
              color: Theme.of(context).colorScheme.primary,
              size: 20,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  widget.video.title,
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: isDark
                        ? AppColors.textInverted
                        : Theme.of(context).colorScheme.onSurface,
                    height: 1.3,
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 3),
                Row(
                  children: [
                    Flexible(
                      child: Text(
                        widget.video.channelTitle,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: isDark
                              ? AppColors.textOnDarkMuted
                              : Theme.of(context).colorScheme.onSurfaceVariant,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ),
                    if (widget.video.cefrLevel.isNotEmpty) ...[
                      const SizedBox(width: AppSpacing.sm),
                      CefrBadge(
                        level: widget.video.cefrLevel,
                        size: CefrBadgeSize.small,
                      ),
                    ],
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildActionBar(bool isDark) {
    return Consumer<YouTubeProvider>(
      builder: (context, provider, _) {
        final isSaved = provider.isVideoSaved(widget.video.videoId);

        return Container(
          color: isDark ? AppColors.backgroundDark : AppColors.textInverted,
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.sm,
            0,
            AppSpacing.sm,
            10,
          ),
          child: LayoutBuilder(
            builder: (context, box) {
              final actions = <Widget>[
                _ActionButton(
                  icon: isSaved
                      ? Icons.bookmark_rounded
                      : Icons.bookmark_border_rounded,
                  label: isSaved
                      ? 'youtube.saved'.tr()
                      : 'youtube.saveVideo'.tr(),
                  color: isSaved ? Theme.of(context).colorScheme.primary : null,
                  isDark: isDark,
                  onTap: () {
                    if (isSaved) {
                      provider.unsaveVideo(widget.video.videoId);
                      _showSnack('youtube.removedFromSaved'.tr());
                    } else {
                      provider.saveVideo(widget.video);
                      _showSnack('youtube.videoSaved'.tr());
                    }
                  },
                ),
                _ActionButton(
                  icon: Icons.speed_rounded,
                  label: _playbackSpeed == 1.0
                      ? 'youtube.speed'.tr()
                      : '${_playbackSpeed}x',
                  isDark: isDark,
                  color: _playbackSpeed != 1.0
                      ? Theme.of(context).colorScheme.primary
                      : null,
                  onTap: _showSpeedSheet,
                ),
                _ActionButton(
                  icon: Icons.open_in_new_rounded,
                  label: 'YouTube',
                  isDark: isDark,
                  onTap: () async {
                    final url = Uri.parse(
                      'https://www.youtube.com/watch?v=${widget.video.videoId}',
                    );
                    if (await canLaunchUrl(url)) {
                      await launchUrl(
                        url,
                        mode: LaunchMode.externalApplication,
                      );
                    }
                  },
                ),
                Consumer<YouTubeProvider>(
                  builder: (context, prov, _) {
                    final histCount = prov
                        .translationHistoryFor(widget.video.videoId)
                        .length;
                    return _ActionButton(
                      icon: Icons.history_edu_rounded,
                      label: histCount > 0
                          ? 'youtube.wordCount'.tr(
                              namedArgs: {'count': '$histCount'},
                            )
                          : 'lesson.vocabulary'.tr(),
                      isDark: isDark,
                      color: histCount > 0
                          ? Theme.of(context).colorScheme.primary
                          : null,
                      onTap: () => _tabController.animateTo(1),
                    );
                  },
                ),
              ];
              final split =
                  box.maxWidth < 340 ||
                  MediaQuery.textScalerOf(context).scale(14) > 17;
              if (!split) return Row(children: actions);
              return Column(
                children: [
                  Row(children: actions.take(2).toList()),
                  const SizedBox(height: 8),
                  Row(children: actions.skip(2).toList()),
                ],
              );
            },
          ),
        );
      },
    );
  }

  Widget _buildTabBar(bool isDark) {
    return Container(
      color: isDark ? AppColors.backgroundDark : AppColors.textInverted,
      padding: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, 0),
      child: Column(
        children: [
          Container(
            constraints: const BoxConstraints(minHeight: 48),
            decoration: BoxDecoration(
              color: isDark
                  ? AppColors.textInverted.withValues(alpha: 0.07)
                  : const Color(0xFFF3F4F6),
              borderRadius: BorderRadius.circular(AppRadius.md),
            ),
            child: TabBar(
              controller: _tabController,
              labelPadding: const EdgeInsets.symmetric(horizontal: 6),
              indicator: BoxDecoration(
                color: Theme.of(context).colorScheme.primary,
                borderRadius: BorderRadius.circular(AppRadius.sm),
              ),
              indicatorSize: TabBarIndicatorSize.tab,
              indicatorPadding: const EdgeInsets.all(3),
              labelColor: AppColors.textInverted,
              unselectedLabelColor: isDark
                  ? AppColors.textOnDarkMuted
                  : Theme.of(context).colorScheme.onSurfaceVariant,
              labelStyle: Theme.of(
                context,
              ).textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w600),
              unselectedLabelStyle: Theme.of(
                context,
              ).textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w500),
              dividerColor: Colors.transparent,
              tabs: [
                for (final key in [
                  'youtube.subtitles',
                  'youtube.lookedUpWords',
                ])
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    child: Text(
                      key.tr(),
                      textAlign: TextAlign.center,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
        ],
      ),
    );
  }
}

class _ActionButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final bool isDark;
  final Color? color;

  const _ActionButton({
    required this.icon,
    required this.label,
    required this.onTap,
    required this.isDark,
    this.color,
  });

  @override
  Widget build(BuildContext context) {
    final effectiveColor =
        color ??
        (isDark
            ? AppColors.textOnDarkMuted
            : Theme.of(context).colorScheme.onSurfaceVariant);

    return Expanded(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4),
        child: Material(
          color:
              color?.withValues(alpha: .12) ??
              (isDark
                  ? AppColors.textInverted.withValues(alpha: .07)
                  : const Color(0xfff3f5fa)),
          borderRadius: BorderRadius.circular(AppRadius.md),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(icon, size: 22, color: effectiveColor),
                  const SizedBox(height: 4),
                  Text(
                    label,
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(
                      fontWeight: FontWeight.w600,
                      color: effectiveColor,
                    ),
                    textAlign: TextAlign.center,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
