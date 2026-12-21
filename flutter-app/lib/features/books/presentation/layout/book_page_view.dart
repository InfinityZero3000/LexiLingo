import 'package:flutter/material.dart';

import 'book_paginator.dart';

/// One lazily-rendered chunk of the continuous reading surface. The same
/// measured heights as the paginator are used, but there are no page margins
/// or folios between chunks.
class BookPageView extends StatelessWidget {
  const BookPageView({
    super.key,
    required this.page,
    required this.spec,
    required this.onLookup,
  });

  final BookScreenPage page;
  final BookLayoutSpec spec;
  final void Function(String word) onLookup;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      for (final item in page.items) ...[
        if (item.topGap > 0) SizedBox(height: item.topGap),
        BookPageText(item: item, spec: spec, onLookup: onLookup),
      ],
    ],
  );
}

/// A paragraph, heading or stanza, drawn from the same span the paginator
/// measured. A paragraph that goes on to the next page is clipped to the
/// lines that belong here.
class BookPageText extends StatelessWidget {
  const BookPageText({
    super.key,
    required this.item,
    required this.spec,
    required this.onLookup,
  });

  final BookPageItem item;
  final BookLayoutSpec spec;
  final void Function(String word) onLookup;

  static final _wordChar = RegExp(r"[A-Za-zÀ-ɏ'’-]");

  String? _wordAt(int offset) {
    final text = item.text;
    if (text.isEmpty) return null;
    var i = offset.clamp(0, text.length - 1);
    if (!_wordChar.hasMatch(text[i]) && i > 0) i--;
    if (!_wordChar.hasMatch(text[i])) return null;
    var start = i;
    var end = i;
    while (start > 0 && _wordChar.hasMatch(text[start - 1])) {
      start--;
    }
    while (end < text.length - 1 && _wordChar.hasMatch(text[end + 1])) {
      end++;
    }
    final word = text
        .substring(start, end + 1)
        .replaceAll('’', "'")
        .replaceAll(RegExp(r"^['-]+|['-]+$"), '');
    return word.length > 2 ? word : null;
  }

  @override
  Widget build(BuildContext context) {
    final span = BookPaginator.spanFor(
      item.text,
      item.kind,
      item.indent,
      spec,
      italics: item.italics,
    );
    Widget paragraph = RichText(
      text: span,
      textAlign: BookPaginator.alignFor(item.kind),
      textScaler: spec.textScaler,
    );
    if (item.lines != null) {
      paragraph = OverflowBox(
        alignment: Alignment.topLeft,
        minHeight: 0,
        maxHeight: double.infinity,
        child: paragraph,
      );
    }
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onLongPressStart: (details) {
        final painter = BookPaginator.painterFor(
          item.text,
          item.kind,
          item.indent,
          spec,
          italics: item.italics,
        )..layout(maxWidth: spec.width);
        final offset = painter
            .getPositionForOffset(details.localPosition)
            .offset;
        painter.dispose();
        final word = _wordAt(offset - (item.indent ? 1 : 0));
        if (word != null) onLookup(word);
      },
      child: SizedBox(
        width: spec.width,
        height: item.height,
        child: ClipRect(child: paragraph),
      ),
    );
  }
}
