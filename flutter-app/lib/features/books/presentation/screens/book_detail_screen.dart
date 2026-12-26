import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/content_kit.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/core/widgets/premium_gate.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';

import '../../domain/entities/book_entities.dart';
import '../providers/book_provider.dart';
import '../widgets/book_card.dart';
import 'book_quiz_screen.dart';
import 'book_reader_screen.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

/// Book detail screen: the cover on a blurred copy of itself, the actions
/// that matter (read, save, download, quiz) and the learner's progress.
///
/// Phase 5: Book Reading — skill: ui-ux-pro-max.
class BookDetailScreen extends StatefulWidget {
  final Book book;

  const BookDetailScreen({super.key, required this.book});

  @override
  State<BookDetailScreen> createState() => _BookDetailScreenState();
}

class _BookDetailScreenState extends State<BookDetailScreen> {
  /// Scroll depth at which the bar turns from clear-over-cover to solid.
  static const _collapseAt = 150.0;

  final _scrollController = ScrollController();
  final _collapsed = ValueNotifier(false);

  @override
  void initState() {
    super.initState();
    _scrollController.addListener(_onScroll);
    // BookOpenScreen restores progress before showing the detail screen.
    // Load reader settings so they're ready when we enter the reader
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = context.read<BookProvider>();
      provider.loadReaderSettings();
      provider.loadSavedBooks();
    });
  }

  @override
  void dispose() {
    _scrollController.dispose();
    _collapsed.dispose();
    super.dispose();
  }

  void _onScroll() {
    _collapsed.value = _scrollController.offset > _collapseAt;
  }

  @override
  Widget build(BuildContext context) {
    final book = widget.book;

    return Scaffold(
      body: ContentWidth(
        child: LayoutBuilder(
          builder: (context, bounds) {
            final wide =
                bounds.maxWidth >= 880 &&
                MediaQuery.textScalerOf(context).scale(1) <= 1.35;
            return Stack(
              children: [
                SingleChildScrollView(
                  controller: _scrollController,
                  child: _body(context, book, wide),
                ),
                Consumer<BookProvider>(
                  builder: (context, provider, _) {
                    final saved = provider.isBookSaved(book.id);
                    return ValueListenableBuilder<bool>(
                      valueListenable: _collapsed,
                      builder: (_, collapsed, _) => ContentTopBar(
                        title: wide ? 'books.library'.tr() : book.title,
                        collapsed: wide || collapsed,
                        onArtwork: book.coverUrl.trim().isNotEmpty,
                        actionsBuilder: (iconColor) => [
                          IconButton(
                            onPressed: () => provider.toggleSaveBook(book),
                            tooltip: saved
                                ? 'books.unsaveBook'.tr()
                                : 'books.saveBook'.tr(),
                            style: IconButton.styleFrom(
                              minimumSize: const Size.square(48),
                            ),
                            icon: Icon(
                              saved
                                  ? PhosphorIconsFill.heart
                                  : PhosphorIconsBold.heart,
                              color: saved
                                  ? Theme.of(context).colorScheme.primary
                                  : iconColor,
                            ),
                          ),
                        ],
                      ),
                    );
                  },
                ),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _body(BuildContext context, Book book, bool wide) {
    final header = _Header(book: book, wide: wide);
    final details = Consumer<BookProvider>(
      builder: (context, provider, _) {
        final progress = provider.currentProgress;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (progress != null &&
                progress.totalPages > 0 &&
                progress.bookId == book.id) ...[
              _ProgressCard(progress: progress),
              const SizedBox(height: AppSpacing.lg),
            ],
            _Actions(book: book, provider: provider),
            if (book.description.trim().isNotEmpty) ...[
              const SizedBox(height: AppSpacing.xl),
              Text(
                'books.about'.tr(),
                style: Theme.of(
                  context,
                ).textTheme.sectionTitle?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: AppSpacing.sm),
              Text(
                book.description,
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  height: 1.65,
                  color: contentMuted(context),
                ),
              ),
            ],
          ],
        );
      },
    );
    return SafeArea(
      top: false,
      child: wide
          ? Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(flex: 4, child: header),
                Expanded(
                  flex: 6,
                  child: Padding(
                    padding: EdgeInsets.fromLTRB(
                      36,
                      MediaQuery.paddingOf(context).top + 72,
                      36,
                      40,
                    ),
                    child: details,
                  ),
                ),
              ],
            )
          : Column(
              children: [
                header,
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 20, 20, 40),
                  child: details,
                ),
              ],
            ),
    );
  }
}

