import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/quick_save_word_sheet.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// Adds a "Save Word" item to text selection context menu.
class QuickSaveSelectionArea extends StatefulWidget {
  final Widget child;
  final String sourceType;
  final String? sourceReference;
  final String? contextSentence;
  final bool requireSingleWord;

  const QuickSaveSelectionArea({
    super.key,
    required this.child,
    required this.sourceType,
    this.sourceReference,
    this.contextSentence,
    this.requireSingleWord = true,
  });

  @override
  State<QuickSaveSelectionArea> createState() => _QuickSaveSelectionAreaState();
}

class _QuickSaveSelectionAreaState extends State<QuickSaveSelectionArea> {
  String _selectedText = '';

  @override
  Widget build(BuildContext context) {
    final hostContext = context;

    return SelectionArea(
      onSelectionChanged: (selectedContent) {
        _selectedText = selectedContent?.plainText ?? '';
      },
      contextMenuBuilder: (context, selectableRegionState) {
        final buttonItems = List<ContextMenuButtonItem>.from(
          selectableRegionState.contextMenuButtonItems,
        );

        buttonItems.insert(
          0,
          ContextMenuButtonItem(
            label: 'vocabulary.saveWord'.tr(),
            onPressed: () {
              final word = _extractCandidateWord(
                _selectedText,
                requireSingleWord: widget.requireSingleWord,
              );

              ContextMenuController.removeAny();

              if (word == null) {
                AppNotifier.warning('vocabulary.selectOneWord'.tr());
                return;
              }

              showQuickSaveWordSheet(
                hostContext,
                word: word,
                sourceType: widget.sourceType,
                sourceReference: widget.sourceReference,
                contextSentence: widget.contextSentence,
              );
            },
          ),
        );

        return AdaptiveTextSelectionToolbar.buttonItems(
          anchors: selectableRegionState.contextMenuAnchors,
          buttonItems: buttonItems,
        );
      },
      child: QuickSaveLongPress(
        sourceType: widget.sourceType,
        sourceReference: widget.sourceReference,
        contextSentence: widget.contextSentence,
        child: widget.child,
      ),
    );
  }

  String? _extractCandidateWord(
    String selectedText, {
    required bool requireSingleWord,
  }) {
    final collapsed = selectedText.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (collapsed.isEmpty) return null;

    if (requireSingleWord && collapsed.contains(' ')) {
      return null;
    }

    final candidate = requireSingleWord
        ? collapsed
        : collapsed.split(' ').first;
    return quickSaveCandidate(candidate);
  }
}
