import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/quick_save_selection_area.dart';
import 'package:lexilingo_app/core/widgets/view_state.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_lesson.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_repository.dart';

class GrammarLessonPage extends StatefulWidget {
  const GrammarLessonPage({
    super.key,
    required this.lesson,
    required this.source,
  });

  final GrammarLessonSummary lesson;
  final GrammarRepository source;

  @override
  State<GrammarLessonPage> createState() => _GrammarLessonPageState();
}

class _GrammarLessonPageState extends State<GrammarLessonPage> {
  GrammarLesson? _lesson;
  UiText? _error;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (!_loading) setState(() => _loading = true);
    GrammarLesson? lesson;
    UiText? error;
    try {
      lesson = await widget.source.read(widget.lesson.id);
    } catch (e) {
      error = UiText.raw(userErrorText(e));
    }
    if (!mounted) return;
    setState(() {
      _lesson = lesson ?? _lesson;
      _error = error;
      _loading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final body = theme.textTheme.bodyLarge?.copyWith(height: 1.55);
    final markdown = MarkdownStyleSheet.fromTheme(theme).copyWith(
      p: body,
      listBullet: body,
      em: body?.copyWith(
        fontStyle: FontStyle.italic,
        fontWeight: FontWeight.w600,
      ),
      blockSpacing: AppSpacing.lg,
    );
    return Scaffold(
      appBar: AppBar(leading: const AppBackButton()),
      body: SafeArea(
        top: false,
        child: ViewStateBody(
          isLoading: _loading,
          hasData: _lesson != null,
          error: _error,
          onRetry: _load,
          builder: (context) => ContentWidth(
            maxWidth: ContentWidth.reading,
            child: QuickSaveSelectionArea(
              sourceType: 'grammar',
              sourceReference: widget.lesson.id,
              child: ListView(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  0,
                  AppSpacing.lg,
                  AppSpacing.xxl,
                ),
                children: [
                  Align(
                    alignment: AlignmentDirectional.centerStart,
                    child: CefrBadge(level: _lesson!.card.level),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    _lesson!.card.title,
                    style: theme.textTheme.headlineSmall?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  if (_lesson!.card.summary.isNotEmpty) ...[
                    const SizedBox(height: AppSpacing.sm),
                    Text(
                      _lesson!.card.summary,
                      style: body?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                  if (context.locale.languageCode == 'vi' &&
                      _lesson!.summaryVi.isNotEmpty) ...[
                    const SizedBox(height: AppSpacing.lg),
                    // A selection here is Vietnamese, not a word to save.
                    SelectionContainer.disabled(
                      child: AppSurface(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: MarkdownBody(
                          data: _lesson!.summaryVi,
                          softLineBreak: true,
                          styleSheet: markdown,
                        ),
                      ),
                    ),
                  ],
                  const SizedBox(height: AppSpacing.xl),
                  Padding(
                    padding: const EdgeInsets.only(bottom: AppSpacing.lg),
                    child: MarkdownBody(
                      data: _lesson!.content,
                      softLineBreak: true,
                      styleSheet: markdown,
                    ),
                  ),
                  if (_lesson!.examples.isNotEmpty)
                    AppSurface(
                      padding: const EdgeInsets.all(AppSpacing.lg),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        spacing: AppSpacing.md,
                        children: [
                          Text(
                            'grammarLibrary.examples'.tr(),
                            style: theme.textTheme.sectionTitle?.copyWith(
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                          for (final example in _lesson!.examples)
                            Text(example, style: body),
                        ],
                      ),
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
