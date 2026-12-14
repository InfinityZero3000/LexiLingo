import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:lexilingo_app/core/widgets/quick_save_word_sheet.dart';

// Keep English contractions and compounds, including typographic punctuation.
// Unicode boundaries prevent saving only the ASCII portion of a foreign word.
final _token = RegExp(
  r"[\p{L}\p{M}0-9]+(?:['’‐‑-][\p{L}\p{M}0-9]+)*",
  unicode: true,
);
final _english = RegExp(r"^[a-z0-9'-]+$");

String? quickSaveCandidate(String text) {
  final tokens = _token.allMatches(text);
  if (tokens.length != 1) return null;
  final word = tokens.single
      .group(0)!
      .toLowerCase()
      .replaceAll('’', "'")
      .replaceAll(RegExp('[‐‑]'), '-');
  return word.length <= 255 &&
          _english.hasMatch(word) &&
          word.contains(RegExp('[a-z]'))
      ? word
      : null;
}

/// Use the rendered paragraph, including its actual line breaks, scaling and
/// inline widgets. No per-word recognizers or duplicate text layout.
class QuickSaveLongPress extends StatelessWidget {
  const QuickSaveLongPress({
    super.key,
    required this.child,
    required this.sourceType,
    this.sourceReference,
    this.contextSentence,
  });

  final Widget child;
  final String sourceType;
  final String? sourceReference;
  final String? contextSentence;

  String? _wordAt(BuildContext context, Offset point) {
    final box = context.findRenderObject() as RenderBox;
    final hits = BoxHitTestResult();
    box.hitTest(hits, position: box.globalToLocal(point));
    for (final hit in hits.path) {
      final paragraph = hit.target;
      if (paragraph is! RenderParagraph) continue;
      final local = paragraph.globalToLocal(point);
      final offset = paragraph.getPositionForOffset(local).offset;
      final text = paragraph.text.toPlainText(includeSemanticsLabels: false);
      for (final match in _token.allMatches(text)) {
        if (match.start > offset) break;
        if (match.end < offset) continue;
        // A caret snaps to the nearest character even in empty space.
        final bounds = paragraph.getBoxesForSelection(
          TextSelection(baseOffset: match.start, extentOffset: match.end),
        );
        if (bounds.any((b) => b.toRect().contains(local))) {
          return quickSaveCandidate(match.group(0)!);
        }
      }
    }
    return null;
  }

  @override
  Widget build(BuildContext context) => GestureDetector(
    excludeFromSemantics: true,
    onLongPressStart: (details) {
      final word = _wordAt(context, details.globalPosition);
      if (word == null) return;
      showQuickSaveWordSheet(
        context,
        word: word,
        sourceType: sourceType,
        sourceReference: sourceReference,
        contextSentence: contextSentence,
      );
    },
    child: child,
  );
}
