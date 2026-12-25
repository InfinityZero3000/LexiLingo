import '../layout/book_text_structure.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'dart:async';
import 'dart:collection';

import 'package:flutter/foundation.dart';

import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';

import '../../data/repositories/book_repository.dart';
import '../../domain/entities/book_entities.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';

/// Reader pages per quiz section; the last section may be shorter.
const int kPagesPerQuizSection = 10;

/// Longest excerpt sent to the quiz generator.
const int kQuizExcerptChars = 1800;

enum QuizAccessKind { locked, take, review }

/// What the book detail's quiz button should do.
class QuizAccess {
  const QuizAccess(this.kind, [this.section]);

  final QuizAccessKind kind;
  final int? section;

  @override
  bool operator ==(Object other) =>
      other is QuizAccess && other.kind == kind && other.section == section;

  @override
  int get hashCode => Object.hash(kind, section);
}

/// Pure section arithmetic. Section k (1-based) covers pages
/// [(k-1)*kPagesPerQuizSection, k*kPagesPerQuizSection).
abstract final class QuizSections {
  static int count(int totalPages) => totalPages <= 0
      ? 0
      : (totalPages + kPagesPerQuizSection - 1) ~/ kPagesPerQuizSection;

  static int sectionOfPage(int page) => page ~/ kPagesPerQuizSection + 1;

  /// First page of section [k].
  static int startPage(int k) => (k - 1) * kPagesPerQuizSection;

  /// One past the last page of section [k].
  static int endPage(int k, int totalPages) {
    final end = k * kPagesPerQuizSection;
    return end > totalPages ? totalPages : end;
  }

  /// The page that, once reached, completes section [k]: the first page of
  /// the next section, or the final page for the last section.
  static int unlockPage(int k, int totalPages) =>
      k >= count(totalPages) ? totalPages - 1 : k * kPagesPerQuizSection;

  static bool isUnlocked(int k, int furthestPage, int totalPages) =>
      k >= 1 &&
      k <= count(totalPages) &&
      furthestPage >= unlockPage(k, totalPages);

  static int unlockedCount(int furthestPage, int totalPages) {
    var n = 0;
    while (isUnlocked(n + 1, furthestPage, totalPages)) {
      n++;
    }
    return n;
  }

  static QuizAccess access(int furthestPage, int totalPages, Set<int> done) {
    final unlocked = unlockedCount(furthestPage, totalPages);
    if (unlocked == 0) return const QuizAccess(QuizAccessKind.locked);
    for (var k = unlocked; k >= 1; k--) {
      if (!done.contains(k)) return QuizAccess(QuizAccessKind.take, k);
    }
    return QuizAccess(QuizAccessKind.review, unlocked);
  }

  /// Deterministic text for the generator: the whole section when it fits,
  /// otherwise the opening of its first, middle and last pages so the quiz
  /// spans what was read. Stable input keeps the quiz cache key stable.
  static String excerpt(List<String> sectionPages) {
    final pages = [
      for (final p in sectionPages)
        if (p.trim().isNotEmpty) p.trim(),
    ];
    if (pages.isEmpty) return '';
    final joined = pages.join('\n\n');
    if (joined.length <= kQuizExcerptChars) return joined;
    final picks = <int>{0, pages.length ~/ 2, pages.length - 1}.toList()
      ..sort();
    final each = kQuizExcerptChars ~/ picks.length;
    final parts = [
      for (final i in picks)
        pages[i].length > each ? pages[i].substring(0, each) : pages[i],
    ];
    return parts.join('\n\n');
  }
}

/// State management for the Book Reading feature.
///
/// Phase 5: Book Reading.
class BookProvider extends ChangeNotifier with ResetEpoch {
  final BookRepository _repository;
  final MistakeNotebookRepository _mistakeRepository;

  BookProvider({
    BookRepository? repository,
    MistakeNotebookRepository? mistakeRepository,
  }) : _repository = repository ?? BookRepository(),
       _mistakeRepository =
           mistakeRepository ?? const MistakeNotebookRepository();

  // ── State ──────────────────────────────────────────────────

  List<Book> _recommendedBooks = [];
  List<Book> _searchResults = [];
  String? _selectedCefrLevel;

  // Per-level browse books (lazy horizontal scroll)
  final Map<String, List<Book>> _levelBooks = {};
  final Map<String, int> _levelPage = {};
  final Map<String, bool> _levelLoadingMore = {};
  final Map<String, bool> _levelHasMore = {};
  String? _selectedTopic;

  /// All browsable genre labels.
  static const List<String> kTopics = [
    'Children',
    'Fantasy',
    'Mystery',
    'Romance',
    'Adventure',
    'Fiction',
    'History',
    'Science Fiction',
    'Philosophy',
    'Poetry',
  ];

