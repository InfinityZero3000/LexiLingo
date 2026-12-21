import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:provider/provider.dart';

import '../../../../core/di/service_locator.dart';
import '../../../../core/services/known_words_service.dart';
import '../../../../core/services/dictionary_service.dart';
import '../../../../core/services/quick_save_vocabulary_service.dart';
import '../../../../core/theme/app_theme.dart';
import '../../domain/entities/book_entities.dart';
import '../providers/book_provider.dart';
import '../widgets/bookmark_button.dart';
import '../widgets/reader_controls.dart';
import 'book_quiz_screen.dart';
import 'package:lexilingo_app/core/services/content_time_tracker.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import '../layout/book_inline_text.dart';
import '../layout/book_page_view.dart';
import '../layout/book_paginator.dart';
import '../layout/reader_typography.dart';

/// The paginator already knows the exact extent of every chunk. Supplying
/// that total prevents Flutter from estimating the end from the visible
/// children (which makes a seek to the last chapter land short).
class _BookChunkDelegate extends SliverChildBuilderDelegate {
  _BookChunkDelegate(
    super.builder, {
    required int count,
    required this.totalExtent,
  }) : super(childCount: count, addAutomaticKeepAlives: false);

  final double totalExtent;

  @override
  double estimateMaxScrollOffset(
    int firstIndex,
    int lastIndex,
    double leadingScrollOffset,
    double trailingScrollOffset,
  ) => totalExtent;
}

/// Continuous vertical book reader with font controls, theme, bookmarks, and XP.
///
/// Phase 5: Book Reading — skill: ui-ux-pro-max, srs-sm2-algorithm.
class BookReaderScreen extends StatefulWidget {
  final Book book;

  const BookReaderScreen({super.key, required this.book});

  @override
  State<BookReaderScreen> createState() => _BookReaderScreenState();
}

