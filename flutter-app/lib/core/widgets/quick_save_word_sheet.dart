import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/new_deck_composer.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

Future<void> showQuickSaveWordSheet(
  BuildContext context, {
  required String word,
  required String sourceType,
  String? sourceReference,
  String? contextSentence,
  String? definition,
  String? translation,
  String? partOfSpeech,
}) async {
  final host = ModalRoute.of(context);
  EngagementCue.saved.warm(context);
  final vocab = context.read<VocabProvider>();
  final epoch = vocab.resetEpoch;
  final outcome = await showModalBottomSheet<_SaveOutcome>(
    sheetAnimationStyle: FxPolicy.reduced(context)
        ? AnimationStyle.noAnimation
        : null,
    context: context,
    isScrollControlled: true,
    backgroundColor: Colors.transparent,
    builder: (_) => _QuickSaveWordSheet(
      epoch: epoch,
      word: word,
      sourceType: sourceType,
      sourceReference: sourceReference,
      contextSentence: contextSentence,
      definition: definition,
      translation: translation,
      partOfSpeech: partOfSpeech,
    ),
  );
  if (outcome == null ||
      !context.mounted ||
      host?.isCurrent == false ||
      vocab.isStale(epoch)) {
    return;
  }

  // Only the host owns the notice. The sheet may already be unmounted.
  final message = outcome.message;
  if (outcome.partial) {
    AppNotifier.warning(message);
  } else if (outcome.duplicate) {
    AppNotifier.info(message);
  } else {
    AppNotifier.success(
      message,
      iconBuilder: (icon) => FxPolicy.isLite
          ? icon
          : FxBurst(
              eventId: outcome,
              animateInitial: true,
              kind: FxKind.micro,
              tone: FxTone.success,
              duration: EngagementCue.saved.duration,
              artBuilder: EngagementCue.saved.art,
              child: icon,
            ),
    );
  }
}

class _SaveOutcome {
  const _SaveOutcome(
    this.result,
    this.added,
    this.requested, {
    this.alreadyThere = 0,
  });
  final QuickSaveVocabularyResult result;
  final int added;
  final int requested;
  final int alreadyThere;

  bool get partial => added + alreadyThere < requested;
  bool get duplicate =>
      !partial &&
      added == 0 &&
      (alreadyThere > 0 ||
          (result.alreadyInCollection &&
              !result.reviewScheduled &&
              requested == 0));

  IconData get icon {
    if (partial) return Icons.warning_amber_rounded;
    if (added > 0) return Icons.collections_bookmark_rounded;
    if (alreadyThere > 0 || result.alreadyInCollection) {
      return Icons.event_repeat_rounded;
    }
    return Icons.bookmark_added_rounded;
  }

  String get message {
    final word = result.normalizedWord;
    final saved = added > 0
        ? 'vocabulary.savedToCollections'.tr(args: [word, '$added'])
        : alreadyThere > 0
        ? 'vocabulary.alreadyInCollections'.tr(args: [word, '$alreadyThere'])
        : result.alreadyInCollection && result.reviewScheduled
        ? 'vocabulary.resavedForReview'.tr()
        : result.alreadyInCollection
        ? 'vocabulary.alreadyInVocabulary'.tr(args: [word])
        : result.createdNewItem
        ? 'vocabulary.savedNewWord'.tr(args: [word])
        : 'vocabulary.savedWord'.tr(args: [word]);
    return partial ? "$saved · ${'vocabulary.addToDeckFailed'.tr()}" : saved;
  }
}

class _QuickSaveWordSheet extends StatefulWidget {
  final int epoch;
  final String word;
  final String sourceType;
  final String? sourceReference;
  final String? contextSentence;
  final String? definition;
  final String? translation;
  final String? partOfSpeech;

  const _QuickSaveWordSheet({
    required this.epoch,
    required this.word,
    required this.sourceType,
    this.sourceReference,
    this.contextSentence,
    this.definition,
    this.translation,
    this.partOfSpeech,
  });

  @override
  State<_QuickSaveWordSheet> createState() => _QuickSaveWordSheetState();
}

class _QuickSaveWordSheetState extends State<_QuickSaveWordSheet> {
  final _selectedDeckIds = <String>{};
  bool _isSaving = false;
  bool _isCreating = false;
  int _failures = 0;
  _SaveOutcome? _outcome;

