import 'dart:math' as math;

import 'package:flutter/widgets.dart';

import 'book_inline_text.dart';
import 'book_text_structure.dart';

enum BookBlockKind { heading, paragraph, verse, list }

/// One paragraph, heading or stanza of the book, with whitespace collapsed
/// the way a printed page shows it.
class BookBlock {
  const BookBlock({
    required this.kind,
    required this.text,
    required this.start,
    required this.sourceLength,
    this.inline,
  });

  final BookBlockKind kind;
  final String text;

  /// Offset of the block's first character in the book text.
  final int start;
  final int sourceLength;
  final BookInlineText? inline;
}

/// A piece of a block placed on one page. A paragraph that crosses a page
/// break is two items: the first shows only its first [lines] lines, the
/// second starts again from the line where the first stopped.
class BookPageItem {
  const BookPageItem({
    required this.kind,
    required this.text,
    required this.sourceStart,
    required this.indent,
    required this.topGap,
    required this.height,
    this.lines,
    this.italics = const [],
  });

  final BookBlockKind kind;
  final String text;
  final int sourceStart;

  /// First line indented: the start of a paragraph, not the rest of one.
  final bool indent;
  final double topGap;

  /// Height of the visible part, as laid out.
  final double height;

  /// Lines shown when the text goes on to the next page; null shows it all.
  final int? lines;
  final List<BookItalicRange> italics;
}

class BookScreenPage {
  const BookScreenPage(this.items);

  final List<BookPageItem> items;

  /// Where in the book text this page begins.
  int get sourceStart => items.first.sourceStart;
}

/// Everything that decides where a page ends. Two layouts with equal specs
/// break identically, so a spec is also the cache key.
class BookLayoutSpec {
  const BookLayoutSpec({
    required this.width,
    required this.height,
    required this.body,
    required this.heading,
    required this.textScaler,
    this.indentEm = 1.5,
  });

  final double width;
  final double height;
  final TextStyle body;
  final TextStyle heading;
  final TextScaler textScaler;
  final double indentEm;

  double get indentWidth => body.fontSize! * indentEm;

  BookLayoutSpec withColor(Color color) => BookLayoutSpec(
    width: width,
    height: height,
    body: body.copyWith(color: color),
    heading: heading.copyWith(color: color),
    textScaler: textScaler,
    indentEm: indentEm,
  );

  @override
  bool operator ==(Object other) =>
      other is BookLayoutSpec &&
      other.width == width &&
      other.height == height &&
      other.body == body &&
      other.heading == heading &&
      other.textScaler == textScaler &&
      other.indentEm == indentEm;

  @override
  int get hashCode =>
      Object.hash(width, height, body, heading, textScaler, indentEm);
}

/// Cuts a book into pages that each fill one screen, the way a printed book
/// does: paragraphs indented and justified, a heading never left alone at the
/// foot of a page, and no single line of a paragraph stranded on either side
/// of a page break.
abstract final class BookPaginator {
  static final _paragraphBreak = RegExp(r'\n[ \t]*\n');
  static final _whitespace = RegExp(r'\s+');
  // The word alone or followed by a number: "Part of the roof had fallen in." is prose.
  static final _headingWord = RegExp(
    r'^(chapter|book|part|section|volume|act|scene|canto|prologue|epilogue|preface|introduction|contents|appendix|letter)'
    r'(\s+([0-9]+|[ivxlcdm]+|the|one|two|three|four|five|six|seven|eight|nine|ten|first|second|third|fourth|fifth|last)\b.*)?[.:]?$',
    caseSensitive: false,
  );
  static final _sentenceEnd = RegExp(r'''[.!?,;:"'“”‘’]$''');
  static final _opensQuote = RegExp(r'''^["'“‘]''');

  /// Paragraphs, headings and verse in reading order. Gutenberg breaks every
  /// line at about 70 characters; those breaks are joined back into one
  /// paragraph, and only a blank line starts a new one.
  static List<BookBlock> parse(String text) {
    final blocks = <BookBlock>[];
    var from = 0;
    void add(int start, int end) {
      final raw = text.substring(start, end);
      final trimmed = raw.trim();
      if (trimmed.isEmpty) return;
      final lead = raw.length - raw.trimLeft().length;
      final lines = trimmed.split('\n');
      final collapsed = trimmed.replaceAll(_whitespace, ' ');
      final prose = BookInlineText.parse(collapsed);
      final kind = hasBookListStructure(lines)
          ? BookBlockKind.list
          : _isVerse(lines)
          ? BookBlockKind.verse
          : _isHeading(lines, prose.text)
          ? BookBlockKind.heading
          : BookBlockKind.paragraph;
      final inline = kind == BookBlockKind.verse || kind == BookBlockKind.list
          ? BookInlineText.parse(lines.map((l) => l.trim()).join('\n'))
          : prose;
      blocks.add(
        BookBlock(
          kind: kind,
          text: inline.text,
          inline: inline,
          start: start + lead,
          sourceLength: trimmed.length,
        ),
      );
    }

    for (final m in _paragraphBreak.allMatches(text)) {
      add(from, m.start);
      from = m.end;
    }
    add(from, text.length);
    return blocks;
  }

