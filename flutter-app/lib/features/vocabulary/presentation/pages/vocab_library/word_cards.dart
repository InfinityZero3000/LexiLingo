part of '../vocab_library_page.dart';

/// The words tab's cards, tag filter and loading state.
extension _WordCards on _VocabLibraryPageState {
  Widget _buildSuggestions(BuildContext context) {
    final level = context.read<AuthProvider?>()?.currentUser?.cefrLevel;
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (level != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.md,
                AppSpacing.lg,
                0,
              ),
              child: Text(
                'vocabulary.suggestionsForLevel'.tr(
                  namedArgs: {'level': level},
                ),
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          const RecommendationSection(RecSurface.vocab),
        ],
      ),
    );
  }

  Widget _buildTopicFilterBar(VocabProvider vocabProvider) {
    return FilterChipBar<String?>(
      selected: vocabProvider.selectedTag,
      allowClear: true,
      onSelected: vocabProvider.setTagFilter,
      options: [
        FilterOption<String?>(value: null, label: 'vocabulary.filterAll'.tr()),
        for (final filter in const [
          VocabProvider.dueFilter,
          VocabProvider.noDeckFilter,
        ])
          FilterOption<String?>(value: filter, label: _tagLabel(filter)),
        for (final tag in vocabProvider.availableTags)
          if (!_VocabLibraryPageState._internalTags.contains(tag))
            FilterOption<String?>(value: tag, label: _tagLabel(tag)),
      ],
    );
  }

  String _tagLabel(String tag) {
    final key = _VocabLibraryPageState._tagLabelKeys[tag];
    return key == null ? _capitalizeTag(tag) : key.tr();
  }

  String _capitalizeTag(String tag) =>
      tag.isEmpty ? tag : tag[0].toUpperCase() + tag.substring(1);

  Widget _buildWordCard(BuildContext context, VocabWord vocabWord) {
    final colorScheme = Theme.of(context).colorScheme;
    final text = Theme.of(context).textTheme;
    final word = vocabWord.word;
    final ipa = vocabWord.pronunciation ?? '';
    final locale = Localizations.localeOf(context).languageCode;
    final def =
        vocabWord.definitionIn(locale) ??
        vocabWord.gloss(locale) ??
        vocabWord.definition;
    return Container(
      margin: const EdgeInsets.only(bottom: AppSpacing.md),
      decoration: BoxDecoration(
        color: colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.md),
        boxShadow: [
          BoxShadow(
            color: AppColors.slate900.withValues(alpha: 0.05),
            blurRadius: 4,
            offset: const Offset(0, 2),
          ),
        ],
        border: Border.all(color: Colors.transparent),
      ),
      child: Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(AppRadius.md),
        child: InkWell(
          borderRadius: BorderRadius.circular(AppRadius.md),
          onTap: () => showVocabWordDetail(context, vocabWord),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Wrap(
                        spacing: AppSpacing.sm,
                        runSpacing: AppSpacing.xs,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            word,
                            style: text.titleMedium?.copyWith(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          if (vocabWord.userVocabularyId case final id?)
                            MasteryMark(wordId: id),
                          if (ipa.isNotEmpty)
                            Text(
                              ipa,
                              style: text.bodySmall?.copyWith(
                                color: colorScheme.primary,
                              ),
                            ),
                          if (vocabWord.level case final level?)
                            StatusPill(label: level),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      Text(
                        def.isEmpty ? 'vocabulary.noDefinitionYet'.tr() : def,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: text.bodyMedium?.copyWith(
                          color: colorScheme.onSurfaceVariant,
                          fontStyle: def.isEmpty ? FontStyle.italic : null,
                        ),
                      ),
                      if (savedWordLine(
                            vocabWord,
                            Localizations.localeOf(context).toString(),
                          )
                          case final line?) ...[
                        const SizedBox(height: AppSpacing.xs),
                        Text(
                          line,
                          style: text.bodySmall?.copyWith(
                            color: colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
                SpeakIconButton(
                  // Filtering reorders cards; playback state must not follow.
                  key: ValueKey(vocabWord.id),
                  text: word,
                  audioUrl: vocabWord.recording,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  void _showAddWordDialog(BuildContext context, VocabProvider provider) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => _AddWordSheet(provider: provider),
    );
  }

  Widget _buildSkeletonList() {
    return ListView.builder(
      padding: const EdgeInsets.all(AppSpacing.lg),
      itemCount: 6,
      itemBuilder: (context, index) => const SkeletonVocabCard(),
    );
  }
}

class _InfoChip extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback? onTap;
  const _InfoChip({
    required this.icon,
    required this.label,
    required this.color,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final chip = Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: color.withValues(alpha: 0.25)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: color),
          const SizedBox(width: 5),
          Text(
            label,
            style: Theme.of(context).textTheme.bodyMedium!.copyWith(
              color: color,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
    if (onTap == null) return chip;
    return Tooltip(
      message: 'voice.listen'.tr(),
      child: Semantics(
        button: true,
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(AppRadius.lg),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: kMinTapTarget),
            child: Center(widthFactor: 1, heightFactor: 1, child: chip),
          ),
        ),
      ),
    );
  }
}