  Book? _currentBook;
  String? _bookText; // Loaded plain-text content
  List<String> _pages = []; // Text split into pages
  List<int> _pageStarts = []; // Offset in [_bookText] where each page starts
  int _currentPage = 0;
  int? _currentOffset; // Exact place in [_bookText]; null until known

  List<Bookmark> _bookmarks = [];
  UserBook? _currentProgress;
  ReaderSettings _readerSettings = const ReaderSettings();

  BookQuiz? _currentQuiz;
  bool _quizCompleted = false;
  bool _completingQuiz = false;
  bool _completionFailed = false;
  int _quizScore = 0;
  int? _quizXpAwarded;
  final _gradedAnswers = <int, int>{};

  bool _isLoading = false;
  bool _isLoadingText = false;
  int _textLoadToken = 0;
  bool _isQuizLoading = false;
  String? _quizError;
  bool _isSearching = false;
  bool _isDownloading = false;
  String? _downloadedPath;
  String? _error;
  String? _textError;

  List<Book> _savedBooks = [];
  List<ReadingEntry> _continueReading = [];
  final Set<String> _snapshotted = {};

  Timer? _searchDebounce;
  final Set<String> _awardedMilestones = {};
  // A milestone the server is not ready to pay (too little reading time yet,
  // or the content budget is full) is asked again after this long.
  static const milestoneRetryAfter = Duration(minutes: 5);
  final Map<String, DateTime> _milestoneRetryAt = {};
  final Map<String, Future<bool>> _milestoneClaims = {};

  // ── Getters ────────────────────────────────────────────────

  List<Book> get recommendedBooks => _recommendedBooks;
  List<Book> get searchResults => _searchResults;
  String? get selectedCefrLevel => _selectedCefrLevel;
  String? get selectedTopic => _selectedTopic;

  bool isLoadingMoreForLevel(String level) => _levelLoadingMore[level] ?? false;
  bool hasMoreForLevel(String level) => _levelHasMore[level] ?? true;

  /// Curated + browse books for [level], deduplicated by id.
  List<Book> booksForLevel(String level) {
    final curated = _recommendedBooks
        .where((b) => b.cefrLevel == level)
        .where((b) => _selectedTopic == null || b.topic == _selectedTopic)
        .toList();
    final browse = _levelBooks[level] ?? [];
    final seen = <String>{};
    final result = <Book>[];
    for (final b in [...curated, ...browse]) {
      if (seen.add(b.id)) result.add(b);
    }
    return result;
  }

  Book? get currentBook => _currentBook;

  /// True when the last [openBook] could not load the book's progress.
  bool get openFailed => _openFailed;
  bool _openFailed = false;
  String? get bookText => _bookText;
  List<String> get pages => _pages;

  /// Where each entry of [pages] begins in [bookText]. Progress, bookmarks and
  /// quiz sections count these pages; the reader lays text out by screen and
  /// maps back through this list.
  List<int> get pageStarts => _pageStarts;
  int get currentPage => _currentPage;
  int get totalPages => _pages.length;

  /// Where the learner is in the text: the saved exact spot, else the start
  /// of [currentPage]. Null before the text has loaded.
  int? get currentOffset =>
      _currentOffset ??
      (_pageStarts.isEmpty
          ? null
          : _pageStarts[_currentPage.clamp(0, _pageStarts.length - 1)]);

  /// Pages of the open book: the loaded text, else what progress recorded.
  int get quizTotalPages =>
      _pages.isNotEmpty ? _pages.length : (_currentProgress?.totalPages ?? 0);

  int get furthestPage {
    final saved = _currentProgress?.furthestPage ?? 0;
    return _currentPage > saved ? _currentPage : saved;
  }

  Set<int> get completedQuizSections =>
      (_currentProgress?.quizSectionsDone ?? const <int>[]).toSet();

  QuizAccess get quizAccess =>
      QuizSections.access(furthestPage, quizTotalPages, completedQuizSections);

  List<Bookmark> get bookmarks => _bookmarks;
  UserBook? get currentProgress => _currentProgress;
  ReaderSettings get readerSettings => _readerSettings;

  BookQuiz? get currentQuiz => _currentQuiz;
  bool get quizCompleted => _quizCompleted;
  bool get completingQuiz => _completingQuiz;
  bool get completionFailed => _completionFailed;
  int get quizScore => _quizScore;
  int? get quizXpAwarded => _quizXpAwarded;
  int? gradedAnswer(int questionIndex) => _gradedAnswers[questionIndex];

  bool get isLoading => _isLoading || _isLoadingText;
  bool get isLoadingText => _isLoadingText;
  bool get isQuizLoading => _isQuizLoading;
  String? get quizError => _quizError;
  bool get isSearching => _isSearching;
  bool get isDownloading => _isDownloading;
  String? get downloadedPath => _downloadedPath;
  String? get error => _textError ?? _error;
  String? get textError => _textError;
  List<Book> get savedBooks => _savedBooks;
  List<ReadingEntry> get continueReading => _continueReading;

