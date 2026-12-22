import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/quick_save_word_sheet.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/markdown_message_content.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_corrections_sheet.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/voice_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:provider/provider.dart';

/// Loads a visual card for [text], about [focus]; null when none could be made.
typedef VisualCardLoader =
    Future<String?> Function(String text, {String? focus});

/// Interactive bottom sheet opened when a learner taps a highlighted (`**bold**`
/// or `*italic*`) word or phrase inside a Lexi message.
///
/// Gives instant context, TTS pronunciation, vocabulary quick-save, a visual
/// card drawn in the sheet itself, and a prompt asking Lexi for examples.
class LexiHighlightSheet extends StatelessWidget {
  final BuildContext hostContext;
  final String term;
  final LexiMessage message;
  final ValueChanged<String>? onAskLexi;
  final VisualCardLoader? onVisualize;

  const LexiHighlightSheet({
    super.key,
    required this.hostContext,
    required this.term,
    required this.message,
    this.onAskLexi,
    this.onVisualize,
  });

  static Future<void> show(
    BuildContext context, {
    required String term,
    required LexiMessage message,
    ValueChanged<String>? onAskLexi,
    VisualCardLoader? onVisualize,
  }) async {
    final cleaned = cleanHighlightedTerm(term);
    if (cleaned.isEmpty) return;
    HapticFeedback.selectionClick();

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => LexiHighlightSheet(
        hostContext: context,
        term: cleaned,
        message: message,
        onAskLexi: onAskLexi,
        onVisualize: onVisualize,
      ),
    );
  }

  /// Trims surrounding punctuation/quotes while keeping internal apostrophes,
  /// slashes, and hyphens (e.g. `don't`, `V-ing`, `he/she/it`).
  static String cleanHighlightedTerm(String raw) {
    final collapsed = raw.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (collapsed.isEmpty) return '';
    final stripped = collapsed
        .replaceAll(RegExp(r'''^[\s"'“”‘’`.,!?;:()\[\]{}<>•\-–—]+'''), '')
        .replaceAll(RegExp(r'''[\s"'“”‘’`.,!?;:()\[\]{}<>•\-–—]+$'''), '')
        .trim();
    return stripped.isEmpty ? collapsed : stripped;
  }

  /// Extracts the cleanest sentence/line from [fullContent] containing [term].
  static String extractContextSentence(String fullContent, String term) {
    final withoutFences = fullContent
        .replaceAll(RegExp(r'```[\s\S]*?```'), ' ')
        .replaceAll('**', '')
        .replaceAll('*', '')
        .trim();
    if (withoutFences.isEmpty) return term;

    final lowerTerm = term.toLowerCase();
    // Split on newlines or sentence-ending punctuation.
    final candidates = withoutFences
        .split(RegExp(r'(?:\r?\n)+|(?<=[.!?])\s+'))
        .map((s) => s.replaceFirst(RegExp(r'^[•\-*]\s*'), '').trim())
        .where((s) => s.isNotEmpty)
        .toList();

    for (final line in candidates) {
      if (line.toLowerCase().contains(lowerTerm)) {
        return line;
      }
    }
    return candidates.isNotEmpty ? candidates.first : withoutFences;
  }

  LexiCorrection? _matchingCorrection() {
    final lower = term.toLowerCase();
    for (final c in message.corrections) {
      if (c.correction.toLowerCase().contains(lower) ||
          c.errorSpan.toLowerCase().contains(lower)) {
        return c;
      }
    }
    return null;
  }

  String _termKindLabel() {
    final words = term.split(RegExp(r'\s+'));
    if (words.length >= 2) {
      return 'lexiChat.highlightPhraseBadge'.tr();
    }
    return 'lexiChat.highlightKeyTermBadge'.tr();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final primary = AppColorRoles.primary(isDark);
    final contextSentence = extractContextSentence(message.content, term);
    final matchedCorrection = _matchingCorrection();
    final concepts = describeConcepts(
      message.linkedConcepts,
      message.conceptLabels,
    ).take(4).toList();
    final voice = hostContext.mounted
        ? hostContext.read<VoiceProvider?>()
        : null;
    final canSave = context.read<VocabProvider?>() != null;

    final highlightFill = isDark
        ? const Color(0xFF544210)
        : const Color(0xFFFFECB3);
    final highlightBorder = isDark
        ? AppColors.accentYellow.withValues(alpha: 0.65)
        : const Color(0xFFF59E0B).withValues(alpha: 0.55);
    final highlightText = isDark
        ? const Color(0xFFFFF5BE)
        : const Color(0xFF3D2500);

    return Container(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.of(context).size.height * 0.78,
      ),
      decoration: BoxDecoration(
        color: isDark ? AppColors.surfaceDark : theme.colorScheme.surface,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
        border: Border(
          top: BorderSide(
            color: isDark ? AppColors.borderDarkSoft : AppColors.grey200,
          ),
        ),
      ),
      child: SafeArea(
        top: false,
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.xl,
            AppSpacing.md,
            AppSpacing.xl,
            AppSpacing.xl,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Drag handle
              Center(
                child: Container(
                  width: 36,
                  height: 4,
                  decoration: BoxDecoration(
                    color: theme.colorScheme.outlineVariant,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              const SizedBox(height: AppSpacing.lg),

              // Badge row
              Row(
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: highlightFill,
                      borderRadius: BorderRadius.circular(AppRadius.sm),
                      border: Border.all(color: highlightBorder),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          Icons.auto_awesome_rounded,
                          size: 13,
                          color: highlightText,
                        ),
                        const SizedBox(width: 4),
                        Text(
                          _termKindLabel(),
                          style: theme.textTheme.labelSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                            color: highlightText,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const Spacer(),
                  IconButton(
                    visualDensity: VisualDensity.compact,
                    tooltip: 'lexiChat.highlightCopyTooltip'.tr(),
                    onPressed: () {
                      Clipboard.setData(ClipboardData(text: term));
                      AppNotifier.info('lexiChat.highlightCopied'.tr());
                    },
                    icon: Icon(
                      Icons.copy_rounded,
                      size: 18,
                      color: AppColorRoles.textSecondary(isDark),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.sm),

              // Highlighted term hero row + TTS button
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.lg,
                  vertical: AppSpacing.md,
                ),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.surfaceDarkCard
                      : AppColors.skyBackground,
                  borderRadius: BorderRadius.circular(AppRadius.lg),
                  border: Border.all(
                    color: isDark
                        ? AppColors.borderDarkSoft
                        : AppColors.skyBorder,
                  ),
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        term,
                        style: theme.textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                          color: isDark
                              ? AppColors.textOnDarkPrimary
                              : AppColors.textDark,
                          letterSpacing: -0.3,
                        ),
                      ),
                    ),
                    if (voice != null)
                      ChangeNotifierProvider<VoiceProvider>.value(
                        value: voice,
                        child: SpeakIconButton(
                          text: term,
                          size: 22,
                          color: primary,
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: AppSpacing.md),

              // Context sentence card
              Text(
                'lexiChat.highlightContextLabel'.tr(),
                style: theme.textTheme.labelMedium?.copyWith(
                  fontWeight: FontWeight.w600,
                  color: AppColorRoles.textSecondary(isDark),
                ),
              ),
              const SizedBox(height: AppSpacing.xs),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(AppSpacing.md),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.surfaceDarkInk.withValues(alpha: 0.7)
                      : AppColors.grey50,
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  border: Border.all(
                    color: isDark
                        ? AppColors.surfaceDarkChat
                        : AppColors.grey200,
                  ),
                ),
                child: _buildHighlightedSentence(
                  context,
                  sentence: contextSentence,
                  highlightTerm: term,
                  isDark: isDark,
                  highlightFill: highlightFill,
                  highlightText: highlightText,
                ),
              ),

              // Matching correction insight (if any)
              if (matchedCorrection != null) ...[
                const SizedBox(height: AppSpacing.md),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(AppSpacing.md),
                  decoration: BoxDecoration(
                    color: context.status.success.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    border: Border.all(
                      color: context.status.success.withValues(alpha: 0.35),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Wrap(
                        spacing: 8,
                        runSpacing: 4,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            matchedCorrection.errorSpan,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              color: theme.colorScheme.error,
                              decoration: TextDecoration.lineThrough,
                            ),
                          ),
                          Icon(
                            Icons.arrow_forward_rounded,
                            size: 14,
                            color: context.status.success,
                          ),
                          Text(
                            matchedCorrection.correction,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              fontWeight: FontWeight.w700,
                              color: context.status.success,
                            ),
                          ),
                        ],
                      ),
                      if (matchedCorrection.explanation.trim().isNotEmpty) ...[
                        const SizedBox(height: AppSpacing.xs),
                        Text(
                          matchedCorrection.explanation,
                          style: theme.textTheme.bodySmall?.copyWith(
                            height: 1.45,
                            color: AppColorRoles.textSecondary(isDark),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],

              // Related concepts pills (if attached to message)
              if (concepts.isNotEmpty) ...[
                const SizedBox(height: AppSpacing.md),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    for (final c in concepts)
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color: primary.withValues(
                            alpha: isDark ? 0.14 : 0.08,
                          ),
                          borderRadius: BorderRadius.circular(AppRadius.pill),
                          border: Border.all(
                            color: primary.withValues(alpha: 0.3),
                          ),
                        ),
                        child: Text(
                          c.label,
                          style: theme.textTheme.labelSmall?.copyWith(
                            fontWeight: FontWeight.w600,
                            color: primary,
                          ),
                        ),
                      ),
                  ],
                ),
              ],

              const SizedBox(height: AppSpacing.lg),

              // Primary CTA: the card replaces the button in place
              if (onVisualize != null) ...[
                _VisualizeSection(
                  load: () => onVisualize!(message.content, focus: term),
                  messageId: message.id,
                ),
                const SizedBox(height: AppSpacing.sm),
              ],

              // Secondary actions row: Examples + Save to Vocabulary
              Row(
                children: [
                  if (onAskLexi != null) ...[
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: () {
                          Navigator.of(context).pop();
                          onAskLexi!(
                            'Give me 3 short, natural everyday examples using '
                            '"$term" and explain the nuance briefly.',
                          );
                        },
                        icon: Icon(
                          Icons.format_quote_rounded,
                          size: 17,
                          color: primary,
                        ),
                        label: Text(
                          'lexiChat.highlightExamplesAction'.tr(),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ),
                    if (canSave) const SizedBox(width: AppSpacing.sm),
                  ],
                  if (canSave)
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: () {
                          Navigator.of(context).pop();
                          if (!hostContext.mounted) return;
                          showQuickSaveWordSheet(
                            hostContext,
                            word: term.toLowerCase(),
                            sourceType: 'lexi_chat',
                            sourceReference: message.id,
                            contextSentence: contextSentence,
                          );
                        },
                        icon: Icon(
                          Icons.bookmark_add_outlined,
                          size: 17,
                          color: primary,
                        ),
                        label: Text(
                          'lexiChat.highlightSaveWordAction'.tr(),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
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

  Widget _buildHighlightedSentence(
    BuildContext context, {
    required String sentence,
    required String highlightTerm,
    required bool isDark,
    required Color highlightFill,
    required Color highlightText,
  }) {
    final baseStyle = Theme.of(context).textTheme.bodyMedium?.copyWith(
      height: 1.5,
      color: isDark ? AppColors.textOnDarkSecondary : AppColors.textDark,
    );
    final idx = sentence.toLowerCase().indexOf(highlightTerm.toLowerCase());
    if (idx < 0 || highlightTerm.isEmpty) {
      return Text(sentence, style: baseStyle);
    }
    final end = idx + highlightTerm.length;
    return Text.rich(
      TextSpan(
        style: baseStyle,
        children: [
          if (idx > 0) TextSpan(text: sentence.substring(0, idx)),
          WidgetSpan(
            alignment: PlaceholderAlignment.middle,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
              decoration: BoxDecoration(
                color: highlightFill,
                borderRadius: BorderRadius.circular(5),
              ),
              child: Text(
                sentence.substring(idx, end),
                style: baseStyle?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: highlightText,
                ),
              ),
            ),
          ),
          if (end < sentence.length) TextSpan(text: sentence.substring(end)),
        ],
      ),
    );
  }
}

