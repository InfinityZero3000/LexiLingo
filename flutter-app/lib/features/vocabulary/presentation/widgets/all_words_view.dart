import 'dart:async';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/debounced_search_field.dart';
import 'package:lexilingo_app/core/widgets/filter_chip_bar.dart';
import 'package:lexilingo_app/core/widgets/paginated_list_view.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/vocabulary_item_model.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/vocab_word_detail_sheet.dart';

const _levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

/// Every word in the library, a page at a time, with its total.
class AllWordsView extends StatefulWidget {
  const AllWordsView({
    super.key,
    required this.dataSource,
    this.pageSize = 30,
    this.revision,
    this.initialLevel,
  });

  /// The learner's working level; "All" clears it.
  final String? initialLevel;

  final String? revision;

  final VocabularyRemoteDataSource dataSource;
  final int pageSize;

  @override
  State<AllWordsView> createState() => _AllWordsViewState();
}

class _AllWordsViewState extends State<AllWordsView> {
  late final PaginatedListController<VocabularyItemModel> _controller =
      PaginatedListController(
        pageSize: widget.pageSize,
        filters: {
          if (_levels.contains(widget.initialLevel))
            'level': widget.initialLevel,
        },
        fetcher: FunctionPageFetcher((request, filters) async {
          final items = await widget.dataSource.getVocabularyItems(
            difficultyLevel: filters['level'] as String?,
            search: filters['search'] as String?,
            revision: widget.revision,
            excludeBasic: true,
            limit: request.limit,
            offset: request.offset,
          );
          return PageResult(items: items);
        }),
      );

  final Set<String> _saving = {};
  final Set<String> _savedNow = {};
  int? _total;
  int _countRequest = 0;

  @override
  void initState() {
    super.initState();
    _loadCount();
  }

  Timer? _retry;

  @override
  void didUpdateWidget(AllWordsView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.revision != oldWidget.revision) {
      _retry?.cancel();
      final revision = widget.revision;
      if (revision == null) return;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && widget.revision == revision) {
          unawaited(_refreshRevision(revision));
        }
      });
    }
  }

  Future<void> _refreshRevision(String? revision) async {
    final loaded = await _controller.refreshLoaded();
    if (!mounted || revision != widget.revision) return;
    if (loaded) {
      await _loadCount();
    } else {
      _retry?.cancel();
      _retry = Timer.periodic(const Duration(seconds: 15), (timer) {
        if (!mounted || widget.revision != revision) {
          timer.cancel();
        } else if (WidgetsBinding.instance.lifecycleState ==
                AppLifecycleState.resumed &&
            ModalRoute.of(context)?.isCurrent == true) {
          timer.cancel();
          unawaited(_refreshRevision(revision));
        }
      });
    }
  }

  @override
  void dispose() {
    _retry?.cancel();
    _controller.dispose();
    super.dispose();
  }

  Future<void> _loadCount() async {
    final request = ++_countRequest;
    final filters = _controller.filters;
    setState(() => _total = null);
    try {
      final total = await widget.dataSource.countVocabularyItems(
        difficultyLevel: filters['level'] as String?,
        search: filters['search'] as String?,
        excludeBasic: true,
      );
      if (mounted && request == _countRequest) setState(() => _total = total);
    } catch (_) {
      // The list still works without its total.
    }
  }

  void _setFilter(String key, String? value) {
    _controller.setFilter(key, value);
    _loadCount();
  }

  Future<void> _save(VocabularyItemModel item) async {
    if (_saving.contains(item.id)) return;
    setState(() => _saving.add(item.id));
    try {
      final saved = await widget.dataSource.addToCollection(
        item.id,
        source: 'library',
      );
      if (!mounted) return;
      setState(() => _savedNow.add(item.id));
      if (saved.alreadyInCollection) {
        AppNotifier.info(
          'vocabulary.alreadyInVocabulary'.tr(args: [item.word]),
        );
      } else {
        AppNotifier.success(
          'vocabulary.wordSaved'.tr(namedArgs: {'word': item.word}),
        );
      }
      context.read<VocabProvider>().loadWords();
    } catch (_) {
      AppNotifier.error('vocabulary.failedToSaveWord'.tr());
    } finally {
      if (mounted) setState(() => _saving.remove(item.id));
    }
  }

  @override
  Widget build(BuildContext context) {
    final saved = {
      for (final w in context.watch<VocabProvider>().words)
        (w.word.toLowerCase(), w.partOfSpeech?.toLowerCase()),
    };
    final total = _total;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            AppSpacing.sm,
            AppSpacing.lg,
            0,
          ),
          child: DebouncedSearchField(
            hint: 'vocabulary.searchPlaceholder'.tr(),
            onChanged: (q) => _setFilter('search', q.isEmpty ? null : q),
          ),
        ),
        FilterChipBar<String>(
          options: [
            FilterOption<String>(value: '', label: 'vocabulary.filterAll'.tr()),
            for (final level in _levels)
              FilterOption(value: level, label: level),
          ],
          selected: _controller.filters['level'] as String? ?? '',
          onSelected: (level) {
            _setFilter('level', level == '' ? null : level);
            setState(() {});
          },
        ),
        Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.lg,
            vertical: AppSpacing.xs,
          ),
          child: Align(
            alignment: Alignment.centerLeft,
            child: Text(
              total == null
                  ? ''
                  : 'vocabulary.allWordsTotal'.tr(
                      namedArgs: {
                        'count': NumberFormat.decimalPattern(
                          Localizations.localeOf(context).toString(),
                        ).format(total),
                      },
                    ),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                fontWeight: FontWeight.bold,
                letterSpacing: 1.2,
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ),
        ),
        Expanded(
          child: PaginatedListView<VocabularyItemModel>(
            controller: _controller,
            separatorBuilder: (_, __) => const SizedBox(height: AppSpacing.sm),
            emptyTitle: 'vocabulary.allWordsEmpty'.tr(),
            emptyIcon: Icons.search_off_rounded,
            itemBuilder: (context, item, _) => _WordRow(
              item: item,
              saved:
                  _savedNow.contains(item.id) ||
                  saved.contains((item.word.toLowerCase(), null)) ||
                  saved.contains((
                    item.word.toLowerCase(),
                    item.partOfSpeech.toLowerCase(),
                  )),
              saving: _saving.contains(item.id),
              onSave: () => _save(item),
            ),
          ),
        ),
      ],
    );
  }
}