  static bool _isVerse(List<String> lines) =>
      lines.length >= 3 &&
      lines.every((l) => l.trim().length <= 42) &&
      lines.any((l) => l.startsWith('  ') || l.trim().length < 34);

  static bool _isHeading(List<String> lines, String collapsed) {
    if (lines.length > 2 || collapsed.length > 72) return false;
    if (_headingWord.hasMatch(collapsed)) return true;
    if (_opensQuote.hasMatch(collapsed)) return false;
    if (_sentenceEnd.hasMatch(collapsed)) return false;
    return collapsed.split(' ').length <= 8;
  }

  /// Chapter openings in reading order, for the running head.
  static List<({int start, String title})> chapters(List<BookBlock> blocks) => [
    for (final b in blocks)
      if (b.kind == BookBlockKind.heading && _headingWord.hasMatch(b.text))
        (start: b.start, title: b.text),
  ];

  /// Lays the blocks out page by page. [isCancelled] is checked between
  /// batches so a settings change can abandon a layout in progress.
  static Future<List<BookScreenPage>> paginate(
    List<BookBlock> blocks,
    BookLayoutSpec spec, {
    bool Function()? isCancelled,
  }) async {
    final pages = <BookScreenPage>[];
    var items = <BookPageItem>[];
    var used = 0.0;
    final lineHeight = _lineHeight(spec);

    void flush({bool keepHeadingWithNext = true}) {
      if (items.isEmpty) return;
      BookPageItem? carried;
      if (keepHeadingWithNext &&
          items.length > 1 &&
          items.last.kind == BookBlockKind.heading) {
        carried = items.removeLast();
      }
      pages.add(BookScreenPage(items));
      items = [];
      used = 0;
      if (carried != null) {
        items.add(_asFirst(carried));
        used = carried.height;
      }
    }

    var processed = 0;
    for (final block in blocks) {
      var text = block.text;
      var consumed = 0;
      var continuation = false;
      while (text.isNotEmpty) {
        final heading = block.kind == BookBlockKind.heading;
        final gap = items.isEmpty
            ? 0.0
            : heading
            ? lineHeight * 1.6
            : block.kind == BookBlockKind.verse && !continuation
            ? lineHeight * 0.6
            : 0.0;
        final tail = heading ? lineHeight * 0.8 : 0.0;
        final indent = block.kind == BookBlockKind.paragraph && !continuation;
        final italics = BookInlineText.slice(
          block.inline?.italics ?? const [],
          consumed,
          consumed + text.length,
        );
        final painter = painterFor(
          text,
          block.kind,
          indent,
          spec,
          italics: italics,
        )..layout(maxWidth: spec.width);
        final metrics = painter.computeLineMetrics();
        final total = metrics.length;
        final available = spec.height - used - gap;
        final source = _source(block, consumed);

        BookPageItem item(double height, {int? lines}) => BookPageItem(
          kind: block.kind,
          text: text,
          sourceStart: source,
          indent: indent,
          topGap: gap,
          height: height,
          lines: lines,
          italics: italics,
        );

        if (painter.height + tail <= available + 0.5) {
          items.add(item(painter.height + tail));
          used += gap + painter.height + tail;
          painter.dispose();
          break;
        }

        var fit = 0;
        var y = 0.0;
        for (final m in metrics) {
          if (y + m.height > available + 0.5) break;
          y += m.height;
          fit++;
        }

        // A heading, or a paragraph too short to leave two lines on each
        // side of the break, moves whole to the next page.
        final splittable = !heading && total >= 4 && fit >= 2 && available > 0;
        if (!splittable && items.isNotEmpty) {
          painter.dispose();
          flush();
          continue;
        }

        final int shown;
        if (splittable) {
          shown = total - fit < 2 ? total - 2 : fit;
        } else {
          shown = total <= 1 ? total : math.max(1, math.min(fit, total - 1));
        }
        final cut = shown >= total
            ? -1
            : _cutOffset(painter, shown, metrics, indent, text.length);
        if (cut <= 0 || cut >= text.length) {
          // Nothing to split, and a page of its own: show it and move on.
          items.add(item(math.min(painter.height + tail, spec.height)));
          painter.dispose();
          flush(keepHeadingWithNext: false);
          break;
        }
        final shownHeight = metrics
            .take(shown)
            .fold<double>(0, (a, m) => a + m.height);
        painter.dispose();
        items.add(item(shownHeight, lines: shown));
        flush(keepHeadingWithNext: false);
        final rest = text.substring(cut);
        consumed += cut + (rest.length - rest.trimLeft().length);
        text = rest.trimLeft();
        continuation = true;
      }
      if (++processed % 24 == 0) {
        await Future<void>.delayed(Duration.zero);
        if (isCancelled?.call() ?? false) return const [];
      }
    }
    flush(keepHeadingWithNext: false);
    return pages;
  }

