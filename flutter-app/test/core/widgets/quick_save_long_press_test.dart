import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'package:lexilingo_app/core/widgets/quick_save_selection_area.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/markdown_message_content.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_dialogue_bubble.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/transcript_panel.dart';
import 'package:provider/provider.dart';

class _Repo extends Fake implements VocabRepository {}

class _Saver extends Fake implements QuickSaveVocabularyService {
  final calls = <List<String?>>[];

  @override
  Future<QuickSaveVocabularyResult> quickSaveWord({
    required String word,
    required String sourceType,
    String? sourceReference,
    String? contextSentence,
    String? definition,
    String? translation,
    String? partOfSpeech,
    String? difficultyLevel,
    bool reviewNow = false,
  }) async {
    calls.add([word, sourceType, sourceReference, contextSentence]);
    return QuickSaveVocabularyResult(
      normalizedWord: word,
      createdNewItem: false,
      alreadyInCollection: false,
      vocabularyId: 'v1',
      userVocabularyId: 'uv1',
    );
  }
}

Future<void> _mount(WidgetTester tester, Widget child) async {
  final repo = _Repo();
  await tester.pumpWidget(
    ChangeNotifierProvider(
      create: (_) => VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
      ),
      child: MaterialApp(
        home: Scaffold(body: Center(child: child)),
      ),
    ),
  );
}

Future<void> _hold(WidgetTester tester, String token) async {
  final finder = find.byWidgetPredicate(
    (w) => w is RichText && w.text.toPlainText().contains(token),
  );
  final paragraph = tester.renderObject<RenderParagraph>(finder);
  final start = paragraph.text.toPlainText().indexOf(token);
  final box = paragraph
      .getBoxesForSelection(
        TextSelection(baseOffset: start, extentOffset: start + token.length),
      )
      .first;
  await tester.longPressAt(paragraph.localToGlobal(box.toRect().center));
  await tester.pumpAndSettle();
}

void main() {
  for (final role in ['assistant', 'user']) {
    testWidgets('Lexi $role bubble opens the word under the finger', (
      tester,
    ) async {
      await _mount(
        tester,
        LexiDialogueBubble(
          message: LexiMessage(
            id: 'message',
            role: role,
            content: 'Try resilient today.',
            timestamp: DateTime(2026),
          ),
        ),
      );
      await _hold(tester, 'resilient');
      expect(find.text('resilient'), findsOneWidget);
    });
  }

  testWidgets('podcast transcript supports long press', (tester) async {
    await _mount(
      tester,
      const TranscriptPanel(
        transcript: 'Suddenly, everything changed.',
        isLoading: false,
        sourceReference: 'episode',
      ),
    );
    await _hold(tester, 'everything');
    expect(find.text('everything'), findsOneWidget);
  });

  testWidgets('holding bold chat text saves once only after confirmation', (
    tester,
  ) async {
    final saver = _Saver();
    sl.registerSingleton<QuickSaveVocabularyService>(saver);
    addTearDown(() => sl.unregister<QuickSaveVocabularyService>());
    const message = 'Try **Resilient** today.';
    await _mount(
      tester,
      const QuickSaveSelectionArea(
        sourceType: 'topic_chat',
        sourceReference: 'message-1',
        contextSentence: message,
        child: MarkdownMessageContent(
          content: message,
          isDark: false,
          selectable: false,
        ),
      ),
    );
    await _hold(tester, 'Resilient');
    expect(find.text('resilient'), findsOneWidget);
    expect(saver.calls, isEmpty);
    await tester.tap(find.text('vocabulary.saveWord'));
    await tester.pumpAndSettle();
    expect(saver.calls, [
      ['resilient', 'topic_chat', 'message-1', message],
    ]);
    expect(find.byType(BottomSheet), findsNothing);
  });

  testWidgets('ordinary article spans support contractions and reject gaps', (
    tester,
  ) async {
    await _mount(
      tester,
      QuickSaveLongPress(
        sourceType: 'news',
        child: RichText(text: const TextSpan(text: 'Thắng    won’t, today.')),
      ),
    );
    await _hold(tester, 'Thắng');
    expect(find.byType(BottomSheet), findsNothing);
    await _hold(tester, '    ');
    expect(find.byType(BottomSheet), findsNothing);
    await _hold(tester, 'won’t');
    expect(find.text("won't"), findsOneWidget);
  });

  testWidgets(
    'caption tap still translates and hold selects only the pressed word',
    (tester) async {
      var taps = 0;
      await _mount(
        tester,
        QuickSaveLongPress(
          sourceType: 'youtube',
          child: Wrap(
            children: [
              const Text('A '),
              GestureDetector(
                onTap: () => taps++,
                child: const Text('well-known! '),
              ),
              const Text('example.'),
            ],
          ),
        ),
      );
      await tester.tap(find.text('well-known! '));
      expect(taps, 1);
      await _hold(tester, 'well-known');
      expect(find.text('well-known'), findsOneWidget);
      expect(taps, 1);
    },
  );
}