class _WordRow extends StatelessWidget {
  const _WordRow({
    required this.item,
    required this.saved,
    required this.saving,
    required this.onSave,
  });

  final VocabularyItemModel item;
  final bool saved;
  final bool saving;
  final VoidCallback onSave;

  VocabWord _asVocabWord() => VocabWord(
    word: item.word,
    definition: item.definition,
    pronunciation: item.pronunciation,
    audioUrl: item.audioUrl,
    example: item.examples.firstOrNull,
    partOfSpeech: item.partOfSpeech,
    tags: item.tags,
    translation: item.translation,
  );

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final text = Theme.of(context).textTheme;
    final locale = Localizations.localeOf(context).languageCode;
    final gloss = item.getTranslation(locale);
    final ipa = item.pronunciation ?? '';
    return Material(
      color: scheme.surface,
      shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => showVocabWordDetail(context, _asVocabWord()),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            AppSpacing.md,
            AppSpacing.xs,
            AppSpacing.md,
          ),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: AppSpacing.sm,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          item.word,
                          style: text.titleMedium?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        if (ipa.isNotEmpty)
                          Text(
                            ipa,
                            style: text.bodySmall?.copyWith(
                              color: scheme.primary,
                            ),
                          ),
                        if (item.difficultyLevel.isNotEmpty)
                          CefrBadge(
                            level: item.difficultyLevel,
                            size: CefrBadgeSize.small,
                          ),
                      ],
                    ),
                    if (gloss != null) Text(gloss, style: text.bodyMedium),
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      item.getDefinitionTranslation(locale) ?? item.definition,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: text.bodyMedium?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              saving
                  ? const SizedBox(
                      width: kMinTapTarget,
                      height: kMinTapTarget,
                      child: Center(
                        child: SizedBox.square(
                          dimension: 20,
                          child: AppLoader(),
                        ),
                      ),
                    )
                  : IconButton(
                      tooltip: saved
                          ? 'vocabulary.savedInLibrary'.tr()
                          : 'vocabulary.saveWord'.tr(),
                      onPressed: saved ? null : onSave,
                      icon: Icon(
                        saved
                            ? Icons.bookmark_rounded
                            : Icons.bookmark_add_outlined,
                        color: scheme.primary,
                      ),
                    ),
            ],
          ),
        ),
      ),
    );
  }
}
