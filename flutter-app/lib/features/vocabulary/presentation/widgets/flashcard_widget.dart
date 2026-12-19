import 'package:lexilingo_app/core/fx/fx.dart';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Flashcard Widget with Flip Animation
/// Clean Code: Single responsibility - render and animate flashcard
class FlashcardWidget extends StatefulWidget {
  final ReviewCardEntity card;
  final bool isFlipped;
  final VoidCallback onTap;

  const FlashcardWidget({
    super.key,
    required this.card,
    required this.isFlipped,
    required this.onTap,
  });

  @override
  State<FlashcardWidget> createState() => _FlashcardWidgetState();
}

class _FlashcardWidgetState extends State<FlashcardWidget>
    with SingleTickerProviderStateMixin {
  late AnimationController _flipController;
  late Animation<double> _flipAnimation;

  @override
  void initState() {
    super.initState();
    _flipController = AnimationController(
      duration: const Duration(milliseconds: 450),
      vsync: this,
      value: widget.isFlipped ? 1 : 0,
    );

    _flipAnimation = Tween<double>(begin: 0, end: 1).animate(
      CurvedAnimation(parent: _flipController, curve: Curves.easeInOutCubic),
    );
  }

  bool get _static => FxPolicy.reduced(context) || FxPolicy.isLite;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_static) _flipController.value = widget.isFlipped ? 1 : 0;
  }

  @override
  void didUpdateWidget(FlashcardWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.card.userVocabulary.id != oldWidget.card.userVocabulary.id ||
        _static) {
      _flipController.value = widget.isFlipped ? 1 : 0;
    } else if (widget.isFlipped != oldWidget.isFlipped) {
      if (widget.isFlipped) {
        _flipController.forward();
      } else {
        _flipController.reverse();
      }
    }
  }

  @override
  void dispose() {
    _flipController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // Build each visible face at most once per widget update. Building both
    // up front could start the hidden audio prompt.
    Widget? front;
    Widget? back;
    return GestureDetector(
      onTap: widget.onTap,
      child: RepaintBoundary(
        child: AnimatedBuilder(
          animation: _flipAnimation,
          builder: (context, child) {
            // Calculate rotation
            final angle = _flipAnimation.value * pi;
            final isBackVisible = angle > pi / 2;

            return Transform(
              alignment: Alignment.center,
              transform: Matrix4.identity()
                ..setEntry(3, 2, 0.001) // Perspective
                ..rotateY(angle)
                ..scaleByDouble(
                  1 - .045 * sin(angle),
                  1 - .045 * sin(angle),
                  1,
                  1,
                ),
              child: isBackVisible
                  ? Transform(
                      alignment: Alignment.center,
                      transform: Matrix4.identity()..rotateY(pi),
                      child: back ??= RepaintBoundary(child: _buildCardBack()),
                    )
                  : (front ??= RepaintBoundary(child: _buildCardFront())),
            );
          },
        ),
      ),
    );
  }

  Widget _buildCardFront() {
    final vocabulary = widget.card.vocabularyItem;
    final hasGeneralTag = vocabulary.tags?.contains('general') ?? false;

    return Container(
      width: double.infinity,
      height: 380,
      decoration: BoxDecoration(
        color: Theme.of(context).brightness == Brightness.dark
            ? AppColors.surfaceDarkMuted
            : Colors.white,
        borderRadius: BorderRadius.circular(AppRadius.xl),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.1),
            blurRadius: 20,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xl,
        vertical: AppSpacing.xl,
      ),
      child: LayoutBuilder(
        builder: (context, box) => SingleChildScrollView(
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: box.maxHeight),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                CefrBadge(
                  level: vocabulary.difficultyLevel,
                  size: CefrBadgeSize.large,
                ),

                const SizedBox(height: 24),

                if (hasGeneralTag) ...[
                  // Hidden word placeholder for audio questions
                  Center(
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Container(
                          width: 90,
                          height: 90,
                          decoration: BoxDecoration(
                            color: Theme.of(
                              context,
                            ).colorScheme.primary.withValues(alpha: 0.1),
                            shape: BoxShape.circle,
                          ),
                          child: SpeakIconButton(
                            text: vocabulary.word,
                            size: 48,
                            color: Theme.of(context).colorScheme.primary,
                            autoplay: true,
                          ),
                        ),
                        const SizedBox(height: 16),
                        Text(
                          'vocabulary.audioQuestionHint'.tr(),
                          style: Theme.of(context).textTheme.bodyLarge!
                              .copyWith(
                                color: Theme.of(context)
                                    .colorScheme
                                    .onSurfaceVariant
                                    .withValues(alpha: 0.7),
                                fontWeight: FontWeight.w500,
                              ),
                          textAlign: TextAlign.center,
                        ),
                      ],
                    ),
                  ),
                ] else ...[
                  // Word
                  Text(
                    vocabulary.word,
                    style: const TextStyle(
                      fontSize: 38,
                      fontWeight: FontWeight.bold,
                      letterSpacing: -0.5,
                    ),
                    textAlign: TextAlign.center,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),

                  const SizedBox(height: 16),

                  // Pronunciation with Speak Button
                  Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      if (vocabulary.pronunciation != null)
                        Flexible(
                          child: Text(
                            vocabulary.pronunciation!,
                            style: TextStyle(
                              fontSize: 18,
                              color: Theme.of(
                                context,
                              ).colorScheme.onSurfaceVariant,
                              fontStyle: FontStyle.italic,
                            ),
                          ),
                        ),
                      const SizedBox(width: 8),
                      // TTS Speak Button
                      SpeakIconButton(
                        text: vocabulary.word,
                        size: 24,
                        color: Theme.of(context).colorScheme.primary,
                      ),
                    ],
                  ),

                  const SizedBox(height: 8),

                  // Part of speech
                  Text(
                    vocabulary.partOfSpeech,
                    style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                      fontWeight: FontWeight.w500,
                    ),
                  ),

                  const SizedBox(height: AppSpacing.md),
                ],

                // Tap hint
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(
                      Icons.touch_app,
                      size: 20,
                      color: Theme.of(
                        context,
                      ).colorScheme.onSurfaceVariant.withValues(alpha: 0.5),
                    ),
                    const SizedBox(width: 8),
                    Flexible(
                      child: Text(
                        'vocabulary.tapToReveal'.tr(),
                        style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                          color: Theme.of(
                            context,
                          ).colorScheme.onSurfaceVariant.withValues(alpha: 0.7),
                        ),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildCardBack() {
    final vocabulary = widget.card.vocabularyItem;
    final examples = vocabulary.examples;
    final locale = context.locale.languageCode;
    final gloss = vocabulary.getTranslation(locale);
    final definitionTr = vocabulary.getDefinitionTranslation(locale);
    final hasGeneralTag = vocabulary.tags?.contains('general') ?? false;

    return Container(
      width: double.infinity,
      height: 380,
      decoration: BoxDecoration(
        color: Theme.of(context).brightness == Brightness.dark
            ? AppColors.surfaceDarkMuted
            : Colors.white,
        borderRadius: BorderRadius.circular(AppRadius.xl),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.1),
            blurRadius: 20,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xl,
        vertical: AppSpacing.xl,
      ),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (hasGeneralTag) ...[
              Center(
                child: Column(
                  children: [
                    Text(
                      vocabulary.word,
                      style: Theme.of(context).textTheme.headlineLarge!
                          .copyWith(
                            fontWeight: FontWeight.bold,
                            letterSpacing: -0.5,
                          ),
                      textAlign: TextAlign.center,
                    ),
                    const SizedBox(height: 8),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        if (vocabulary.pronunciation != null)
                          Flexible(
                            child: Text(
                              vocabulary.pronunciation!,
                              style: Theme.of(context).textTheme.bodyLarge!
                                  .copyWith(
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.onSurfaceVariant,
                                    fontStyle: FontStyle.italic,
                                  ),
                            ),
                          ),
                        const SizedBox(width: 8),
                        SpeakIconButton(
                          text: vocabulary.word,
                          size: 20,
                          color: Theme.of(context).colorScheme.primary,
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      vocabulary.partOfSpeech,
                      style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                  ],
                ),
              ),
              const Divider(height: 24),
            ],
            // Definition section
            Text(
              'vocabulary.definition'.tr(),
              style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                fontWeight: FontWeight.w600,
                color: Theme.of(context).colorScheme.primary,
              ),
            ),
            const SizedBox(height: 8),
            vocabulary.definition.isEmpty
                ? Text(
                    'vocabulary.noDefinitionYet'.tr(),
                    style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                      height: 1.5,
                      fontStyle: FontStyle.italic,
                      color: Theme.of(
                        context,
                      ).colorScheme.onSurface.withValues(alpha: 0.45),
                    ),
                  )
                : Text(
                    vocabulary.definition,
                    style: const TextStyle(fontSize: 18, height: 1.5),
                  ),

            // Localized translation: short gloss, then the definition in the
            // user's language.
            if (gloss != null || definitionTr != null) ...[
              const SizedBox(height: 24),
              Text(
                'vocabulary.translationLabel'.tr(),
                style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                  fontWeight: FontWeight.w600,
                  color: Theme.of(context).colorScheme.primary,
                ),
              ),
              const SizedBox(height: 8),
              if (gloss != null)
                Text(gloss, style: const TextStyle(fontSize: 18, height: 1.5)),
              if (definitionTr != null)
                Padding(
                  padding: EdgeInsets.only(
                    top: gloss != null ? AppSpacing.xs : 0,
                  ),
                  child: Text(
                    definitionTr,
                    style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                      height: 1.5,
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
                  ),
                ),
            ],

            // Examples
            if (examples.isNotEmpty) ...[
              const SizedBox(height: 24),
              Text(
                'vocabulary.examples'.tr(),
                style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                  fontWeight: FontWeight.w600,
                  color: Theme.of(context).colorScheme.primary,
                ),
              ),
              const SizedBox(height: 12),
              ...examples
                  .take(3)
                  .map(
                    (example) => Padding(
                      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '• ',
                            style: Theme.of(context).textTheme.bodyLarge!
                                .copyWith(
                                  color: Theme.of(context).colorScheme.primary,
                                ),
                          ),
                          Expanded(
                            child: Text(
                              example,
                              style: Theme.of(context).textTheme.bodyMedium!
                                  .copyWith(
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.onSurfaceVariant,
                                    height: 1.5,
                                  ),
                            ),
                          ),
                          // Speak example sentence
                          SpeakIconButton(
                            text: example,
                            size: 18,
                            color: Theme.of(
                              context,
                            ).colorScheme.onSurfaceVariant,
                          ),
                        ],
                      ),
                    ),
                  ),
            ],

            const SizedBox(height: 24),

            // Rate this word hint
            Center(
              child: Text(
                'vocabulary.ratingQuestion'.tr(),
                style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                  color: Theme.of(
                    context,
                  ).colorScheme.onSurfaceVariant.withValues(alpha: 0.7),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