class _VisualizeSection extends StatefulWidget {
  final Future<String?> Function() load;
  final String messageId;

  const _VisualizeSection({required this.load, required this.messageId});

  @override
  State<_VisualizeSection> createState() => _VisualizeSectionState();
}

class _VisualizeSectionState extends State<_VisualizeSection> {
  String? _card;
  bool _loading = false;
  bool _failed = false;

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _failed = false;
    });
    final card = await widget.load();
    if (!mounted) return;
    setState(() {
      _loading = false;
      _card = card;
      _failed = card == null;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      Scrollable.ensureVisible(
        context,
        duration: const Duration(milliseconds: 250),
        alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtEnd,
      );
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    if (_card case final card?) {
      return MarkdownMessageContent(
        content: card,
        isDark: isDark,
        selectable: false,
        saveSourceType: 'lexi_chat',
        saveSourceReference: widget.messageId,
      );
    }
    final foreground = isDark
        ? AppColors.surfaceDarkInk
        : AppColors.textInverted;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilledButton.icon(
          onPressed: _loading ? () {} : _load,
          icon: _loading
              ? SizedBox.square(
                  dimension: 18,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: foreground,
                  ),
                )
              : const Icon(Icons.auto_awesome_mosaic_rounded, size: 18),
          label: Text('lexiChat.highlightVisualizeAction'.tr()),
          style: FilledButton.styleFrom(
            backgroundColor: AppColorRoles.primary(isDark),
            foregroundColor: foreground,
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.lg,
              vertical: AppSpacing.md,
            ),
          ),
        ),
        if (_failed)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.xs),
            child: Text(
              'lexiChat.visualizeFailed'.tr(),
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.error,
              ),
            ),
          ),
      ],
    );
  }
}