  Future<void> _saveWord() async {
    final vocab = context.read<VocabProvider>();
    final epoch = widget.epoch;
    if (_isSaving || vocab.isStale(epoch)) return;
    final decks = _selectedDeckIds.toList();

    setState(() {
      _isSaving = true;
    });

    try {
      Future<_SaveOutcome?> save() async {
        final service = sl<QuickSaveVocabularyService>();
        final result = await service.quickSaveWord(
          word: widget.word,
          sourceType: widget.sourceType,
          sourceReference: widget.sourceReference,
          contextSentence: widget.contextSentence,
          definition: widget.definition,
          translation: widget.translation,
          partOfSpeech: widget.partOfSpeech,
        );

        var addedToDecks = 0;
        var alreadyInDecks = 0;
        final userVocabId = result.userVocabularyId;
        if (userVocabId != null) {
          for (final deckId in decks) {
            if (vocab.isStale(epoch)) return null;
            try {
              switch (await vocab.addWordToDeck(deckId, userVocabId)) {
                case DeckAddResult.added:
                  addedToDecks++;
                case DeckAddResult.alreadyInDeck:
                  alreadyInDecks++;
                case DeckAddResult.failed:
                  break;
              }
            } catch (_) {
              // The word is already saved. Keep trying the remaining decks.
            }
          }
        }
        return _SaveOutcome(
          result,
          addedToDecks,
          decks.length,
          alreadyThere: alreadyInDecks,
        );
      }

      final outcome = decks.isEmpty
          ? await save()
          : await vocab.batchDeckUpdates(save);
      if (outcome == null ||
          !mounted ||
          vocab.isStale(epoch) ||
          ModalRoute.of(context)?.isActive == false) {
        return;
      }
      // Play during the sheet's reverse transition, with no extra wait.
      setState(() => _outcome = outcome);
      if (ModalRoute.isCurrentOf(context) == true) {
        Navigator.of(context).pop(outcome);
      }
    } catch (_) {
      if (!mounted ||
          vocab.isStale(epoch) ||
          ModalRoute.of(context)?.isActive == false) {
        return;
      }
      setState(() {
        _isSaving = false;
        _failures++;
      });
    }
  }

  Widget _saving(BuildContext context) {
    final outcome = _outcome;
    if (outcome == null) {
      return FxPolicy.reduced(context) || FxPolicy.isLite
          ? const Icon(Icons.hourglass_top_rounded)
          : const SizedBox.square(
              dimension: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            );
    }
    if (outcome.duplicate) return const Icon(Icons.check_rounded);
    return FxPop(
      eventId: outcome,
      animateInitial: true,
      child: Icon(outcome.icon),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isDark = theme.brightness == Brightness.dark;

    final vocab = context.watch<VocabProvider>();
    final stale = vocab.isStale(widget.epoch);
    if (stale || _outcome != null) {
      if (ModalRoute.isCurrentOf(context) == true) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted && ModalRoute.isCurrentOf(context) == true) {
            Navigator.of(
              context,
            ).pop(vocab.isStale(widget.epoch) ? null : _outcome);
          }
        });
      }
      if (stale) return const SizedBox.shrink();
    }
    final decks = vocab.decks;

    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: Container(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xl,
          AppSpacing.md,
          AppSpacing.xl,
          AppSpacing.xl,
        ),
        decoration: BoxDecoration(
          color: scheme.surface,
          borderRadius: const BorderRadius.vertical(
            top: Radius.circular(AppRadius.xl),
          ),
        ),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(
                child: Container(
                  width: 40,
                  height: 4,
                  decoration: BoxDecoration(
                    color: scheme.outlineVariant,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Text(
                'vocabulary.saveToVocabulary'.tr(),
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.md,
                  vertical: AppSpacing.md,
                ),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.surfaceDarkChat
                      : AppColors.primary.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
                child: Text(
                  widget.word,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: isDark ? scheme.onSurface : scheme.primary,
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Text(
                'vocabulary.collectionPickerTitle'.tr(),
                style: theme.textTheme.labelLarge?.copyWith(
                  fontWeight: FontWeight.w600,
                  color: scheme.onSurface,
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  for (final deck in decks)
                    FilterChip(
                      avatar: Container(
                        width: 14,
                        height: 14,
                        decoration: BoxDecoration(
                          gradient: deckGradient(deckColorFromHex(deck.color)),
                          shape: BoxShape.circle,
                        ),
                      ),
                      label: Text(deck.name),
                      selected: _selectedDeckIds.contains(deck.id),
                      selectedColor: deckColorFromHex(
                        deck.color,
                      ).withValues(alpha: 0.2),
                      onSelected: _isSaving
                          ? null
                          : (on) => setState(
                              () => on
                                  ? _selectedDeckIds.add(deck.id)
                                  : _selectedDeckIds.remove(deck.id),
                            ),
                    ),
                  if (!_isCreating)
                    ActionChip(
                      avatar: const Icon(Icons.add, size: 18),
                      label: Text('vocabulary.newCollection'.tr()),
                      onPressed: _isSaving
                          ? null
                          : () => setState(() => _isCreating = true),
                    ),
                ],
              ),
              if (_isCreating) ...[
                const SizedBox(height: 8),
                NewDeckComposer(
                  onCreated: (deck) => setState(() {
                    _selectedDeckIds.add(deck.id);
                    _isCreating = false;
                  }),
                  onCancel: () => setState(() => _isCreating = false),
                ),
              ],
              if (_failures > 0 && !_isSaving) ...[
                const SizedBox(height: 10),
                Semantics(
                  liveRegion: true,
                  child: FxNudge(
                    eventId: _failures,
                    animateInitial: true,
                    child: Text(
                      'vocabulary.saveWordFailed'.tr(),
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: scheme.error,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 16),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: _isSaving
                          ? null
                          : () => Navigator.of(context).pop(),
                      child: Text('common.cancel'.tr()),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: FilledButton(
                      onPressed: _isSaving ? null : _saveWord,
                      child: _isSaving
                          ? _saving(context)
                          : Text('vocabulary.saveWord'.tr()),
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
