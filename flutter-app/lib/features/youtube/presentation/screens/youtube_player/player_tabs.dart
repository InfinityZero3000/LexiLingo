part of '../youtube_player_screen.dart';

/// The captions and looked-up words tabs.
extension _PlayerTabs on _YouTubePlayerScreenState {
  /// "No subtitles" is final; "could not load" is not, so it gets a retry.
  Widget _buildNoCaptionsState(YouTubeProvider provider, bool isDark) {
    final unavailable = provider.captionsStatus == CaptionsStatus.unavailable;
    return Center(
      child: SingleChildScrollView(
        primary: false,
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              unavailable
                  ? Icons.cloud_off_rounded
                  : Icons.subtitles_off_rounded,
              size: 52,
              color: isDark
                  ? AppColors.textInverted.withValues(alpha: 0.24)
                  : AppColors.grey300,
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              (unavailable
                      ? 'youtube.subtitlesUnavailable'
                      : 'youtube.noSubtitles')
                  .tr(),
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                color: isDark
                    ? AppColors.textOnDarkSecondary
                    : Theme.of(context).colorScheme.onSurface,
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              (unavailable
                      ? 'youtube.subtitlesUnavailableHint'
                      : 'youtube.noSubtitlesHint')
                  .tr(),
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: isDark
                    ? AppColors.textOnDarkMuted
                    : Theme.of(context).colorScheme.onSurfaceVariant,
                height: 1.4,
              ),
            ),
            if (unavailable) ...[
              const SizedBox(height: AppSpacing.lg),
              FilledButton.tonalIcon(
                style: FilledButton.styleFrom(minimumSize: const Size(44, 44)),
                onPressed: () => provider.loadCaptions(widget.video.videoId),
                icon: const Icon(Icons.refresh_rounded, size: 18),
                label: Text('common.retry'.tr()),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildCaptionsTab(bool isDark) {
    return Consumer<YouTubeProvider>(
      builder: (context, provider, _) {
        if (provider.isLoadingCaptions) {
          return const Center(child: LottieLoadingWidget.medium());
        }

        if (provider.captions.isEmpty) {
          return _buildNoCaptionsState(provider, isDark);
        }

        return Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                0,
                AppSpacing.lg,
                6,
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.subtitles_rounded,
                    size: 15,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                  const SizedBox(width: 5),
                  Flexible(
                    child: Text(
                      'youtube.segmentCount'.tr(
                        namedArgs: {'count': '${provider.captions.length}'},
                      ),
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: isDark
                            ? AppColors.textOnDarkMuted
                            : Theme.of(context).colorScheme.onSurfaceVariant,
                        fontWeight: FontWeight.w500,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    flex: 2,
                    child: Text(
                      'youtube.tapWordToLookUp'.tr(),
                      textAlign: TextAlign.end,
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ],
              ),
            ),
            Expanded(
              child: ListView.builder(
                controller: _captionScrollController,
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.md,
                  0,
                  AppSpacing.md,
                  AppSpacing.xl,
                ),
                itemCount: provider.captions.length,
                itemBuilder: (context, index) {
                  final segment = provider.captions[index];
                  final isActive = index == _activeCaptionIndex;
                  return _buildCaptionRow(
                    index,
                    segment,
                    isDark,
                    isActive: isActive,
                  );
                },
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _buildCaptionRow(
    int index,
    CaptionSegment segment,
    bool isDark, {
    required bool isActive,
  }) {
    return AnimatedContainer(
      key: _captionRowKeys.putIfAbsent(index, GlobalKey.new),
      duration: const Duration(milliseconds: 350),
      curve: Curves.easeOutCubic,
      margin: const EdgeInsets.only(bottom: AppSpacing.xs),
      padding: const EdgeInsets.symmetric(
        horizontal: 10,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: isActive
            ? Theme.of(context).colorScheme.primary.withValues(alpha: 0.08)
            : Colors.transparent,
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: isActive
            ? Border.all(
                color: Theme.of(
                  context,
                ).colorScheme.primary.withValues(alpha: 0.15),
              )
            : null,
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          GestureDetector(
            onTap: () => _seekToCaption(segment),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 2),
              decoration: BoxDecoration(
                color: isActive
                    ? Theme.of(
                        context,
                      ).colorScheme.primary.withValues(alpha: 0.15)
                    : (isDark
                          ? AppColors.textInverted.withValues(alpha: 0.06)
                          : AppColors.grey100),
                borderRadius: BorderRadius.circular(5),
              ),
              child: Text(
                _formatTimestamp(segment.startMs),
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                  color: isActive
                      ? Theme.of(context).colorScheme.primary
                      : (isDark
                            ? AppColors.textOnDarkMuted
                            : Theme.of(context).colorScheme.onSurfaceVariant),
                  fontWeight: FontWeight.w700,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: AnimatedOpacity(
              opacity: isActive ? 1 : 0.78,
              duration: const Duration(milliseconds: 350),
              curve: Curves.easeOutCubic,
              child: QuickSaveLongPress(
                sourceType: 'youtube',
                sourceReference: widget.video.videoId,
                contextSentence: segment.text,
                child: Wrap(
                  spacing: 5,
                  runSpacing: 3,
                  children: segment.words.map((word) {
                    return GestureDetector(
                      onTap: () =>
                          _onWordTap(word, contextSentence: segment.text),
                      child: Text(
                        word,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                          color: isDark
                              ? AppColors.textInverted
                              : Theme.of(context).colorScheme.onSurface,
                          decoration: TextDecoration.underline,
                          decorationColor: Theme.of(
                            context,
                          ).colorScheme.primary.withValues(alpha: 0.25),
                          decorationStyle: TextDecorationStyle.dotted,
                        ),
                      ),
                    );
                  }).toList(),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildVocabTab(bool isDark) {
    return Consumer<YouTubeProvider>(
      builder: (context, provider, _) {
        final history = provider.translationHistoryFor(widget.video.videoId);

        if (history.isEmpty) {
          return Center(
            child: SingleChildScrollView(
              primary: false,
              padding: const EdgeInsets.all(16),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    Icons.translate_rounded,
                    size: 52,
                    color: isDark
                        ? AppColors.textInverted.withValues(alpha: 0.24)
                        : AppColors.grey300,
                  ),
                  const SizedBox(height: 10),
                  Text(
                    'youtube.noLookupsYet'.tr(),
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: isDark
                          ? AppColors.textOnDarkMuted
                          : Theme.of(context).colorScheme.onSurfaceVariant,
                      fontWeight: FontWeight.w500,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'youtube.tapWordInSubtitle'.tr(),
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: isDark
                          ? AppColors.textInverted.withValues(alpha: 0.24)
                          : AppColors.grey400,
                    ),
                  ),
                ],
              ),
            ),
          );
        }

        return ListView.separated(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.md,
            AppSpacing.xs,
            AppSpacing.md,
            AppSpacing.xxl,
          ),
          itemCount: history.length,
          separatorBuilder: (_, __) => Divider(
            height: 1,
            indent: 14,
            endIndent: 14,
            color: isDark
                ? AppColors.textInverted.withValues(alpha: 0.05)
                : AppColors.grey200,
          ),
          itemBuilder: (context, i) => _buildHistoryItem(history[i], isDark),
        );
      },
    );
  }

  Widget _buildHistoryItem(WordTranslation item, bool isDark) {
    return InkWell(
      onTap: () => _onWordTap(item.word, contextSentence: item.contextSentence),
      borderRadius: BorderRadius.circular(AppRadius.md),
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: 10,
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Text(
                        item.word,
                        style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                          fontWeight: FontWeight.w700,
                          color: isDark
                              ? AppColors.textInverted
                              : Theme.of(context).colorScheme.onSurface,
                        ),
                      ),
                      if (item.phonetic.isNotEmpty) ...[
                        const SizedBox(width: 6),
                        Text(
                          item.phonetic,
                          style: Theme.of(context).textTheme.labelSmall
                              ?.copyWith(
                                color: isDark
                                    ? AppColors.textOnDarkMuted
                                    : Theme.of(
                                        context,
                                      ).colorScheme.onSurfaceVariant,
                              ),
                        ),
                      ],
                      if (item.partOfSpeech.isNotEmpty) ...[
                        const SizedBox(width: 6),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 5,
                            vertical: 1,
                          ),
                          decoration: BoxDecoration(
                            color: Theme.of(
                              context,
                            ).colorScheme.primary.withValues(alpha: 0.1),
                            borderRadius: BorderRadius.circular(4),
                          ),
                          child: Text(
                            item.partOfSpeech,
                            style: Theme.of(context).textTheme.labelSmall
                                ?.copyWith(
                                  color: Theme.of(context).colorScheme.primary,
                                  fontWeight: FontWeight.w700,
                                ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  if (item.hasTranslation) ...[
                    const SizedBox(height: 2),
                    Text(
                      item.translation,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: isDark
                            ? Theme.of(
                                context,
                              ).colorScheme.primary.withValues(alpha: 0.85)
                            : Theme.of(context).colorScheme.primary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                  if (item.contextSentence != null) ...[
                    const SizedBox(height: 2),
                    Text(
                      '"${item.contextSentence}"',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        fontStyle: FontStyle.italic,
                        color: isDark
                            ? AppColors.textInverted.withValues(alpha: 0.3)
                            : Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Icon(
              Icons.chevron_right_rounded,
              size: 18,
              color: isDark
                  ? AppColors.textInverted.withValues(alpha: 0.20)
                  : AppColors.grey300,
            ),
          ],
        ),
      ),
    );
  }

  String _formatTimestamp(int ms) {
    final totalSeconds = ms ~/ 1000;
    final minutes = totalSeconds ~/ 60;
    final seconds = totalSeconds % 60;
    return '${minutes.toString().padLeft(2, '0')}:${seconds.toString().padLeft(2, '0')}';
  }
}