class _BookReaderScreenState extends State<BookReaderScreen>
    with WidgetsBindingObserver {
  ScrollController _scrollController = ScrollController(
    keepScrollOffset: false,
  );
  // Prefix sums of actual chunk heights. A binary search maps scroll pixels
  // to content without building off-screen paragraphs.
  List<double> _scrollStarts = const [];
  bool _scrollDirty = false;
  bool _jumping = false;
  BookProvider? _provider;

  /// The book cut into screens. Progress, bookmarks and quiz sections still
  /// count the provider's fixed-size pages; a screen maps to one by where it
  /// starts in the text.
  List<BookScreenPage> _screens = const [];
  BookLayoutSpec? _spec;
  Object? _layoutKey;
  int _layoutToken = 0;
  int _layoutVersion = 0;
  int _screen = 0;
  // Keep the original source position through reflow; only explicit scrolling
  // or seeking changes it, so repeated resizing cannot walk backwards.
  int? _readingAnchor;
  List<BookBlock>? _blocks;
  String? _blocksFor;

  /// Time with the book open is practice, credited in idempotent chunks and
  /// only while the learner is actually scrolling or interacting.
  late final ContentTimeTracker _readingTime;

  bool _showControls = true;
  final _dragScreen = ValueNotifier<int?>(null);
  List<({int start, String title})> _chapters = const [];
  final Set<int> _dismissedQuizSections = {};

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _readingTime = ContentTimeTracker(
      source: 'book',
      sourceIdPrefix: 'read:${widget.book.id}',
      sourceDetail: 'reading_time',
    )..start();
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      final provider = _provider = context.read<BookProvider>();
      await provider.loadBookText();
      if (!mounted) return;
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _readingTime.stop();
    _dragScreen.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  /// The screen that shows [offset]: the last one that begins at or before it.
  int _screenAt(int offset) {
    var lo = 0;
    var hi = _screens.length - 1;
    while (lo < hi) {
      final mid = (lo + hi + 1) ~/ 2;
      if (_screens[mid].sourceStart <= offset) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    return lo;
  }

  /// The stretch of book text screen [i] covers.
  (int, int) _range(BookProvider provider, int i) => (
    _screens[i].sourceStart,
    i + 1 < _screens.length
        ? _screens[i + 1].sourceStart
        : (provider.bookText?.length ?? _screens[i].sourceStart + 1),
  );

  String _snippet(BookProvider provider, int offset) {
    final text = provider.bookText;
    if (text == null || offset >= text.length) return '';
    final raw = text.substring(offset, (offset + 140).clamp(0, text.length));
    final line = BookInlineText.plain(
      raw.replaceAll(RegExp(r'\s+'), ' '),
    ).trim();
    return line.length > 72 ? '${line.substring(0, 72).trimRight()}…' : line;
  }

  /// Reading time left at the pace of someone reading a second language.
  String _timeLeft(BookProvider provider, int offset) {
    final length = provider.bookText?.length ?? 0;
    final words = (length - offset) / 6;
    final minutes = (words / 170).ceil();
    return minutes <= 1
        ? 'bookReader.underAMinute'.tr()
        : 'bookReader.minutesLeft'.tr(namedArgs: {'minutes': '$minutes'});
  }

  int _screenAtPixels(double pixels) {
    var lo = 0;
    var hi = _screens.length - 1;
    while (lo < hi) {
      final mid = (lo + hi + 1) ~/ 2;
      if (_scrollStarts[mid] <= pixels + 0.01) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    return lo;
  }

  // Source offsets stay independent of the chosen font size and viewport.
  // Within a measured chunk, interpolate so stopping halfway through it
  // resumes at approximately the same line, not the chunk's beginning.
  int _offsetAtPixels(BookProvider provider, double pixels) {
    final screen = _screenAtPixels(pixels);
    final (start, end) = _range(provider, screen);
    final extent = _scrollStarts[screen + 1] - _scrollStarts[screen];
    if (extent <= 0 || end <= start) return start;
    final fraction = ((pixels - _scrollStarts[screen]) / extent).clamp(
      0.0,
      1.0,
    );
    return (start + (end - start) * fraction).floor().clamp(start, end - 1);
  }

  double _pixelsAtOffset(BookProvider provider, int offset) {
    final screen = _screenAt(offset);
    final (start, end) = _range(provider, screen);
    if (end <= start) return _scrollStarts[screen];
    final fraction = ((offset - start) / (end - start)).clamp(0.0, 1.0);
    return _scrollStarts[screen] +
        (_scrollStarts[screen + 1] - _scrollStarts[screen]) * fraction;
  }

  void _jumpToOffset(int offset) {
    if (_screens.isEmpty || !_scrollController.hasClients) return;
    final provider = context.read<BookProvider>();
    final position = _scrollController.position;
    final requested = _pixelsAtOffset(provider, offset);
    final destination = requested.clamp(0.0, position.maxScrollExtent);
    _jumping = true;
    try {
      _scrollController.jumpTo(destination);
    } finally {
      _jumping = false;
    }
    _recordScroll(provider);
    if ((requested - destination).abs() < 0.01) {
      _readingAnchor = offset;
    }
    _persistPosition();
    if (mounted) setState(() {});
  }

  void _recordScroll(BookProvider provider) {
    if (_screens.isEmpty || !_scrollController.hasClients) return;
    final pixels = _scrollController.position.pixels;
    final screen = _screenAtPixels(pixels);
    _readingAnchor = _offsetAtPixels(provider, pixels);
    _scrollDirty = true;
    _readingTime.markActive();
    if (_screen != screen && mounted) setState(() => _screen = screen);
  }

  bool _onScroll(ScrollNotification notification) {
    if (notification.depth != 0 || _jumping) return false;
    if (notification is ScrollUpdateNotification &&
        notification.scrollDelta != null &&
        notification.scrollDelta != 0) {
      _recordScroll(context.read<BookProvider>());
    } else if (notification is ScrollEndNotification && _scrollDirty) {
      _persistPosition();
      if (mounted) setState(() {});
    }
    return false;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) _persistPosition();
  }

  void _persistPosition() {
    final provider = _provider;
    if (!_scrollDirty ||
        provider == null ||
        provider.currentBook?.id != widget.book.id ||
        !_scrollController.hasClients ||
        _screens.isEmpty) {
      return;
    }
    _scrollDirty = false;
    final position = _scrollController.position;
    final anchor = _readingAnchor ?? _screens[_screen].sourceStart;
    final reached = _offsetAtPixels(
      provider,
      position.pixels + position.viewportDimension,
    );
    provider.goToPosition(anchor, reached: reached, resumeAtOffset: true);
  }

  Future<void> _layOut(
    BookProvider provider,
    ReaderSettings settings,
    Color textColor,
    Size size,
    EdgeInsets margins,
    TextScaler scaler,
  ) async {
    final text = provider.bookText;
    if (text == null || provider.pageStarts.isEmpty) return;
    final token = ++_layoutToken;
    final width = size.width - margins.horizontal;
    final height = size.height - margins.vertical;
    if (width < 120 || height < 160) return;

    final typography = await ReaderTypography.resolve(
      fontSize: settings.fontSize,
      lineSpacing: settings.lineSpacing,
      color: textColor,
    );
    if (!mounted || token != _layoutToken) return;
    final spec = BookLayoutSpec(
      width: width,
      height: height,
      body: typography.body,
      heading: typography.heading,
      textScaler: scaler,
    );

    if (_blocksFor != text) {
      _blocks = BookPaginator.parse(text);
      _chapters = BookPaginator.chapters(_blocks!);
      _blocksFor = text;
    }
    final screens = await BookPaginator.paginate(
      _blocks!,
      spec,
      isCancelled: () => !mounted || token != _layoutToken,
    );
    if (!mounted || token != _layoutToken || screens.isEmpty) return;
    // Read after layout: the learner may have scrolled while it ran.
    final anchor = _readingAnchor ??= provider.currentOffset ?? 0;
    if (_scrollDirty) _persistPosition();
    final old = _scrollController;
    final previous = _screens;
    _screens = screens;
    final starts = <double>[0];
    for (final screen in screens) {
      final height = screen.items.fold<double>(
        0,
        (sum, item) => sum + item.topGap + item.height,
      );
      starts.add(starts.last + height);
    }
    _scrollStarts = starts;
    _screen = _screenAt(anchor);
    setState(() {
      _spec = spec;
      _layoutVersion++;
      _dragScreen.value = null;
      _scrollController = ScrollController(
        initialScrollOffset: _pixelsAtOffset(provider, anchor),
        keepScrollOffset: false,
      );
    });
    if (previous.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) => old.dispose());
    } else {
      old.dispose();
    }
  }

  void _toggleControls() {
    _readingTime.markActive();
    setState(() => _showControls = !_showControls);
  }

  void _showReaderControls() {
    final provider = context.read<BookProvider>();
    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      builder: (_) => StatefulBuilder(
        builder: (context, setModalState) => ReaderControls(
          settings: provider.readerSettings,
          onChanged: (updated) {
            setModalState(() {});
            provider.updateReaderSettings(updated);
          },
        ),
      ),
    );
  }

  void _showBookmarksPanel() {
    final provider = context.read<BookProvider>();
    showModalBottomSheet(
      context: context,
      backgroundColor: Theme.of(context).brightness == Brightness.dark
          ? AppColors.readingNight
          : AppColors.onGradient,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (_) => ListenableBuilder(
        listenable: provider,
        builder: (context, _) {
          final marks = [...provider.bookmarks]
            ..sort(
              (a, b) => provider
                  .bookmarkOffset(a)
                  .compareTo(provider.bookmarkOffset(b)),
            );
          if (marks.isEmpty) {
            return Padding(
              padding: const EdgeInsets.all(AppSpacing.xxl),
              child: Center(
                child: Text(
                  'bookReader.noBookmarksYet'.tr(),
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    color: Theme.of(context).colorScheme.outline,
                  ),
                ),
              ),
            );
          }
          return ListView(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.lg,
              AppSpacing.lg,
              AppSpacing.lg,
              AppSpacing.xxl,
            ),
            children: [
              Text(
                'bookReader.bookmarks'.tr(),
                style: Theme.of(
                  context,
                ).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: AppSpacing.md),
              for (final b in marks)
                ListTile(
                  leading: Icon(
                    Icons.bookmark_rounded,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                  title: Text(
                    'bookReader.bookmarkPage'.tr(
                      namedArgs: {
                        'page': _screens.isEmpty
                            ? '${b.page + 1}'
                            : '${_screenAt(provider.bookmarkOffset(b)) + 1}',
                      },
                    ),
                  ),
                  subtitle: Text(
                    b.note.isNotEmpty
                        ? b.note
                        : _snippet(provider, provider.bookmarkOffset(b)),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  trailing: IconButton(
                    tooltip: 'books.removeBookmark'.tr(),
                    style: IconButton.styleFrom(
                      minimumSize: const Size.square(kMinTapTarget),
                    ),
                    icon: Icon(
                      Icons.delete_outline_rounded,
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
                    onPressed: () => provider.removeBookmark(b),
                  ),
                  onTap: () {
                    Navigator.pop(context);
                    _jumpToOffset(provider.bookmarkOffset(b));
                  },
                ),
            ],
          );
        },
      ),
    );
  }

  void _showWordDefinition(String word) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final sheetBg = isDark
        ? AppColors.surfaceDarkElevated
        : AppColors.onGradient;
    final textColor = isDark
        ? AppColors.onGradient
        : Theme.of(context).colorScheme.onSurface;
    final subtextColor = isDark
        ? Colors.white54
        : Theme.of(context).colorScheme.onSurfaceVariant;

    showModalBottomSheet(
      context: context,
      backgroundColor: sheetBg,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (_) => _DictionarySheet(
        word: word,
        sourceReference: widget.book.id,
        sheetBg: sheetBg,
        textColor: textColor,
        subtextColor: subtextColor,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Consumer<BookProvider>(
      builder: (context, provider, _) {
        final settings = provider.readerSettings;
        final bgColor = _readerBg(settings.theme);
        final textColor = _readerText(settings.theme);

        return AnnotatedRegion<SystemUiOverlayStyle>(
          value: settings.theme == ReaderTheme.dark
              ? SystemUiOverlayStyle.light
              : SystemUiOverlayStyle.dark,
          child: PopScope(
            onPopInvokedWithResult: (didPop, _) {
              if (didPop) _persistPosition();
            },
            child: Scaffold(
              backgroundColor: bgColor,
              body: SafeArea(
                top: false,
                bottom: false,
                child: LayoutBuilder(
                  builder: (context, area) {
                    final wide =
                        area.maxWidth >= 960 &&
                        area.maxHeight >= 540 &&
                        MediaQuery.textScalerOf(context).scale(16) <= 22;
                    return Center(
                      child: ConstrainedBox(
                        constraints: BoxConstraints(
                          maxWidth: wide ? 1100 : ContentWidth.reading,
                        ),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            SizedBox(
                              width: wide ? 310 : 0,
                              child:
                                  wide &&
                                      _screens.isNotEmpty &&
                                      provider.pages.isNotEmpty
                                  ? _readingGuide(provider, textColor)
                                  : null,
                            ),
                            Expanded(
                              child: _readingPage(
                                provider,
                                settings,
                                textColor,
                              ),
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _readingGuide(BookProvider provider, Color ink) {
    final marks = [...provider.bookmarks]
      ..sort(
        (a, b) =>
            provider.bookmarkOffset(a).compareTo(provider.bookmarkOffset(b)),
      );
    final muted = ink.withValues(alpha: .72);
    final active = _chapters.lastIndexWhere(
      (chapter) =>
          chapter.start <= (_readingAnchor ?? _screens[_screen].sourceStart),
    );
    final type = Theme.of(context).textTheme;
    Widget entry(
      int offset,
      String title, {
      required bool selected,
      required IconData icon,
    }) {
      final target = _screenAt(offset);
      return ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 12),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        selected: selected,
        selectedTileColor: ink.withValues(alpha: .09),
        leading: Icon(icon, size: 19, color: selected ? ink : muted),
        minLeadingWidth: 20,
        title: Text(
          title,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: type.bodyMedium?.copyWith(
            color: ink,
            fontWeight: selected ? FontWeight.bold : FontWeight.w500,
          ),
        ),
        trailing: Text(
          '${target + 1}',
          style: type.labelMedium?.copyWith(color: muted),
        ),
        onTap: () {
          _jumpToOffset(offset);
        },
      );
    }

    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 0, 16),
        child: Material(
          color: ink.withValues(alpha: .045),
          borderRadius: BorderRadius.circular(24),
          clipBehavior: Clip.antiAlias,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Row(
                children: [
                  Icon(
                    Icons.menu_book_rounded,
                    size: 34,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          widget.book.title,
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: type.titleMedium?.copyWith(
                            fontWeight: FontWeight.w800,
                            color: ink,
                          ),
                        ),
                        if (widget.book.author.isNotEmpty)
                          Text(
                            widget.book.author,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: type.bodySmall?.copyWith(color: muted),
                          ),
                      ],
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 20),
              LinearProgressIndicator(
                value: (_screen + 1) / _screens.length,
                borderRadius: BorderRadius.circular(8),
                minHeight: 6,
                backgroundColor: ink.withValues(alpha: .1),
              ),
              const SizedBox(height: 10),
              Text(
                'bookReader.page'.tr(
                  namedArgs: {
                    'current': '${_screen + 1}',
                    'total': '${_screens.length}',
                  },
                ),
                style: type.labelLarge?.copyWith(color: ink),
              ),
              Divider(height: 32, color: ink.withValues(alpha: .12)),
              Text(
                'bookReader.bookmarks'.tr(),
                style: type.titleSmall?.copyWith(
                  color: ink,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 10),
              if (marks.isEmpty)
                Text(
                  'bookReader.noBookmarksYet'.tr(),
                  style: type.bodySmall?.copyWith(color: muted, height: 1.5),
                ),
              for (final b in marks)
                entry(
                  provider.bookmarkOffset(b),
                  b.note.isEmpty
                      ? _snippet(provider, provider.bookmarkOffset(b))
                      : b.note,
                  selected: _screenAt(provider.bookmarkOffset(b)) == _screen,
                  icon: Icons.bookmark_rounded,
                ),
              if (_chapters.isNotEmpty) ...[
                Divider(height: 32, color: ink.withValues(alpha: .12)),
                Text(
                  'books.chapterCountShort'.tr(
                    namedArgs: {'count': '${_chapters.length}'},
                  ),
                  style: type.titleSmall?.copyWith(
                    color: ink,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 8),
                for (final (i, c) in _chapters.indexed)
                  entry(
                    c.start,
                    c.title,
                    selected: i == active,
                    icon: i == active
                        ? Icons.menu_book_rounded
                        : Icons.subject_rounded,
                  ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _readingPage(
    BookProvider provider,
    ReaderSettings settings,
    Color textColor,
  ) {
    return Stack(
      children: [
        // ── Content ────────────────────────────────────
        if (provider.isLoadingText)
          Center(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                const LottieLoadingWidget.medium(),
                const SizedBox(height: AppSpacing.lg),
                Text(
                  'bookReader.loadingBook'.tr(),
                  style: TextStyle(color: textColor.withValues(alpha: 0.6)),
                ),
              ],
            ),
          )
        else if (provider.textError != null)
          Center(
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.xxl),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Icon(
                    Icons.error_outline_rounded,
                    size: 48,
                    color: textColor.withValues(alpha: 0.6),
                  ),
                  const SizedBox(height: AppSpacing.md),
                  Text(
                    'bookReader.couldNotLoad'.tr() +
                        (provider.textError != null
                            ? '\n${provider.textError}'
                            : ''),
                    textAlign: TextAlign.center,
                    style: TextStyle(color: textColor.withValues(alpha: 0.7)),
                  ),
                  const SizedBox(height: AppSpacing.lg),
                  FilledButton(
                    onPressed: () => provider.loadBookText(),
                    child: Text('bookReader.retry'.tr()),
                  ),
                ],
              ),
            ),
          )
        else if (provider.pages.isNotEmpty)
          LayoutBuilder(
            builder: (context, constraints) {
              final media = MediaQuery.of(context);
              final sideMargin = constraints.maxWidth > 560 ? 40.0 : 24.0;
              final margins = EdgeInsets.fromLTRB(
                sideMargin,
                media.padding.top + 60,
                sideMargin,
                media.padding.bottom + _footerHeight(media.textScaler),
              );
              final size = constraints.biggest;
              if (size.width - margins.horizontal < 120 ||
                  size.height - margins.vertical < 160) {
                _layoutKey = null;
                _layoutToken++;
                return Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Text(
                      'bookReader.screenTooSmall'.tr(),
                      textAlign: TextAlign.center,
                      style: TextStyle(color: textColor.withValues(alpha: 0.7)),
                    ),
                  ),
                );
              }
              final key = (
                size,
                settings.fontSize,
                settings.lineSpacing,
                media.textScaler,
                provider.bookText,
                margins,
              );
              if (_layoutKey != key) {
                _layoutKey = key;
                final scaler = media.textScaler;
                WidgetsBinding.instance.addPostFrameCallback((_) {
                  if (!mounted) return;
                  if (_layoutKey != key) return;
                  _layOut(provider, settings, textColor, size, margins, scaler);
                });
              }
              final spec = _spec?.withColor(textColor);
              if (spec == null || _screens.isEmpty) {
                return Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      const LottieLoadingWidget.medium(),
                      const SizedBox(height: AppSpacing.lg),
                      Text(
                        'bookReader.loadingBook'.tr(),
                        style: TextStyle(
                          color: textColor.withValues(alpha: 0.6),
                        ),
                      ),
                    ],
                  ),
                );
              }
              return Padding(
                padding: EdgeInsets.only(
                  top: margins.top,
                  bottom: margins.bottom,
                ),
                child: GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  onTap: _toggleControls,
                  child: NotificationListener<ScrollNotification>(
                    onNotification: _onScroll,
                    child: ListView.custom(
                      key: ValueKey(_layoutVersion),
                      controller: _scrollController,
                      primary: false,
                      scrollDirection: Axis.vertical,
                      // Let the last chunk reach the top, so slider/bookmark
                      // jumps are not silently clamped to the previous chunk.
                      padding: EdgeInsets.fromLTRB(
                        margins.left,
                        0,
                        margins.right,
                        _screens.length > 1
                            ? (spec.height -
                                      (_scrollStarts.last -
                                          _scrollStarts[_screens.length - 1]))
                                  .clamp(0.0, spec.height)
                            : 0,
                      ),
                      semanticChildCount: _screens.length,
                      itemExtentBuilder: (index, _) => index < _screens.length
                          ? _scrollStarts[index + 1] - _scrollStarts[index]
                          : null,
                      childrenDelegate: _BookChunkDelegate(
                        (context, index) => ClipRect(
                          child: OverflowBox(
                            alignment: Alignment.topCenter,
                            minWidth: spec.width,
                            maxWidth: spec.width,
                            child: BookPageView(
                              page: _screens[index],
                              spec: spec,
                              onLookup: _showWordDefinition,
                            ),
                          ),
                        ),
                        count: _screens.length,
                        totalExtent: _scrollStarts.last,
                      ),
                    ),
                  ),
                ),
              );
            },
          ),

        // ── Top bar (show/hide on tap) ──────────────────
        AnimatedPositioned(
          duration: const Duration(milliseconds: 200),
          top: _showControls ? 0 : -(MediaQuery.of(context).padding.top + 60),
          left: 0,
          right: 0,
          child: _buildTopBar(context, provider, settings, textColor),
        ),

        // ── Section quiz offer ─────────────────────────
        if (_quizOffer(provider) case final section?)
          AnimatedPositioned(
            duration: const Duration(milliseconds: 200),
            curve: Curves.easeOut,
            left: AppSpacing.lg,
            right: AppSpacing.lg,
            bottom:
                MediaQuery.of(context).padding.bottom +
                (_showControls
                    ? _footerHeight(MediaQuery.textScalerOf(context))
                    : AppSpacing.lg),
            child: _SectionQuizBanner(
              section: section,
              onStart: () {
                _readingTime.markActive();
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => BookQuizScreen(section: section),
                  ),
                );
              },
              onDismiss: () =>
                  setState(() => _dismissedQuizSections.add(section)),
            ),
          ),

        // ── Bottom bar ─────────────────────────────────
        AnimatedPositioned(
          duration: const Duration(milliseconds: 200),
          bottom: _showControls
              ? 0
              : -(MediaQuery.paddingOf(context).bottom +
                    _footerHeight(MediaQuery.textScalerOf(context)) +
                    100),
          left: 0,
          right: 0,
          child: ValueListenableBuilder<int?>(
            valueListenable: _dragScreen,
            builder: (context, preview, _) => _buildBottomBar(
              context,
              provider,
              settings,
              preview,
              textColor,
            ),
          ),
        ),
      ],
    );
  }

  /// The section whose quiz was just unlocked by reaching this page, if the
  /// learner has not finished or dismissed it.
  int? _quizOffer(BookProvider provider) {
    if (provider.isLoadingText || provider.pages.isEmpty) return null;
    final access = provider.quizAccess;
    final section = access.section;
    if (access.kind != QuizAccessKind.take || section == null) return null;
    if (_dismissedQuizSections.contains(section)) return null;
    final unlock = QuizSections.unlockPage(section, provider.totalPages);
    var first = provider.currentPage;
    var last = first;
    if (_screens.isNotEmpty) {
      final start = _readingAnchor ?? _screens[_screen].sourceStart;
      first = provider.pageIndexAt(start);
      if (_scrollController.hasClients) {
        final position = _scrollController.position;
        last = provider.pageIndexAt(
          _offsetAtPixels(
            provider,
            position.pixels + position.viewportDimension,
          ),
        );
      } else {
        last = first;
      }
    }
    return last >= unlock && first <= unlock + 1 ? section : null;
  }

  Widget _buildTopBar(
    BuildContext context,
    BookProvider provider,
    ReaderSettings settings,
    Color textColor,
  ) {
    return Container(
      padding: EdgeInsets.fromLTRB(
        4,
        MediaQuery.of(context).padding.top + 4,
        4,
        4,
      ),
      decoration: BoxDecoration(color: _readerBg(settings.theme)),
      child: Row(
        children: [
          AppBackButton(
            icon: Icons.arrow_back_rounded,
            color: textColor,
            onPressed: () {
              _persistPosition();
              Navigator.pop(context);
            },
          ),
          Expanded(
            child: Text(
              widget.book.title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                fontWeight: FontWeight.w600,
                color: textColor,
              ),
            ),
          ),
          BookmarkButton(
            isBookmarked:
                _screens.isNotEmpty &&
                provider.isBookmarkedBetween(
                  _range(provider, _screen).$1,
                  _range(provider, _screen).$2,
                ),
            onToggle: () {
              if (_screens.isEmpty) return;
              final (start, end) = _range(provider, _screen);
              provider.toggleBookmarkAt(start, end, offset: _readingAnchor);
            },
          ),
          IconButton(
            icon: Icon(Icons.bookmarks_rounded, color: textColor),
            onPressed: _showBookmarksPanel,
            tooltip: 'bookReader.allBookmarks'.tr(),
          ),
          IconButton(
            icon: Icon(Icons.text_format_rounded, color: textColor),
            onPressed: _showReaderControls,
            tooltip: 'bookReader.readerSettings'.tr(),
          ),
        ],
      ),
    );
  }

  bool get _shortWindow =>
      MediaQuery.sizeOf(context).height -
          MediaQuery.paddingOf(context).vertical <
      370;
  // Padding, slider and the progress labels.
  double _footerHeight(TextScaler scaler) => _shortWindow
      ? 66
      : 56 + (scaler.scale(14) * 3.2).clamp(48.0, double.infinity);

  Widget _buildBottomBar(
    BuildContext context,
    BookProvider provider,
    ReaderSettings settings,
    int? preview,
    Color textColor,
  ) {
    final totalPages = _screens.length;
    final shown = (preview ?? _screen).clamp(
      0,
      totalPages == 0 ? 0 : totalPages - 1,
    );
    final dragging = preview != null && totalPages > 0;
    final offset = totalPages == 0
        ? 0
        : dragging
        ? _screens[shown].sourceStart
        : _readingAnchor ?? _screens[shown].sourceStart;
    final scheme = Theme.of(context).colorScheme;

    final slider = totalPages < 2
        ? const SizedBox.shrink()
        : SliderTheme(
            data: SliderTheme.of(context).copyWith(
              trackHeight: 5,
              activeTrackColor: scheme.primary,
              inactiveTrackColor: textColor.withValues(alpha: 0.15),
              thumbColor: scheme.primary,
              overlayShape: const RoundSliderOverlayShape(overlayRadius: 18),
              thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 7),
            ),
            child: Semantics(
              label: 'bookReader.goToPage'.tr(),
              child: Slider(
                value: shown.toDouble(),
                semanticFormatterCallback: (value) => 'bookReader.page'.tr(
                  namedArgs: {
                    'current': '${value.round() + 1}',
                    'total': '$totalPages',
                  },
                ),
                min: 0,
                max: (totalPages - 1).toDouble(),
                onChangeStart: (_) => _readingTime.markActive(),
                onChanged: (v) => _dragScreen.value = v.round(),
                onChangeEnd: (v) {
                  final target = v.round();
                  _dragScreen.value = null;
                  if (target < _screens.length) {
                    _jumpToOffset(_screens[target].sourceStart);
                  }
                },
              ),
            ),
          );
    return Container(
      padding: EdgeInsets.fromLTRB(
        8,
        6,
        8,
        MediaQuery.of(context).padding.bottom + 8,
      ),
      decoration: BoxDecoration(
        color: _readerBg(settings.theme),
        border: Border(
          top: BorderSide(color: textColor.withValues(alpha: .09)),
        ),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          // While scrubbing, show where the thumb would land.
          if (dragging)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.md,
                AppSpacing.xs,
                AppSpacing.md,
                0,
              ),
              child: Text(
                _snippet(provider, offset),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: textColor.withValues(alpha: 0.8),
                  fontStyle: FontStyle.italic,
                ),
              ),
            ),
          if (totalPages > 1 && !_shortWindow) slider,
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              if (_shortWindow && totalPages > 1) Expanded(child: slider),
              Expanded(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      totalPages > 0
                          ? 'bookReader.page'.tr(
                              namedArgs: {
                                'current': '${shown + 1}',
                                'total': '$totalPages',
                              },
                            )
                          : '',
                      textAlign: TextAlign.center,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        color: textColor.withValues(alpha: 0.85),
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    if (totalPages > 0 && !_shortWindow)
                      Text(
                        _timeLeft(provider, offset),
                        textAlign: TextAlign.center,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: textColor.withValues(alpha: 0.6),
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Color _readerBg(ReaderTheme theme) {
    switch (theme) {
      case ReaderTheme.light:
        return AppColors.readingPaper;
      case ReaderTheme.sepia:
        return AppColors.readingSepia;
      case ReaderTheme.dark:
        return AppColors.readingNight;
    }
  }

  Color _readerText(ReaderTheme theme) {
    switch (theme) {
      case ReaderTheme.light:
        return AppColors.readingInk;
      case ReaderTheme.sepia:
        return AppColors.readingSepiaText;
      case ReaderTheme.dark:
        return AppColors.readingNightAlt;
    }
  }
}

/// Slim, non-blocking prompt shown when a section's quiz unlocks.
class _SectionQuizBanner extends StatelessWidget {
  const _SectionQuizBanner({
    required this.section,
    required this.onStart,
    required this.onDismiss,
  });

  final int section;
  final VoidCallback onStart;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Material(
      color: scheme.surface,
      elevation: 3,
      shadowColor: scheme.shadow.withValues(alpha: 0.2),
      borderRadius: BorderRadius.circular(AppRadius.lg),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.lg,
          AppSpacing.xs,
          AppSpacing.xs,
          AppSpacing.xs,
        ),
        child: Row(
          children: [
            Expanded(
              child: Text(
                'books.sectionQuizReady'.tr(namedArgs: {'section': '$section'}),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: scheme.onSurface,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            FilledButton(
              onPressed: onStart,
              style: FilledButton.styleFrom(minimumSize: const Size(44, 44)),
              child: Text('books.startQuiz'.tr()),
            ),
            IconButton(
              onPressed: onDismiss,
              tooltip: 'common.close'.tr(),
              style: IconButton.styleFrom(minimumSize: const Size.square(44)),
              icon: Icon(Icons.close_rounded, color: scheme.onSurfaceVariant),
            ),
          ],
        ),
      ),
    );
  }
}

/// Bottom sheet widget that asynchronously looks up a word definition.
class _DictionarySheet extends StatefulWidget {
  final String word;
  final String? sourceReference;
  final Color sheetBg;
  final Color textColor;
  final Color subtextColor;

  const _DictionarySheet({
    required this.word,
    this.sourceReference,
    required this.sheetBg,
    required this.textColor,
    required this.subtextColor,
  });

  @override
  State<_DictionarySheet> createState() => _DictionarySheetState();
}

class _DictionarySheetState extends State<_DictionarySheet> {
  WordDefinition? _definition;
  bool _loading = true;
  bool _isSaving = false;
  bool _notFound = false;
  bool _isAlreadySaved = false;

  @override
  void initState() {
    super.initState();
    _fetch();
    _checkAlreadySaved();
  }

  /// Without this, a word saved in a previous reading session always shows
  /// the plain "Save" button again — the sheet had no way to know the
  /// backend already has it.
  Future<void> _checkAlreadySaved() async {
    final known = await sl<KnownWordsService>().getKnownWords();
    if (!mounted) return;
    if (known.contains(widget.word.trim().toLowerCase())) {
      setState(() => _isAlreadySaved = true);
    }
  }

  Future<void> _fetch() async {
    final result = await sl<DictionaryService>().lookup(widget.word);
    if (!mounted) return;
    setState(() {
      _definition = result;
      _loading = false;
      _notFound = result == null;
    });
  }

  Future<void> _saveWord() async {
    if (_isSaving || _isAlreadySaved) return;

    setState(() => _isSaving = true);
    try {
      final result = await sl<QuickSaveVocabularyService>().quickSaveWord(
        word: widget.word,
        sourceType: 'book',
        sourceReference: widget.sourceReference,
      );

      if (!mounted) return;
      setState(() => _isAlreadySaved = true);
      final message = result.alreadyInCollection && result.reviewScheduled
          ? 'vocabulary.resavedForReview'.tr()
          : result.alreadyInCollection
          ? 'bookReader.wordAlreadyInCollection'.tr(
              namedArgs: {'word': result.normalizedWord},
            )
          : 'bookReader.wordSaved'.tr(
              namedArgs: {'word': result.normalizedWord},
            );

      AppNotifier.success(message);
    } catch (_) {
      if (!mounted) return;
      AppNotifier.error('bookReader.couldNotSaveWord'.tr());
    } finally {
      if (mounted) setState(() => _isSaving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return DraggableScrollableSheet(
      initialChildSize: 0.45,
      minChildSize: 0.3,
      maxChildSize: 0.85,
      expand: false,
      builder: (_, controller) => Container(
        decoration: BoxDecoration(
          color: widget.sheetBg,
          borderRadius: const BorderRadius.vertical(
            top: Radius.circular(AppRadius.xl),
          ),
        ),
        child: Column(
          children: [
            // Handle
            Container(
              margin: const EdgeInsets.symmetric(vertical: 10),
              width: 36,
              height: 4,
              decoration: BoxDecoration(
                color: Colors.grey.withValues(alpha: 0.4),
                borderRadius: BorderRadius.circular(2),
              ),
            ),
            // Content
            Expanded(
              child: _loading
                  ? Center(
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          const LottieLoadingWidget.tiny(),
                          const SizedBox(height: 10),
                          Text(
                            'bookReader.lookingUp'.tr(
                              namedArgs: {'word': widget.word},
                            ),
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(color: widget.subtextColor),
                          ),
                        ],
                      ),
                    )
                  : _notFound
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(AppSpacing.xl),
                        child: Text(
                          'bookReader.noDefinitionFound'.tr(
                            namedArgs: {'word': widget.word},
                          ),
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(color: widget.subtextColor),
                        ),
                      ),
                    )
                  : _buildDefinitionContent(controller),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildDefinitionContent(ScrollController controller) {
    final def = _definition!;
    return ListView(
      controller: controller,
      padding: const EdgeInsets.fromLTRB(20, 0, 20, AppSpacing.xxl),
      children: [
        // Word + phonetic
        Text(
          def.word,
          style: Theme.of(context).textTheme.headlineSmall?.copyWith(
            fontWeight: FontWeight.w800,
            color: widget.textColor,
          ),
        ),
        if (def.phonetic != null) ...[
          const SizedBox(height: 2),
          Text(
            def.phonetic!,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: Theme.of(context).colorScheme.primary,
              fontStyle: FontStyle.italic,
            ),
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        const Divider(),
        const SizedBox(height: AppSpacing.sm),
        SizedBox(
          width: double.infinity,
          child: FilledButton.icon(
            onPressed: (_isSaving || _isAlreadySaved) ? null : _saveWord,
            icon: _isSaving
                ? const SizedBox(
                    width: 14,
                    height: 14,
                    child: LottieLoadingWidget.tiny(),
                  )
                : Icon(
                    _isAlreadySaved
                        ? Icons.check_circle_rounded
                        : Icons.bookmark_add_outlined,
                    size: 18,
                  ),
            label: Text(
              _isAlreadySaved
                  ? 'bookReader.wordAlreadySavedButton'.tr()
                  : 'bookReader.saveWordToVocabulary'.tr(),
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        // Meanings
        ...def.meanings.map((m) => _buildMeaning(m)),
      ],
    );
  }

  Widget _buildMeaning(MeaningEntry m) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Part of speech chip
        Container(
          margin: const EdgeInsets.only(bottom: AppSpacing.sm),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
          decoration: BoxDecoration(
            color: Theme.of(
              context,
            ).colorScheme.primary.withValues(alpha: 0.12),
            borderRadius: BorderRadius.circular(AppRadius.md),
          ),
          child: Text(
            m.partOfSpeech,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.primary,
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
        // Definitions
        ...m.definitions.asMap().entries.map(
          (e) => Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${e.key + 1}.  ',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: widget.subtextColor,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                Expanded(
                  child: Text(
                    e.value,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: widget.textColor,
                      height: 1.5,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
        // Examples
        ...m.examples.map(
          (ex) => Padding(
            padding: const EdgeInsets.only(
              left: AppSpacing.lg,
              bottom: AppSpacing.xs,
            ),
            child: Text(
              '"$ex"',
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: widget.subtextColor,
                fontStyle: FontStyle.italic,
                height: 1.4,
              ),
            ),
          ),
        ),
        // Synonyms
        if (m.synonyms.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.xs),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: m.synonyms
                .map(
                  (s) => Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: Colors.grey.withValues(alpha: 0.15),
                      borderRadius: BorderRadius.circular(AppRadius.sm),
                    ),
                    child: Text(
                      s,
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        color: widget.subtextColor,
                      ),
                    ),
                  ),
                )
                .toList(),
          ),
        ],
        const SizedBox(height: AppSpacing.lg),
      ],
    );
  }
}