class _Header extends StatelessWidget {
  final Book book;

  final bool wide;
  const _Header({required this.book, required this.wide});

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final hasCover = book.coverUrl.trim().isNotEmpty;
    final muted = hasCover ? const Color(0xE6FFFFFF) : colors.onSurfaceVariant;
    final top = MediaQuery.paddingOf(context).top + 56;
    final stats = [
      if (book.chapterCount > 0)
        (
          PhosphorIconsBold.listNumbers,
          'books.chapterCountShort'.tr(
            namedArgs: {'count': '${book.chapterCount}'},
          ),
        ),
      if (book.wordCount > 0)
        (
          PhosphorIconsBold.textAa,
          book.wordCount < 1000
              ? 'vocabulary.wordCount'.tr(
                  namedArgs: {'count': '${book.wordCount}'},
                )
              : 'books.wordCountK'.tr(
                  namedArgs: {
                    'count': (book.wordCount / 1000).toStringAsFixed(0),
                  },
                ),
        ),
      (PhosphorIconsBold.translate, book.language.toUpperCase()),
    ];

    return LayoutBuilder(
      builder: (context, bounds) {
        final compact =
            !wide &&
            bounds.maxWidth >= 350 &&
            MediaQuery.textScalerOf(context).scale(1) <= 1.25;
        // Keep at least 170 px for the title beside the cover and its gutter.
        final width = wide
            ? 200.0
            : compact
            ? (bounds.maxWidth - 230).clamp(120.0, 150.0)
            : 150.0;
        final cover = ExcludeSemantics(
          child: !hasCover
              ? Icon(
                  PhosphorIconsBold.bookOpenText,
                  color: colors.primary,
                  size: width * .58,
                )
              : BookCover(book: book, width: width, height: width * 1.5),
        );
        final align = compact ? TextAlign.start : TextAlign.center;
        final info = Column(
          crossAxisAlignment: compact
              ? CrossAxisAlignment.start
              : CrossAxisAlignment.center,
          children: [
            if (!hasCover) ...[
              CefrBadge(
                level: book.cefrLevel,
                size: CefrBadgeSize.large,
                onColored: true,
              ),
              const SizedBox(height: 10),
            ],
            Text(
              book.title,
              textAlign: align,
              style: contentDisplay(
                context,
                size: wide ? 28 : 22,
                color: hasCover ? AppColors.onGradient : colors.onSurface,
              ),
            ),
            if (book.author.isNotEmpty) ...[
              const SizedBox(height: 6),
              Text(
                book.author,
                textAlign: align,
                style: Theme.of(
                  context,
                ).textTheme.bodyMedium?.copyWith(color: muted),
              ),
            ],
            if (book.subject.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(
                book.subject,
                textAlign: align,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(
                  context,
                ).textTheme.bodySmall?.copyWith(color: muted),
              ),
            ],
          ],
        );
        return ClipRRect(
          borderRadius: BorderRadius.vertical(
            bottom: Radius.circular(wide ? 32 : 24),
          ),
          child: Stack(
            children: [
              Positioned.fill(
                child: !hasCover
                    ? ColoredBox(color: colors.surface)
                    : ContentBackdrop(url: book.coverUrl),
              ),
              Padding(
                padding: EdgeInsets.fromLTRB(
                  20,
                  top + (wide ? 30 : 8),
                  20,
                  wide ? 32 : 22,
                ),
                child: SizedBox(
                  width: double.infinity,
                  child: Column(
                    children: [
                      if (compact)
                        Row(
                          children: [
                            cover,
                            const SizedBox(width: 18),
                            Expanded(child: info),
                          ],
                        )
                      else ...[
                        cover,
                        const SizedBox(height: 20),
                        info,
                      ],
                      const SizedBox(height: 20),
                      Wrap(
                        alignment: WrapAlignment.center,
                        spacing: 16,
                        runSpacing: 10,
                        children: [
                          for (final (icon, label) in stats)
                            Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(icon, size: 16, color: muted),
                                const SizedBox(width: 5),
                                Flexible(
                                  child: Text(
                                    label,
                                    style: Theme.of(context).textTheme.bodySmall
                                        ?.copyWith(color: muted),
                                  ),
                                ),
                              ],
                            ),
                        ],
                      ),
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

//  Actions
// ──────────────────────────────────────

class _Actions extends StatelessWidget {
  final Book book;
  final BookProvider provider;

  const _Actions({required this.book, required this.provider});

  @override
  Widget build(BuildContext context) {
    final progress = provider.currentProgress;
    final started =
        progress != null &&
        progress.bookId == book.id &&
        (progress.currentPage > 0 || (progress.textOffset ?? 0) > 0);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilledButton.icon(
          icon: const Icon(PhosphorIconsBold.bookOpenText),
          label: Text((started ? 'books.continueCta' : 'books.startCta').tr()),
          style: FilledButton.styleFrom(
            minimumSize: const Size.fromHeight(52),
            textStyle: Theme.of(
              context,
            ).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.w700),
            shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
          ),
          onPressed: () => Navigator.push(
            context,
            MaterialPageRoute(builder: (_) => BookReaderScreen(book: book)),
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        _downloadButton(context),
        const SizedBox(height: AppSpacing.md),
        _quizButton(context),
      ],
    );
  }

  Widget _quizButton(BuildContext context) {
    final access = provider.quizAccess;
    final section = access.section;
    final locked = access.kind == QuizAccessKind.locked;
    final button = OutlinedButton.icon(
      icon: const Icon(PhosphorIconsBold.exam),
      label: Text(
        (access.kind == QuizAccessKind.review
                ? 'books.reviewSection'
                : 'books.sectionQuiz')
            .tr(namedArgs: {'section': '${section ?? 1}'}),
      ),
      style: _outlined(context),
      onPressed: locked
          ? null
          : () => Navigator.push(
              context,
              MaterialPageRoute(
                builder: (_) => BookQuizScreen(section: section!),
              ),
            ),
    );
    if (!locked) return button;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        button,
        const SizedBox(height: AppSpacing.sm),
        Text(
          'books.quizLockedHint'.tr(),
          textAlign: TextAlign.center,
          style: Theme.of(
            context,
          ).textTheme.bodySmall?.copyWith(color: contentMuted(context)),
        ),
      ],
    );
  }

  ButtonStyle _outlined(BuildContext context) => OutlinedButton.styleFrom(
    minimumSize: const Size.fromHeight(52),
    textStyle: Theme.of(
      context,
    ).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
    side: BorderSide(color: Theme.of(context).colorScheme.outline),
    shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
  );

  /// Offline download is a premium perk. An already-downloaded book stays
  /// readable for everyone regardless — only *new* downloads are gated, so
  /// nobody loses access to something they already have on disk.
  Widget _downloadButton(BuildContext context) {
    final isDownloaded = provider.downloadedPath != null;
    final button = OutlinedButton.icon(
      icon: provider.isDownloading
          ? const SizedBox.square(
              dimension: 18,
              child: LottieLoadingWidget.tiny(),
            )
          : Icon(
              isDownloaded
                  ? PhosphorIconsFill.checkCircle
                  : PhosphorIconsBold.downloadSimple,
            ),
      label: Text(
        provider.isDownloading
            ? 'books.downloading'.tr()
            : isDownloaded
            ? 'books.downloaded'.tr()
            : 'books.download'.tr(),
      ),
      style: _outlined(context),
      onPressed: provider.isDownloading || isDownloaded
          ? null
          : provider.downloadBook,
    );
    return isDownloaded
        ? button
        : PremiumGate(borderRadius: AppRadius.mdAll, child: button);
  }
}

// ──────────────────────────────────────
//  Reading progress
// ──────────────────────────────────────

class _ProgressCard extends StatelessWidget {
  final UserBook progress;

  const _ProgressCard({required this.progress});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final page = (progress.currentPage + 1).clamp(1, progress.totalPages);
    final ratio = progress.readingProgress.isFinite
        ? progress.readingProgress.clamp(0.0, 1.0)
        : 0.0;
    final percent = (ratio * 100).round();

    return DecoratedBox(
      decoration: BoxDecoration(
        color: scheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: scheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.auto_stories_rounded,
                  size: 24,
                  color: Theme.of(context).colorScheme.primary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'books.readingProgress'.tr(),
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                Text(
                  '$percent%',
                  style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: scheme.primary,
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            ClipRRect(
              borderRadius: BorderRadius.circular(3),
              child: LinearProgressIndicator(
                value: ratio,
                semanticsLabel: 'books.readingProgress'.tr(),
                minHeight: 9,
                color: scheme.primary,
                backgroundColor: scheme.onSurface.withValues(alpha: 0.12),
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              'books.pageProgress'.tr(
                namedArgs: {
                  'current': '$page',
                  'total': '${progress.totalPages}',
                },
              ),
              style: Theme.of(
                context,
              ).textTheme.bodySmall?.copyWith(color: contentMuted(context)),
            ),
          ],
        ),
      ),
    );
  }
}
