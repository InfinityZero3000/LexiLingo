import 'dart:math';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/new_deck_composer.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/confirm_dialog.dart';

/// Full flashcard bottom sheet for a [VocabWord].
/// Front: word + IPA + part of speech + tap hint.
/// Back : definition + example + audio speak button.
void showVocabWordDetail(BuildContext context, VocabWord word) {
  showModalBottomSheet(
    context: context,
    isScrollControlled: true,
    backgroundColor: Colors.transparent,
    builder: (_) => _VocabWordDetailSheet(word: word),
  );
}

class _VocabWordDetailSheet extends StatefulWidget {
  final VocabWord word;
  const _VocabWordDetailSheet({required this.word});

  @override
  State<_VocabWordDetailSheet> createState() => _VocabWordDetailSheetState();
}

class _VocabWordDetailSheetState extends State<_VocabWordDetailSheet>
    with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;
  late final Animation<double> _anim;
  bool _showBack = false;
  bool _deleting = false;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 500),
    );
    _anim = Tween<double>(
      begin: 0,
      end: 1,
    ).animate(CurvedAnimation(parent: _ctrl, curve: Curves.easeInOut));
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  void _flip() {
    if (_ctrl.isAnimating) return;
    if (_showBack) {
      _ctrl.reverse().then((_) => setState(() => _showBack = false));
    } else {
      _ctrl.forward().then((_) => setState(() => _showBack = true));
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final cs = Theme.of(context).colorScheme;

    return DraggableScrollableSheet(
      initialChildSize: 0.75,
      minChildSize: 0.5,
      maxChildSize: 0.92,
      builder: (context, scrollController) {
        return Container(
          decoration: BoxDecoration(
            color: cs.surface,
            borderRadius: const BorderRadius.vertical(
              top: Radius.circular(AppRadius.xl),
            ),
          ),
          child: Column(
            children: [
              // Drag handle
              Center(
                child: Container(
                  margin: const EdgeInsets.only(
                    top: AppSpacing.md,
                    bottom: AppSpacing.xs,
                  ),
                  width: 40,
                  height: 4,
                  decoration: BoxDecoration(
                    color: cs.onSurfaceVariant.withValues(alpha: 0.3),
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),

              // Header row
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 20,
                  vertical: AppSpacing.sm,
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Flexible(
                      child: Text(
                        'vocabulary.flashcard'.tr(),
                        style: TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 18,
                          color: cs.onSurface,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    Row(
                      children: [
                        _FlipHintChip(showBack: _showBack),
                        const SizedBox(width: 8),
                        IconButton(
                          icon: Icon(Icons.close, color: cs.onSurfaceVariant),
                          onPressed: () => Navigator.pop(context),
                        ),
                      ],
                    ),
                  ],
                ),
              ),

              // Flashcard
              Expanded(
                child: SingleChildScrollView(
                  controller: scrollController,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 20,
                    vertical: AppSpacing.sm,
                  ),
                  child: Column(
                    children: [
                      GestureDetector(
                        onTap: _flip,
                        child: AnimatedBuilder(
                          animation: _anim,
                          builder: (context, _) {
                            final angle = _anim.value * pi;
                            final showingBack = angle > pi / 2;
                            return Transform(
                              alignment: Alignment.center,
                              transform: Matrix4.identity()
                                ..setEntry(3, 2, 0.001)
                                ..rotateY(angle),
                              child: showingBack
                                  ? Transform(
                                      alignment: Alignment.center,
                                      transform: Matrix4.identity()
                                        ..rotateY(pi),
                                      child: _CardBack(
                                        word: widget.word,
                                        isDark: isDark,
                                      ),
                                    )
                                  : _CardFront(
                                      word: widget.word,
                                      isDark: isDark,
                                    ),
                            );
                          },
                        ),
                      ),

                      const SizedBox(height: 24),

                      // Action buttons
                      Row(
                        children: [
                          Expanded(
                            child: _ActionButton(
                              icon: Icons.flip,
                              label: _showBack
                                  ? 'vocabulary.showFront'.tr()
                                  : 'vocabulary.flipCard'.tr(),
                              onTap: _flip,
                              color: Theme.of(context).colorScheme.primary,
                            ),
                          ),
                          const SizedBox(width: 12),
                          SpeakIconButton(
                            text: widget.word.word,
                            audioUrl: widget.word.recording,
                            size: 32,
                          ),
                        ],
                      ),

                      if (widget.word.userVocabularyId != null) ...[
                        const SizedBox(height: 12),
                        _ActionButton(
                          icon: Icons.bookmark_add_outlined,
                          label: 'vocabulary.addToDeck'.tr(),
                          onTap: () => _showAddToDeckOptions(context),
                          color: Theme.of(context).colorScheme.primary,
                        ),
                        const SizedBox(height: AppSpacing.md),
                        _ActionButton(
                          icon: Icons.delete_outline_rounded,
                          label: 'vocabulary.deleteWord'.tr(),
                          onTap: _delete,
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ],
                      const SizedBox(height: 32),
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

  Future<void> _delete() async {
    if (_deleting) return;
    final provider = context.read<VocabProvider>();
    final confirmed = await showConfirm(
      context,
      title: 'vocabulary.deleteWordTitle'.tr(args: [widget.word.word]),
      message: 'vocabulary.deleteWordMessage'.tr(),
      confirmLabel: 'vocabulary.deleteWord'.tr(),
      danger: true,
    );
    if (!confirmed || !mounted) return;
    _deleting = true;
    final removed = await provider.removeWord(widget.word);
    _deleting = false;
    if (!removed) {
      AppNotifier.error('vocabulary.deleteWordFailed'.tr());
      return;
    }
    AppNotifier.success(
      'vocabulary.deleteWordDone'.tr(args: [widget.word.word]),
    );
    if (mounted) Navigator.pop(context);
  }

  void _showAddToDeckOptions(BuildContext context) {
    final vocabProvider = Provider.of<VocabProvider>(context, listen: false);
    final userVocabId = widget.word.userVocabularyId;

    if (userVocabId == null) {
      AppNotifier.info('vocabulary.addWordFirst'.tr());
      return;
    }

    var composing = false;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (context) {
        return StatefulBuilder(
          builder: (context, setSheetState) {
            final decks = vocabProvider.decks;
            return Container(
              padding: EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.lg,
                AppSpacing.lg,
                AppSpacing.lg + MediaQuery.viewInsetsOf(context).bottom,
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'vocabulary.addToDeckTitle'.tr(),
                    style: const TextStyle(
                      fontWeight: FontWeight.bold,
                      fontSize: 18,
                    ),
                  ),
                  const SizedBox(height: 12),
                  if (composing)
                    NewDeckComposer(
                      onCancel: () => setSheetState(() => composing = false),
                      onCreated: (deck) async {
                        final added = await vocabProvider.addWordToDeck(
                          deck.id,
                          userVocabId,
                        );
                        if (!context.mounted) return;
                        Navigator.pop(context);
                        if (added != DeckAddResult.failed) {
                          AppNotifier.success(
                            'vocabulary.addToDeckSuccess'.tr(args: [deck.name]),
                          );
                        } else {
                          AppNotifier.error('vocabulary.addToDeckFailed'.tr());
                        }
                      },
                    )
                  else
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(
                        Icons.add_circle,
                        color: Theme.of(context).colorScheme.primary,
                      ),
                      title: Text('vocabulary.newCollection'.tr()),
                      onTap: () => setSheetState(() => composing = true),
                    ),
                  if (decks.isEmpty)
                    (composing
                        ? const SizedBox.shrink()
                        : Padding(
                            padding: const EdgeInsets.symmetric(
                              vertical: AppSpacing.xl,
                            ),
                            child: Center(
                              child: Text('vocabulary.noDecksFound'.tr()),
                            ),
                          ))
                  else
                    Flexible(
                      child: ListView.builder(
                        shrinkWrap: true,
                        itemCount: decks.length,
                        itemBuilder: (context, index) {
                          final deck = decks[index];
                          Color deckColor;
                          try {
                            deckColor = Color(
                              int.parse(
                                'FF${deck.color.replaceAll('#', '')}',
                                radix: 16,
                              ),
                            );
                          } catch (_) {
                            deckColor = Theme.of(context).colorScheme.primary;
                          }

                          return ListTile(
                            leading: Icon(Icons.bookmark, color: deckColor),
                            title: Text(deck.name),
                            trailing: IconButton(
                              icon: Icon(
                                Icons.add_circle_outline,
                                color: Theme.of(context).colorScheme.primary,
                              ),
                              onPressed: () async {
                                final added = await vocabProvider.addWordToDeck(
                                  deck.id,
                                  userVocabId,
                                );
                                if (context.mounted) {
                                  Navigator.pop(context);
                                  if (added == DeckAddResult.alreadyInDeck) {
                                    AppNotifier.info(
                                      'vocabulary.alreadyInDeck'.tr(
                                        args: [deck.name],
                                      ),
                                    );
                                  } else if (added == DeckAddResult.added) {
                                    AppNotifier.success(
                                      'vocabulary.addToDeckSuccess'.tr(
                                        args: [deck.name],
                                      ),
                                    );
                                  } else {
                                    AppNotifier.error(
                                      'vocabulary.addToDeckFailed'.tr(),
                                    );
                                  }
                                }
                              },
                            ),
                          );
                        },
                      ),
                    ),
                ],
              ),
            );
          },
        );
      },
    );
  }
}

// ── Front face ──────────────────────────────────────────────────────────────

class _CardFront extends StatelessWidget {
  final VocabWord word;
  final bool isDark;
  const _CardFront({required this.word, required this.isDark});

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      constraints: const BoxConstraints(minHeight: 260),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: isDark
              ? [const Color(0xFF1E293B), const Color(0xFF0F172A)]
              : [Colors.white, const Color(0xFFF8FAFF)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(AppRadius.xl),
        border: Border.all(
          color: isDark
              ? Colors.white.withValues(alpha: 0.08)
              : Theme.of(context).colorScheme.primary.withValues(alpha: 0.12),
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isDark ? 0.3 : 0.08),
            blurRadius: 24,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      padding: const EdgeInsets.all(AppSpacing.xxl),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          // Part of speech badge
          if (word.partOfSpeech != null && word.partOfSpeech!.isNotEmpty)
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.md,
                vertical: AppSpacing.xs,
              ),
              decoration: BoxDecoration(
                color: Theme.of(
                  context,
                ).colorScheme.primary.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(AppRadius.lg),
              ),
              child: Text(
                word.partOfSpeech!,
                style: Theme.of(context).textTheme.bodySmall!.copyWith(
                  color: Theme.of(context).colorScheme.primary,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),

          const SizedBox(height: 24),

          // Word
          Text(
            word.word,
            textAlign: TextAlign.center,
            style: TextStyle(
              fontSize: 44,
              fontWeight: FontWeight.bold,
              letterSpacing: -1,
              color: cs.onSurface,
            ),
          ),

          const SizedBox(height: 12),

          // IPA pronunciation
          if (word.pronunciation != null && word.pronunciation!.isNotEmpty)
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(
                  Icons.record_voice_over_outlined,
                  size: 16,
                  color: cs.onSurfaceVariant,
                ),
                const SizedBox(width: 6),
                Text(
                  word.pronunciation!,
                  style: TextStyle(
                    fontSize: 18,
                    color: cs.onSurfaceVariant,
                    fontStyle: FontStyle.italic,
                  ),
                ),
              ],
            ),

          const SizedBox(height: 32),

          // Tap hint
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                Icons.touch_app_rounded,
                size: 18,
                color: cs.onSurfaceVariant.withValues(alpha: 0.5),
              ),
              const SizedBox(width: 6),
              Flexible(
                child: Text(
                  'vocabulary.tapToRevealDefinition'.tr(),
                  style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                    color: cs.onSurfaceVariant.withValues(alpha: 0.6),
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

// ── Back face ──────────────────────────────────────────────────────────────

class _CardBack extends StatelessWidget {
  final VocabWord word;
  final bool isDark;
  const _CardBack({required this.word, required this.isDark});

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final credit = word.translation?['audio_credit'];
    return Container(
      width: double.infinity,
      constraints: const BoxConstraints(minHeight: 260),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: isDark
              ? [const Color(0xFF1A2744), const Color(0xFF0F172A)]
              : [const Color(0xFFEEF4FF), Colors.white],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(AppRadius.xl),
        border: Border.all(
          color: Theme.of(context).colorScheme.primary.withValues(alpha: 0.18),
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isDark ? 0.3 : 0.08),
            blurRadius: 24,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      padding: const EdgeInsets.all(28),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Word mini header
          Row(
            children: [
              Text(
                word.word,
                style: TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.bold,
                  color: Theme.of(context).colorScheme.primary,
                ),
              ),
              const Spacer(),
              SpeakIconButton(
                text: word.word,
                audioUrl: word.recording,
                size: 22,
                color: Theme.of(context).colorScheme.primary,
              ),
            ],
          ),

          if (credit is Map && word.recording != null)
            SelectableText(
              [
                'Free Dictionary API · Wikimedia Commons',
                credit['artist'],
                credit['license'],
                credit['source'],
                credit['license_url'],
              ].whereType<String>().join(' · '),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          const Divider(height: 24),

          // Definition
          _SectionLabel(label: 'vocabulary.definition'.tr()),
          const SizedBox(height: 8),
          word.definition.isEmpty
              ? Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: AppSpacing.md,
                  ),
                  decoration: BoxDecoration(
                    color: Theme.of(
                      context,
                    ).colorScheme.primary.withValues(alpha: 0.06),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    border: Border.all(
                      color: Theme.of(
                        context,
                      ).colorScheme.primary.withValues(alpha: 0.15),
                    ),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        Icons.info_outline,
                        size: 16,
                        color: Theme.of(
                          context,
                        ).colorScheme.primary.withValues(alpha: 0.6),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'vocabulary.noDefinitionYet'.tr(),
                          style: Theme.of(context).textTheme.bodyMedium!
                              .copyWith(
                                height: 1.5,
                                fontStyle: FontStyle.italic,
                                color: cs.onSurface.withValues(alpha: 0.5),
                              ),
                        ),
                      ),
                    ],
                  ),
                )
              : Text(
                  word.definition,
                  style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                    height: 1.6,
                    color: cs.onSurface,
                  ),
                ),

          // Translation in the learner's language
          ..._buildTranslation(context, cs),

          // Example
          if (word.example != null && word.example!.isNotEmpty) ...[
            const SizedBox(height: 20),
            _SectionLabel(label: 'vocabulary.exampleLabel'.tr()),
            const SizedBox(height: 8),
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: Theme.of(
                  context,
                ).colorScheme.primary.withValues(alpha: 0.07),
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(
                  color: Theme.of(
                    context,
                  ).colorScheme.primary.withValues(alpha: 0.15),
                ),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '"',
                    style: Theme.of(context).textTheme.headlineMedium!.copyWith(
                      height: 0.9,
                      color: Theme.of(
                        context,
                      ).colorScheme.primary.withValues(alpha: 0.5),
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      word.example!,
                      style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                        height: 1.5,
                        color: cs.onSurfaceVariant,
                        fontStyle: FontStyle.italic,
                      ),
                    ),
                  ),
                  SpeakIconButton(
                    text: word.example!,
                    size: 18,
                    color: cs.onSurfaceVariant,
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  List<Widget> _buildTranslation(BuildContext context, ColorScheme cs) {
    final locale = context.locale.languageCode;
    final gloss = word.gloss(locale);
    final definitionTr = word.definitionIn(locale);
    if (gloss == null && definitionTr == null) return const [];
    return [
      const SizedBox(height: 20),
      _SectionLabel(label: 'vocabulary.translationLabel'.tr()),
      const SizedBox(height: 8),
      if (gloss != null)
        Text(
          gloss,
          style: Theme.of(
            context,
          ).textTheme.bodyLarge!.copyWith(height: 1.6, color: cs.onSurface),
        ),
      if (definitionTr != null)
        Padding(
          padding: EdgeInsets.only(top: gloss != null ? AppSpacing.xs : 0),
          child: Text(
            definitionTr,
            style: Theme.of(context).textTheme.bodyMedium!.copyWith(
              height: 1.5,
              color: cs.onSurfaceVariant,
            ),
          ),
        ),
    ];
  }
}

class _SectionLabel extends StatelessWidget {
  final String label;
  const _SectionLabel({required this.label});

  @override
  Widget build(BuildContext context) {
    return Text(
      label.toUpperCase(),
      style: Theme.of(context).textTheme.labelSmall!.copyWith(
        fontWeight: FontWeight.w700,
        letterSpacing: 1.2,
        color: Theme.of(context).colorScheme.primary,
      ),
    );
  }
}

class _FlipHintChip extends StatelessWidget {
  final bool showBack;
  const _FlipHintChip({required this.showBack});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: 10,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.primary.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.lg),
      ),
      child: Text(
        showBack ? 'vocabulary.cardBack'.tr() : 'vocabulary.cardFront'.tr(),
        style: Theme.of(context).textTheme.bodySmall!.copyWith(
          fontWeight: FontWeight.w600,
          color: Theme.of(context).colorScheme.primary,
        ),
      ),
    );
  }
}

class _ActionButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final Color color;
  const _ActionButton({
    required this.icon,
    required this.label,
    required this.onTap,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 14),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(AppRadius.md),
          border: Border.all(color: color.withValues(alpha: 0.25)),
        ),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(icon, color: color, size: 20),
            const SizedBox(width: 8),
            Text(
              label,
              style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                color: color,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
