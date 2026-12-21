import 'package:flutter/painting.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/books/presentation/layout/book_paginator.dart';

const _body = TextStyle(fontSize: 16, height: 1.5);
const _heading = TextStyle(
  fontSize: 22,
  height: 1.3,
  fontWeight: FontWeight.w700,
);

BookLayoutSpec _spec({double width = 300, double height = 400}) =>
    BookLayoutSpec(
      width: width,
      height: height,
      body: _body,
      heading: _heading,
      textScaler: TextScaler.noScaling,
    );

String _prose(int words, [String w = 'reading']) =>
    List.filled(words, w).join(' ');

/// Gutenberg breaks every line near 70 characters.
String _hardWrap(String text, [int width = 70]) {
  final out = StringBuffer();
  var line = 0;
  for (final word in text.split(' ')) {
    if (line + word.length > width) {
      out.write('\n');
      line = 0;
    } else if (line > 0) {
      out.write(' ');
      line++;
    }
    out.write(word);
    line += word.length;
  }
  return out.toString();
}

void main() {
  test('long contents lines survive the actual reader parser', () {
    const text =
        'CHAPTER I. Down the Rabbit-Hole and a rather lengthy description\n'
        'CHAPTER II. The Pool of Tears and another long chapter description\n'
        'CHAPTER III. A Caucus-Race';
    final blocks = BookPaginator.parse(text);
    expect(blocks, hasLength(1));
    expect(blocks.single.kind, BookBlockKind.list);
    expect(blocks.single.text, text);
    expect(blocks.single.start, 0);
    expect(blocks.single.sourceLength, text.length);
    expect(BookPaginator.chapters(blocks), isEmpty);
  });

  test('paired underscores become styled ranges, not stored text changes', () {
    const source =
        'He read _The True History_ and _Hamlet_. file_name ___ _open';
    final block = BookPaginator.parse(source).single;
    expect(
      block.text,
      'He read The True History and Hamlet. file_name ___ _open',
    );
    expect(block.sourceLength, source.length);
    final ranges = block.inline!.italics;
    expect(
      ranges.map((range) => block.text.substring(range.start, range.end)),
      ['The True History', 'Hamlet'],
    );
    expect(block.inline!.rawOffset(block.text.length), source.length);
  });

  test(
    'italic ranges survive a continuation and share the painter span',
    () async {
      final blocks = BookPaginator.parse(
        'Start _${_prose(200, 'italic')}_ end.',
      );
      final spec = _spec(height: 140);
      final pages = await BookPaginator.paginate(blocks, spec);
      expect(pages.length, greaterThan(2));
      final item = pages[1].items.first;
      expect(item.indent, isFalse);
      expect(item.italics.first.start, 0);
      final span =
          BookPaginator.spanFor(
                item.text,
                item.kind,
                item.indent,
                spec,
                italics: item.italics,
              )
              as TextSpan;
      expect(span.toPlainText(), item.text);
      expect(
        span.children!.whereType<TextSpan>().first.style?.fontStyle,
        FontStyle.italic,
      );
    },
  );

  group('parse', () {
    test('joins hard-wrapped lines and splits on blank lines', () {
      final text =
          '${_hardWrap(_prose(40))}\n\n${_hardWrap(_prose(30, 'again'))}';
      final blocks = BookPaginator.parse(text);

      expect(blocks, hasLength(2));
      expect(blocks.every((b) => b.kind == BookBlockKind.paragraph), isTrue);
      expect(blocks.first.text, isNot(contains('\n')));
      expect(blocks.first.text, _prose(40));
      expect(blocks.last.start, text.indexOf('again'));
    });

    test('a short unpunctuated line is a heading, a sentence is not', () {
      final blocks = BookPaginator.parse(
        'Chapter II\n\nThe Whale\n\nHe said nothing.\n\n"Yes"\n\nCall me Ishmael',
      );

      expect(blocks.map((b) => b.kind), [
        BookBlockKind.heading,
        BookBlockKind.heading,
        BookBlockKind.paragraph,
        BookBlockKind.paragraph,
        BookBlockKind.heading,
      ]);
    });

    test('a chapter word starts a heading only with a number or alone', () {
      final blocks = BookPaginator.parse(
        'CHAPTER I. Loomings.\n\nPart of the roof had fallen in.\n\nPROLOGUE\n\nPart of it',
      );

      expect(blocks.map((b) => b.kind), [
        BookBlockKind.heading,
        BookBlockKind.paragraph,
        BookBlockKind.heading,
        BookBlockKind.heading,
      ]);
      expect(BookPaginator.chapters(blocks).map((c) => c.title), [
        'CHAPTER I. Loomings.',
        'PROLOGUE',
      ]);
    });

    test('short lines in a stanza keep their breaks', () {
      final blocks = BookPaginator.parse(
        'Two roads diverged in a yellow\n  wood and sorry I could\n  not travel both',
      );

      expect(blocks.single.kind, BookBlockKind.verse);
      expect(blocks.single.text.split('\n'), hasLength(3));
    });
  });

  group('paginate', () {
    late List<BookBlock> blocks;

    setUp(() {
      final b = StringBuffer();
      for (var c = 1; c <= 4; c++) {
        b.write('Chapter $c\n\n');
        for (var p = 0; p < 9; p++) {
          b.write('${_hardWrap(_prose(55 + p * 7, 'word$p'))}\n\n');
        }
      }
      blocks = BookPaginator.parse(b.toString());
    });

    test('no page is taller than the screen', () async {
      final spec = _spec();
      final pages = await BookPaginator.paginate(blocks, spec);

      expect(pages.length, greaterThan(4));
      for (final page in pages) {
        final used = page.items.fold<double>(
          0,
          (sum, i) => sum + i.topGap + i.height,
        );
        expect(used, lessThanOrEqualTo(spec.height + 1));
      }
    });

    test('a heading is never the last thing on a page', () async {
      final pages = await BookPaginator.paginate(blocks, _spec());

      for (final page in pages.take(pages.length - 1)) {
        expect(page.items.last.kind, isNot(BookBlockKind.heading));
      }
    });

    test(
      'a split paragraph keeps two lines on each side of the break',
      () async {
        final spec = _spec();
        final pages = await BookPaginator.paginate(blocks, spec);
        final lineHeight = 16 * 1.5;

        var splits = 0;
        for (var i = 0; i < pages.length; i++) {
          final item = pages[i].items.last;
          if (item.lines == null) continue;
          splits++;
          expect(item.lines, greaterThanOrEqualTo(2));
          final painter = BookPaginator.painterFor(
            item.text,
            item.kind,
            item.indent,
            spec,
          )..layout(maxWidth: spec.width);
          final total = painter.computeLineMetrics().length;
          expect(total - item.lines!, greaterThanOrEqualTo(2));
          expect(item.height, closeTo(item.lines! * lineHeight, 1));
          // The next page opens with the rest of the same paragraph.
          final next = pages[i + 1].items.first;
          expect(next.indent, isFalse);
          expect(item.text.endsWith(next.text), isTrue);
        }
        expect(splits, greaterThan(0));
      },
    );

    test('pages start in reading order and cover the whole book', () async {
      final pages = await BookPaginator.paginate(blocks, _spec());
      final starts = pages.map((p) => p.sourceStart).toList();

      expect(starts.first, blocks.first.start);
      expect(starts, orderedEquals([...starts]..sort()));
      expect(starts.toSet(), hasLength(starts.length));
    });

    test('a smaller screen or a bigger face gives more pages', () async {
      final base = await BookPaginator.paginate(blocks, _spec());
      final short = await BookPaginator.paginate(blocks, _spec(height: 260));
      final narrow = await BookPaginator.paginate(blocks, _spec(width: 220));

      expect(short.length, greaterThan(base.length));
      expect(narrow.length, greaterThan(base.length));
    });

    test('a layout abandoned half way returns nothing', () async {
      final pages = await BookPaginator.paginate(
        blocks,
        _spec(),
        isCancelled: () => true,
      );

      expect(pages, isEmpty);
    });

    test('text taller than a page on its own still makes progress', () async {
      final pages = await BookPaginator.paginate(
        BookPaginator.parse(_prose(900)),
        _spec(height: 90),
      );

      expect(pages.length, greaterThan(1));
    });
  });
}