  static BookPageItem _asFirst(BookPageItem item) => BookPageItem(
    kind: item.kind,
    text: item.text,
    sourceStart: item.sourceStart,
    indent: item.indent,
    topGap: 0,
    height: item.height,
    lines: item.lines,
    italics: item.italics,
  );

  /// Character offset where line [shown] + 1 begins.
  static int _cutOffset(
    TextPainter painter,
    int shown,
    List<LineMetrics> metrics,
    bool indent,
    int length,
  ) {
    final y = metrics.take(shown).fold<double>(0, (a, m) => a + m.height);
    final position = painter.getPositionForOffset(Offset(0, y + 1));
    return (position.offset - (indent ? 1 : 0)).clamp(0, length);
  }

  /// Approximate offset in the book text of [consumed] collapsed characters
  /// into [block]. Whitespace is the only difference, so the error is small.
  static int _source(BookBlock block, int consumed) {
    if (block.text.isEmpty) return block.start;
    final inline = block.inline;
    final rawOffset = inline?.rawOffset(consumed) ?? consumed;
    final rawLength = inline?.rawOffset(block.text.length) ?? block.text.length;
    return block.start + (rawOffset * block.sourceLength / rawLength).floor();
  }

  static double _lineHeight(BookLayoutSpec spec) {
    final p = TextPainter(
      text: TextSpan(text: 'Hg', style: spec.body),
      textDirection: TextDirection.ltr,
      textScaler: spec.textScaler,
    )..layout();
    final h = p.height;
    p.dispose();
    return h;
  }

  /// The painter a page item is measured with. [BookPageText] builds the same
  /// span, so what is measured here is what is drawn.
  static TextPainter painterFor(
    String text,
    BookBlockKind kind,
    bool indent,
    BookLayoutSpec spec, {
    List<BookItalicRange> italics = const [],
  }) {
    return TextPainter(
      text: spanFor(text, kind, indent, spec, italics: italics),
      textDirection: TextDirection.ltr,
      textAlign: alignFor(kind),
      textScaler: spec.textScaler,
    )..setPlaceholderDimensions(
      indent
          ? [
              PlaceholderDimensions(
                size: Size(spec.indentWidth, 1),
                alignment: PlaceholderAlignment.middle,
              ),
            ]
          : const [],
    );
  }

  static TextAlign alignFor(BookBlockKind kind) => switch (kind) {
    BookBlockKind.heading => TextAlign.center,
    BookBlockKind.verse || BookBlockKind.list => TextAlign.left,
    BookBlockKind.paragraph => TextAlign.justify,
  };

  static InlineSpan spanFor(
    String text,
    BookBlockKind kind,
    bool indent,
    BookLayoutSpec spec, {
    List<BookItalicRange> italics = const [],
  }) {
    final style = kind == BookBlockKind.heading ? spec.heading : spec.body;
    var cursor = 0;
    final runs = <InlineSpan>[];
    for (final range in italics) {
      if (range.start > cursor) {
        runs.add(TextSpan(text: text.substring(cursor, range.start)));
      }
      runs.add(
        TextSpan(
          text: text.substring(range.start, range.end),
          style: const TextStyle(fontStyle: FontStyle.italic),
        ),
      );
      cursor = range.end;
    }
    if (cursor < text.length) runs.add(TextSpan(text: text.substring(cursor)));
    return TextSpan(
      style: style,
      children: [
        if (indent)
          WidgetSpan(
            alignment: PlaceholderAlignment.middle,
            child: SizedBox(width: spec.indentWidth, height: 1),
          ),
        ...runs,
      ],
    );
  }
}