  // ── Book Discovery ─────────────────────────────────────────

  /// Load curated recommended books, optionally filtered by CEFR level.
  Future<void> loadRecommendedBooks({String? cefrLevel}) async {
    final epoch = resetEpoch;
    _isLoading = true;
    _error = null;
    notifyListeners();

    try {
      final books = await _repository.getRecommendedBooks(cefrLevel: cefrLevel);
      if (isStale(epoch)) return;
      _recommendedBooks = books;
    } catch (e) {
      if (isStale(epoch)) return;
      _error = userErrorText(e);
    } finally {
      if (!isStale(epoch)) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  int _searchToken = 0;

  /// Search for books with a 400 ms debounce.
  void searchBooks(String query) {
    _searchDebounce?.cancel();

    if (query.length < 2) {
      _searchToken++;
      _isSearching = false;
      _searchResults = [];
      notifyListeners();
      return;
    }

    _searchDebounce = Timer(const Duration(milliseconds: 400), () async {
      final token = ++_searchToken;
      _isSearching = true;
      _error = null;
      notifyListeners();

      try {
        final results = await _repository.searchBooks(
          query: query,
          cefrLevel: _selectedCefrLevel,
        );
        if (token != _searchToken) return;
        _searchResults = results;
      } catch (e) {
        if (token != _searchToken) return;
        _error = userErrorText(e);
        _searchResults = [];
      } finally {
        if (token == _searchToken) {
          _isSearching = false;
          notifyListeners();
        }
      }
    });
  }

  void clearSearch() {
    _searchDebounce?.cancel();
    _searchToken++;
    _isSearching = false;
    _searchResults = [];
    notifyListeners();
  }

  void setCefrFilter(String? level) {
    _selectedCefrLevel = level;
    notifyListeners();
  }

  void setTopicFilter(String? topic) {
    _selectedTopic = topic;
    // Reset per-level browse state so next scroll re-fetches with new topic
    _levelBooks.clear();
    _levelPage.clear();
    _levelHasMore.clear();
    notifyListeners();
  }

  /// Load more books for [level] by fetching the next browse page.
  /// Called when the user scrolls near the end of a level's horizontal list.
  Future<void> loadMoreForLevel(String level) async {
    if (_levelLoadingMore[level] == true) return;
    if (_levelHasMore[level] == false) return;

    final epoch = resetEpoch;
    _levelLoadingMore[level] = true;
    notifyListeners();

    final nextPage = (_levelPage[level] ?? 0) + 1;
    final topic = _selectedTopic;
    try {
      final books = await _repository.browseByLevel(
        level: level,
        page: nextPage,
        topic: topic,
      );
      // The topic filter clears every level's pages; a reply for the old
      // topic would otherwise be appended to the new topic's shelf.
      if (topic != _selectedTopic || isStale(epoch)) return;
      final have = {for (final b in _levelBooks[level] ?? const <Book>[]) b.id};
      _levelBooks[level] = [
        ...(_levelBooks[level] ?? []),
        ...books.where((b) => !have.contains(b.id)),
      ];
      _levelPage[level] = nextPage;
      _levelHasMore[level] = books.isNotEmpty;
    } catch (_) {
      // Silently ignore — curated books remain visible
    } finally {
      if (!isStale(epoch)) {
        _levelLoadingMore[level] = false;
        notifyListeners();
      }
    }
  }

  // ── Book Detail & Reader ───────────────────────────────────

  /// Set the active book and load its progress + bookmarks.
  Future<void> openBook(Book book) async {
    final token = ++_textLoadToken;
    final epoch = resetEpoch;
    _isLoadingText = false;
    _textError = null;
    _currentBook = book;
    _bookText = null;
    _pages = [];
    _pageStarts = [];
    _currentPage = 0;
    _currentOffset = null;
    _bookmarks = [];
    _currentProgress = null;
    _downloadedPath = null;
    _error = null;
    _openFailed = false;
    notifyListeners();

    // Load saved progress and bookmarks in parallel
    final List<Object?> results;
    try {
      results = await Future.wait<Object?>([
        _repository.getProgress(book.id),
        _repository.getBookmarks(book.id),
        _repository.getDownloadedPath(book.id),
      ]);
    } catch (e) {
      if (isStale(epoch) || token != _textLoadToken) return;
      _error = userErrorText(e);
      _openFailed = true;
      notifyListeners();
      return;
    }

    if (isStale(epoch) || token != _textLoadToken) return;
    _currentProgress = results[0] as UserBook?;
    _bookmarks = (results[1] as List<Bookmark>?) ?? [];
    _downloadedPath = results[2] as String?;

    // Restore page from saved progress
    if (_currentProgress != null) {
      _currentPage = _currentProgress!.currentPage;
    }
    notifyListeners();
  }

  /// Load the book text content (from local file if downloaded, else HTTP).
  Future<void> loadBookText({int charsPerPage = 2000}) async {
    final book = _currentBook;
    if (book == null) return;

    if (_bookText != null && _pages.isNotEmpty) {
      if (_textError != null) {
        _textError = null;
        notifyListeners();
      }
      return;
    }
    final token = ++_textLoadToken;
    final epoch = resetEpoch;
    _isLoadingText = true;
    _textError = null;
    notifyListeners();

    try {
      await _loadText(book, charsPerPage, epoch);
    } catch (e) {
      if (isStale(epoch) || token != _textLoadToken) return;
      _textError = userErrorText(e);
    } finally {
      if (!isStale(epoch) && token == _textLoadToken) {
        _isLoadingText = false;
        notifyListeners();
      }
    }
  }

  Future<void> _loadText(Book book, int charsPerPage, int epoch) async {
    final token = _textLoadToken;
    var text = await _repository.fetchBookText(book);
    if (isStale(epoch) || token != _textLoadToken) return;

    // Strip Project Gutenberg header/footer boilerplate
    text = _stripGutenbergBoilerplate(text);

    // Reflow prose without changing the author's capitalization.
    text = _normalizeGutenbergFormatting(text);

    final starts = await _paginateText(text, charsPerPage: charsPerPage);
    if (isStale(epoch) || token != _textLoadToken) return;
    _bookText = text;
    _pageStarts = List.unmodifiable(starts);
    _pages = _BookPages(text, _pageStarts);

    // Restore reading position
    if (_currentPage >= _pages.length) {
      _currentPage = 0;
      _currentOffset = null;
    } else {
      final saved = _currentProgress?.textOffset;
      _currentOffset = saved != null && pageIndexAt(saved) == _currentPage
          ? saved
          : null;
    }
  }

  /// The fixed-size page that holds [offset] of the book text.
  int pageIndexAt(int offset) {
    if (_pageStarts.isEmpty) return 0;
    var lo = 0;
    var hi = _pageStarts.length - 1;
    while (lo < hi) {
      final mid = (lo + hi + 1) ~/ 2;
      if (_pageStarts[mid] <= offset) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    return lo;
  }

  String _stripGutenbergBoilerplate(String text) {
    text = text
        .replaceAll('\r\n', '\n')
        .replaceAll('\r', '\n')
        .replaceFirst('\uFEFF', '');
    final start = RegExp(
      r'^\*\*\* START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*(?:\n|$)',
      multiLine: true,
      caseSensitive: false,
    ).firstMatch(text);
    if (start != null) text = text.substring(start.end);
    final end = RegExp(
      r'^\*\*\* END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK',
      multiLine: true,
      caseSensitive: false,
    ).firstMatch(text);
    if (end != null) text = text.substring(0, end.start);
    return text.trim();
  }

  /// Reflow hard-wrapped prose, preserving headings, paragraphs and verse.
  /// Capitalization belongs to the author (including acronyms and names).
  String _normalizeGutenbergFormatting(String text) {
    return text
        .split(RegExp(r'\n[ \t]*\n+'))
        .map((paragraph) {
          final lines = paragraph.split('\n');
          // Keep list/chapter boundaries even when their titles are long.
          // Replacing a previous join-space by a newline preserves saved offsets.
          final canReflow =
              lines.length > 1 &&
              lines
                  .take(lines.length - 1)
                  .every((line) => line.trim().length >= 45);
          if (canReflow) {
            return lines
                .map((line) => line.trim())
                .join(hasBookListStructure(lines) ? '\n' : ' ');
          }
          return paragraph.trim();
        })
        .join('\n\n');
  }

  Future<List<int>> _paginateText(
    String text, {
    required int charsPerPage,
  }) async {
    if (charsPerPage <= 0) {
      throw ArgumentError.value(charsPerPage, 'charsPerPage');
    }
    if (text.isEmpty) return [0];
    final starts = <int>[];
    var offset = 0;
    while (offset < text.length) {
      var end = (offset + charsPerPage).clamp(0, text.length);
      // Snap to a paragraph boundary (double newline) within ±200 chars of
      // the target end, but never before the current page start.
      if (end < text.length) {
        final searchFrom = (end - 200).clamp(offset + 1, text.length).toInt();
        // Bound the scan to the window we actually accept. Scanning to the
        // end on every page is quadratic for books without blank paragraphs.
        final searchEnd = (end + 202).clamp(searchFrom, text.length);
        final relativeNewline = text
            .substring(searchFrom, searchEnd)
            .indexOf('\n\n');
        final nextNewline = relativeNewline < 0
            ? -1
            : searchFrom + relativeNewline;
        if (nextNewline != -1 && nextNewline <= end + 200) {
          end = nextNewline + 2;
        }
      }
      // A cut inside a word would split it across two pages.
      if (end < text.length &&
          !_isSpace(text, end) &&
          !_isSpace(text, end - 1)) {
        var back = end;
        while (back > offset + 1 &&
            end - back < 60 &&
            !_isSpace(text, back - 1)) {
          back--;
        }
        if (_isSpace(text, back - 1)) end = back;
      }
      // Guard: ensure we always advance at least one character
      if (end <= offset) {
        end = (offset + charsPerPage).clamp(offset + 1, text.length);
      }
      // Match trimLeft (including Unicode whitespace) without copying the page.
      var start = offset;
      while (start < end && text[start].trim().isEmpty) {
        start++;
      }
      starts.add(start);
      offset = end;
      // compute() still runs on the UI thread on web. Yield between batches
      // instead so input, back navigation and animation frames can proceed.
      if (starts.length % 32 == 0) await Future<void>.delayed(Duration.zero);
    }
    return starts;
  }

  static bool _isSpace(String text, int i) {
    final c = text.codeUnitAt(i);
    return c == 0x20 || c == 0x0A || c == 0x0D || c == 0x09;
  }

  /// Navigate to an absolute [page] and save progress.
  Future<void> goToPage(int page) async {
    if (_pages.isEmpty) return;
    _currentPage = page.clamp(0, _pages.length - 1);
    _currentOffset = _pageStarts[_currentPage];
    notifyListeners();
    await _saveProgress();
  }

  /// Record that the learner is now reading at [offset] of the text. Only a
  /// move into another fixed-size page notifies; the place is saved every time.
  /// [offset] is where reading resumes; [reached] the furthest text read.
  Future<void> goToPosition(
    int offset, {
    int? reached,
    bool resumeAtOffset = false,
  }) async {
    if (_pages.isEmpty) return;
    final reachedPage = pageIndexAt(reached ?? offset);
    // Continuous scrolling can expose the next fixed page while the top
    // visible line is still on the previous one. Keep its resume page and
    // separately credit the furthest visible page for quizzes and milestones.
    final page = resumeAtOffset ? pageIndexAt(offset) : reachedPage;
    final moved = page != _currentPage || reachedPage > furthestPage;
    _currentPage = page;
    _currentOffset = offset;
    await _saveProgress(reachedPage: reachedPage, notify: moved);
  }

  Future<void> nextPage() => goToPage(_currentPage + 1);
  Future<void> previousPage() => goToPage(_currentPage - 1);

  Future<void> _saveProgress({int? reachedPage, bool notify = false}) async {
    final book = _currentBook;
    if (book == null || _pages.isEmpty) return;

    final reached = reachedPage ?? _currentPage;
    final furthest = reached > furthestPage ? reached : furthestPage;
    final progress = (_currentProgress ?? UserBook(bookId: book.id)).copyWith(
      currentPage: _currentPage,
      totalPages: _pages.length,
      readingProgress: reached / _pages.length,
      lastReadAt: DateTime.now(),
      furthestPage: furthest,
      textOffset: _currentOffset,
    );
    _currentProgress = progress;
    if (notify) notifyListeners();
    await _repository.saveProgress(progress);
    if (_snapshotted.add(book.id)) await _repository.saveReadingSnapshot(book);

    // Award reading milestone XP (fire-and-forget; backend dedup prevents doubles)
    final pct = _pages.length > 1 ? reached / (_pages.length - 1) : 1.0;
    if (pct < 0.5) return;
    final half = _claimMilestone('${book.id}_50pct', 10, 'reading_50pct');
    if (reached == _pages.length - 1) {
      // The server pays 100% only after 50%, so ask in that order.
      final epoch = resetEpoch;
      unawaited(
        half.then((paid) {
          if (paid && !isStale(epoch)) {
            _claimMilestone('${book.id}_100pct', 20, 'reading_complete');
          }
        }),
      );
    }
  }

  /// Claims a milestone once per session; completes with false when the server
  /// asked to try later (asked again after [milestoneRetryAfter]).
  Future<bool> _claimMilestone(String key, int xp, String detail) {
    final pending = _milestoneClaims[key];
    if (_awardedMilestones.contains(key) && pending != null) return pending;
    final retryAt = _milestoneRetryAt[key];
    if (retryAt != null && DateTime.now().isBefore(retryAt)) {
      return Future.value(false);
    }
    _awardedMilestones.add(key);
    final epoch = resetEpoch;
    final claim = _repository
        .awardMilestone(
          baseXp: xp,
          sourceId: 'book_milestone_$key',
          sourceDetail: detail,
        )
        .then((settled) {
          if (isStale(epoch)) return settled;
          if (settled) {
            // A 100% claim deferred while 50% was unpaid may go now.
            if (key.endsWith('_50pct')) {
              _milestoneRetryAt.remove(key.replaceFirst('_50pct', '_100pct'));
            }
          } else {
            _awardedMilestones.remove(key);
            _milestoneClaims.remove(key);
            _milestoneRetryAt[key] = DateTime.now().add(milestoneRetryAfter);
          }
          return settled;
        });
    _milestoneClaims[key] = claim;
    return claim;
  }

  // ── Bookmarks ──────────────────────────────────────────────

  /// Where [b] sits in the text; a bookmark saved before offsets existed
  /// points at the start of its fixed-size page.
  int bookmarkOffset(Bookmark b) =>
      b.offset ??
      (_pageStarts.isEmpty
          ? 0
          : _pageStarts[b.page.clamp(0, _pageStarts.length - 1)]);

  /// Bookmarks whose spot lies in [start, end) of the text.
  List<Bookmark> bookmarksBetween(int start, int end) => [
    for (final b in _bookmarks)
      if (bookmarkOffset(b) >= start && bookmarkOffset(b) < end) b,
  ];

  bool isBookmarkedBetween(int start, int end) =>
      bookmarksBetween(start, end).isNotEmpty;

  /// Bookmark the screen that covers [start, end), or clear it if marked.
  Future<void> toggleBookmarkAt(int start, int end, {int? offset}) async {
    final book = _currentBook;
    if (book == null) return;

    final epoch = resetEpoch;
    final marked = bookmarksBetween(start, end);
    if (marked.isNotEmpty) {
      await _repository.removeBookmarks(book.id, {
        for (final b in marked) b.id,
      });
    } else {
      final anchor = (offset ?? start).clamp(
        start,
        end > start ? end - 1 : start,
      );
      await _repository.addBookmark(
        Bookmark(
          id: '${book.id}_at_$anchor',
          bookId: book.id,
          page: pageIndexAt(anchor),
          offset: anchor,
          createdAt: DateTime.now(),
        ),
      );
    }
    final marks = await _repository.getBookmarks(book.id);
    if (isStale(epoch)) return;
    _bookmarks = marks;
    notifyListeners();
  }

  Future<void> removeBookmark(Bookmark bookmark) async {
    final book = _currentBook;
    if (book == null) return;
    final epoch = resetEpoch;
    await _repository.removeBookmarks(book.id, {bookmark.id});
    final marks = await _repository.getBookmarks(book.id);
    if (isStale(epoch)) return;
    _bookmarks = marks;
    notifyListeners();
  }

  /// Bookmark the fixed-size page the learner is on.
  Future<void> toggleBookmark() {
    if (_pageStarts.isEmpty) return Future.value();
    final start = _pageStarts[_currentPage];
    final end = _currentPage + 1 < _pageStarts.length
        ? _pageStarts[_currentPage + 1]
        : (_bookText?.length ?? start + 1);
    return toggleBookmarkAt(start, end);
  }

  Future<bool> isCurrentPageBookmarked() async {
    if (_pageStarts.isEmpty) return false;
    final start = _pageStarts[_currentPage];
    final end = _currentPage + 1 < _pageStarts.length
        ? _pageStarts[_currentPage + 1]
        : (_bookText?.length ?? start + 1);
    return isBookmarkedBetween(start, end);
  }

  // ── Reader Settings ────────────────────────────────────────

  Future<void> loadReaderSettings() async {
    _readerSettings = await _repository.getReaderSettings();
    notifyListeners();
  }

  Future<void> updateReaderSettings(ReaderSettings settings) async {
    _readerSettings = settings;
    notifyListeners();
    await _repository.saveReaderSettings(settings);
  }

  // ── Offline Download ───────────────────────────────────────

  Future<void> downloadBook() async {
    final book = _currentBook;
    if (book == null) return;

    final epoch = resetEpoch;
    _isDownloading = true;
    _error = null;
    notifyListeners();

    try {
      final path = await _repository.downloadBook(book);
      if (isStale(epoch)) return;
      _downloadedPath = path;
    } catch (e) {
      if (isStale(epoch)) return;
      _error = userErrorText(e);
      debugPrint('BookProvider.downloadBook: $e');
    } finally {
      if (!isStale(epoch)) {
        _isDownloading = false;
        notifyListeners();
      }
    }
  }

  // ── Quiz ───────────────────────────────────────────────────

  int _quizLoadToken = 0;
  int _quizSection = 1;

  /// Loads the quiz for [section], first loading the book text if it is not
  /// here yet: a quiz is only ever built from what the section says.
  Future<void> loadChapterQuiz(int section) async {
    final book = _currentBook;
    if (book == null) return;

    final token = ++_quizLoadToken;
    _quizSection = section;
    _isQuizLoading = true;
    _currentQuiz = null;
    _quizCompleted = false;
    _completingQuiz = false;
    _completionFailed = false;
    _quizScore = 0;
    _quizXpAwarded = null;
    _gradedAnswers.clear();
    _quizError = null;
    notifyListeners();

    try {
      if (_pages.isEmpty) {
        await _loadText(book, 2000, resetEpoch);
        if (token != _quizLoadToken) return;
        if (_pages.isEmpty) {
          _quizError = 'Book text unavailable';
          return;
        }
      }
      final total = _pages.length;
      final excerpt = QuizSections.excerpt(
        _pages.sublist(
          QuizSections.startPage(section).clamp(0, total),
          QuizSections.endPage(section, total),
        ),
      );
      if (excerpt.isEmpty) {
        _quizError = 'Section has no text';
        return;
      }
      final quiz = await _repository.getChapterQuiz(
        bookId: book.id,
        chapter: section,
        book: book,
        chapterExcerpt: excerpt,
      );
      if (token != _quizLoadToken) return;
      _currentQuiz = quiz;
    } catch (e) {
      if (token != _quizLoadToken) return;
      _quizError = userErrorText(e);
    } finally {
      if (token == _quizLoadToken) {
        _isQuizLoading = false;
        notifyListeners();
      }
    }
  }

  /// Grade one answer on the server, which holds the quiz's key. Returns
  /// false when it could not be graded, so the screen lets the learner retry.
  Future<bool> submitQuizAnswer(int questionIndex, int selectedIndex) async {
    final quiz = _currentQuiz;
    if (quiz == null ||
        questionIndex < 0 ||
        questionIndex >= quiz.questions.length ||
        _quizCompleted ||
        _gradedAnswers.containsKey(questionIndex)) {
      return false;
    }
    final token = _quizLoadToken;
    final question = quiz.questions[questionIndex];
    final Map<String, dynamic> graded;
    try {
      graded = await _repository.answerQuizQuestion(
        quizKey: quiz.quizKey,
        questionId: question.id,
        selectedIndex: selectedIndex,
      );
    } catch (e) {
      debugPrint('BookProvider: could not grade the answer: $e');
      return false;
    }
    // Another section's quiz was opened meanwhile.
    if (token != _quizLoadToken || _currentQuiz != quiz) return false;
    final correctIndex = (graded['correct_index'] as num?)?.toInt() ?? -1;
    if (correctIndex < 0 || correctIndex >= question.options.length) {
      return false;
    }
    final revealed = question.revealed(
      correctIndex: correctIndex,
      explanation: graded['explanation'] as String?,
    );
    _currentQuiz = quiz.withQuestions(
      [...quiz.questions]..[questionIndex] = revealed,
    );
    final gradedIndex =
        (graded['selected_index'] as num?)?.toInt() ?? selectedIndex;
    _gradedAnswers[questionIndex] = gradedIndex;
    if (graded['correct'] == true) {
      _quizScore++;
    } else if (!completedQuizSections.contains(_quizSection) &&
        gradedIndex == selectedIndex) {
      unawaited(
        _saveQuizMistake(_currentQuiz!, revealed, questionIndex, gradedIndex),
      );
    }
    notifyListeners();
    return true;
  }

  Future<void> _saveQuizMistake(
    BookQuiz quiz,
    BookQuizQuestion question,
    int questionIndex,
    int selectedIndex,
  ) async {
    final selectedAnswer = _optionText(question.options, selectedIndex);
    final correctAnswer = _optionText(question.options, question.correctIndex);

    await _mistakeRepository.saveMistake(
      MistakeNotebookEntry(
        id: MistakeNotebookEntry.buildId(
          sourceType: 'book_quiz',
          sourceId: quiz.bookId,
          questionId: question.id.isEmpty
              ? 'part$_quizSection:$questionIndex'
              : 'part$_quizSection:${question.id}',
        ),
        sourceType: 'book_quiz',
        sourceId: quiz.bookId,
        sourceTitle: _currentBook?.title ?? 'book_quiz',
        question: question.question,
        selectedAnswer: selectedAnswer,
        correctAnswer: correctAnswer,
        explanation: question.explanation,
        skill: 'reading',
        createdAt: DateTime.now(),
      ),
    );
  }

  String _optionText(List<String> options, int index) {
    if (index < 0 || index >= options.length) return '';
    return options[index];
  }

  /// The server pays the section's XP (once per section, ever) and records
  /// the reading evidence for the answers it graded.
  Future<void> completeQuiz() async {
    final quiz = _currentQuiz;
    if (_quizCompleted ||
        _completingQuiz ||
        quiz == null ||
        _gradedAnswers.length != quiz.questions.length) {
      return;
    }
    final token = _quizLoadToken;
    _completingQuiz = true;
    _completionFailed = false;
    notifyListeners();
    try {
      final receipt = await _repository.completeQuiz(
        quizKey: quiz.quizKey,
        cefrLevel: _currentBook?.cefrLevel,
      );
      if (token != _quizLoadToken ||
          _currentQuiz != quiz ||
          _currentBook?.id != quiz.bookId) {
        return;
      }
      // Replays return the original award, not newly earned XP.
      _quizXpAwarded = receipt['already_completed'] == true
          ? 0
          : (receipt['xp_awarded'] as num?)?.toInt();
      _quizCompleted = true;
      unawaited(_markSectionDone(_quizSection));
    } catch (e) {
      if (token != _quizLoadToken) return;
      _completionFailed = true;
      debugPrint('BookProvider: could not complete the quiz: $e');
    } finally {
      if (token == _quizLoadToken) {
        _completingQuiz = false;
        notifyListeners();
      }
    }
  }

  Future<void> _markSectionDone(int section) async {
    final book = _currentBook;
    if (book == null) return;
    final base =
        _currentProgress ??
        UserBook(bookId: book.id, totalPages: quizTotalPages);
    if (base.quizSectionsDone.contains(section)) return;
    final updated = base.copyWith(
      quizSectionsDone: [...base.quizSectionsDone, section]..sort(),
      furthestPage: furthestPage,
    );
    _currentProgress = updated;
    notifyListeners();
    try {
      await _repository.saveProgress(updated);
    } catch (e) {
      debugPrint('BookProvider: could not save quiz section: $e');
    }
  }

  // ── Continue reading ───────────────────────────────────────

  Future<void> loadContinueReading() async {
    final epoch = resetEpoch;
    try {
      final shelf = await _repository.getContinueReading();
      if (isStale(epoch)) return;
      _continueReading = shelf;
      notifyListeners();
    } catch (e) {
      debugPrint('Failed to load continue reading: $e');
    }
  }

  // ── Saved Books ────────────────────────────────────────────

  Future<void> loadSavedBooks() async {
    final epoch = resetEpoch;
    final saved = await _repository.getSavedBooks();
    if (isStale(epoch)) return;
    _savedBooks = saved;
    notifyListeners();
  }

  bool isBookSaved(String bookId) => _savedBooks.any((b) => b.id == bookId);

  Future<void> toggleSaveBook(Book book) async {
    final epoch = resetEpoch;
    if (isBookSaved(book.id)) {
      await _repository.unsaveBook(book.id);
      if (isStale(epoch)) return;
      _savedBooks = _savedBooks.where((b) => b.id != book.id).toList();
    } else {
      await _repository.saveBook(book);
      if (isStale(epoch)) return;
      if (!_savedBooks.any((b) => b.id == book.id)) {
        _savedBooks = [..._savedBooks, book];
      }
    }
    notifyListeners();
  }

  // ── Cleanup ────────────────────────────────────────────────

  void clearError() {
    _error = null;
    _textError = null;
    notifyListeners();
  }

  void reset() {
    _textLoadToken++;
    _textError = null;
    bumpResetEpoch();
    _searchDebounce?.cancel();
    _searchToken++;
    _quizLoadToken++;
    _recommendedBooks = [];
    _searchResults = [];
    _selectedCefrLevel = null;
    _selectedTopic = null;
    _levelBooks.clear();
    _levelPage.clear();
    _levelLoadingMore.clear();
    _levelHasMore.clear();
    _currentBook = null;
    _bookText = null;
    _pages = [];
    _pageStarts = [];
    _currentPage = 0;
    _currentOffset = null;
    _bookmarks = [];
    _currentProgress = null;
    _currentQuiz = null;
    _quizCompleted = false;
    _completingQuiz = false;
    _completionFailed = false;
    _quizScore = 0;
    _quizXpAwarded = null;
    _gradedAnswers.clear();
    _isLoading = false;
    _isLoadingText = false;
    _isQuizLoading = false;
    _quizError = null;
    _isSearching = false;
    _isDownloading = false;
    _downloadedPath = null;
    _error = null;
    _openFailed = false;
    _savedBooks = [];
    _continueReading = [];
    _snapshotted.clear();
    _awardedMilestones.clear();
    _milestoneRetryAt.clear();
    _milestoneClaims.clear();
    notifyListeners();
  }

  @override
  void dispose() {
    _quizLoadToken++;
    _searchDebounce?.cancel();
    super.dispose();
  }
}

/// Progress and bookmarks need only offsets. Materialize page text for the
/// requested range (e.g. one quiz section), without retaining a second book.
class _BookPages extends ListBase<String> {
  _BookPages(this._text, this._starts);

  final String _text;
  final List<int> _starts;

  @override
  int get length => _starts.length;

  @override
  String operator [](int index) {
    final start = _starts[index];
    // Starts already exclude leading whitespace. Any whitespace skipped at
    // the beginning of the next page also disappears with trimRight.
    final end = index + 1 < length ? _starts[index + 1] : _text.length;
    return _text.substring(start, end).trimRight();
  }

  @override
  set length(int value) => throw UnsupportedError('Book pages are read-only');

  @override
  void operator []=(int index, String value) =>
      throw UnsupportedError('Book pages are read-only');
}
