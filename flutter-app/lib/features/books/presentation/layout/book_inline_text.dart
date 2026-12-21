import 'dart:math' as math;

/// A range in the displayed (marker-free) text, not in the stored book.
typedef BookItalicRange = ({int start, int end});

/// Gutenberg uses paired underscores for emphasis. Keep the original book
/// unchanged so existing bookmarks and saved source offsets remain valid.
class BookInlineText {
  const BookInlineText(this.text, this.italics, this._markers);

  final String text;
  final List<BookItalicRange> italics;
  final List<int> _markers;

  // Do not interpret underscores inside identifiers, repeated underscores,
  // or unmatched delimiters as italics.
  static final _emphasis = RegExp(
    r'(^|[^\p{L}\p{N}_])_(?![\s_])([^_]*?[^\s_])_(?![\p{L}\p{N}_])',
    unicode: true,
  );

  static BookInlineText parse(String raw) {
    if (!raw.contains('_')) return BookInlineText(raw, const [], const []);
    final out = StringBuffer();
    final ranges = <BookItalicRange>[];
    final markers = <int>[];
    var cursor = 0;
    for (final match in _emphasis.allMatches(raw)) {
      final opening = match.start + match.group(1)!.length;
      out.write(raw.substring(cursor, opening));
      final start = out.length;
      final inner = match.group(2)!;
      out.write(inner);
      ranges.add((start: start, end: out.length));
      markers.addAll([opening, match.end - 1]);
      cursor = match.end;
    }
    if (ranges.isEmpty) return BookInlineText(raw, const [], const []);
    out.write(raw.substring(cursor));
    return BookInlineText(out.toString(), ranges, markers);
  }

  static String plain(String text) => parse(text).text;

  /// Map a display boundary back to the normalized text before marker removal.
  int rawOffset(int offset) {
    var raw = offset;
    for (final marker in _markers) {
      if (marker > raw || offset == 0) break;
      raw++;
    }
    return raw;
  }

  static List<BookItalicRange> slice(
    List<BookItalicRange> ranges,
    int start,
    int end,
  ) => [
    for (final range in ranges)
      if (range.start < end && range.end > start)
        (
          start: math.max(range.start, start) - start,
          end: math.min(range.end, end) - start,
        ),
  ];
}
