import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'package:lexilingo_app/core/widgets/quick_save_selection_area.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_dialogue_bubble.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/transcript_panel.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:provider/provider.dart';

class _Repo extends Fake implements VocabRepository {}

class _Vocab extends VocabProvider {
  _Vocab()
    : super(
        getWordsUseCase: GetWordsUseCase(_Repo()),
        addWordUseCase: AddWordUseCase(_Repo()),
      );

  @override
  List<VocabularyDeck> get decks => const [
    VocabularyDeck(id: 'a', name: 'Travel', color: '#2196F3'),
    VocabularyDeck(id: 'b', name: 'Business', color: '#2196F3'),
    VocabularyDeck(id: 'c', name: 'Archive', color: '#2196F3'),
  ];

  final additions = <(String, String)>[];

  @override
  Future<DeckAddResult> addWordToDeck(
    String deckId,
    String userVocabularyId,
  ) async {
    additions.add((deckId, userVocabularyId));
    return switch (deckId) {
      'a' => DeckAddResult.added,
      'c' => DeckAddResult.alreadyInDeck,
      _ => DeckAddResult.failed,
    };
  }
}

class _Saver extends Fake implements QuickSaveVocabularyService {
  final calls = <(String, String)>[];
  var pending = Completer<QuickSaveVocabularyResult>();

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
  }) {
    calls.add((word, sourceType));
    return pending.future;
  }
}

QuickSaveVocabularyResult _result({
  bool duplicate = false,
  bool scheduled = false,
  bool created = true,
}) => QuickSaveVocabularyResult(
  normalizedWord: 'resilient',
  vocabularyId: 'v',
  userVocabularyId: 'uv',
  createdNewItem: created && !duplicate,
  alreadyInCollection: duplicate,
  reviewScheduled: scheduled,
);

Future<(_Saver, _Vocab)> _open(
  WidgetTester tester, {
  String source = 'news',
  bool reduced = false,
}) async {
  final service = _Saver();
  final vocab = _Vocab();
  sl.registerSingleton<QuickSaveVocabularyService>(service);
  addTearDown(() => sl.unregister<QuickSaveVocabularyService>());
  addTearDown(vocab.dispose);
  const word = Text('Resilient');
  final host = switch (source) {
    'lexi_chat' => LexiDialogueBubble(
      message: LexiMessage(
        id: 'message',
        role: 'assistant',
        content: 'Resilient',
        timestamp: DateTime(2026),
      ),
    ),
    'podcast' => const TranscriptPanel(
      transcript: 'Resilient',
      isLoading: false,
      sourceReference: 'episode',
    ),
    'topic_chat' => QuickSaveSelectionArea(sourceType: source, child: word),
    _ => QuickSaveLongPress(sourceType: source, child: word),
  };
  await tester.pumpWidget(
    ChangeNotifierProvider<VocabProvider>.value(
      value: vocab,
      child: MaterialApp(
        scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
        theme: ThemeData.dark(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            disableAnimations: reduced,
            textScaler: TextScaler.linear(reduced ? 2 : 1),
          ),
          child: child!,
        ),
        home: Scaffold(body: Center(child: host)),
      ),
    ),
  );
  final text = find.text('Resilient', findRichText: true);
  await tester.longPressAt(tester.getTopLeft(text) + const Offset(12, 10));
  await tester.pumpAndSettle();
  expect(find.byType(BottomSheet), findsOneWidget);
  return (service, vocab);
}

Future<void> _expectNotice(
  WidgetTester tester,
  String key,
  IconData icon,
) async {
  await tester.pumpAndSettle();
  expect(find.byType(BottomSheet), findsNothing);
  expect(find.byType(SnackBar), findsOneWidget);
  expect(find.text(key), findsOneWidget);
  expect(find.byIcon(icon), findsOneWidget);
  expect(FxFrameMonitor.instance.activeEffects, 0);
  AppNotifier.hide();
  await tester.pumpAndSettle();
  expect(find.byType(SnackBar), findsNothing);
}

void main() {
  setUpAll(() => EasyLocalization.logger.enableLevels = []);
  setUp(AppNotifier.resetForTest);
  final save = find.text('vocabulary.saveWord');

  for (final (source, result, message, icon) in [
    ('lexi_chat', _result(), 'savedNewWord', Icons.check_circle_rounded),
    ('topic_chat', _result(), 'savedNewWord', Icons.check_circle_rounded),
    (
      'news',
      _result(duplicate: true),
      'alreadyInVocabulary',
      Icons.info_rounded,
    ),
    (
      'podcast',
      _result(duplicate: true, scheduled: true),
      'resavedForReview',
      Icons.check_circle_rounded,
    ),
    (
      'course_lesson',
      _result(created: false),
      'savedWord',
      Icons.check_circle_rounded,
    ),
  ]) {
    testWidgets('$source confirms $message once after dismissal', (
      tester,
    ) async {
      final (service, _) = await _open(tester, source: source);
      await tester.tap(save);
      await tester.tap(save);
      await tester.pump();
      expect(service.calls, [('resilient', source)]);
      expect(find.byType(SnackBar), findsNothing);
      service.pending.complete(result);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 40));
      expect(
        find.byType(FxPop),
        message == 'alreadyInVocabulary' ? findsNothing : findsOneWidget,
      );
      await _expectNotice(tester, 'vocabulary.$message', icon);
    });
  }

  for (final partial in [false, true]) {
    testWidgets('deck result is one notice, partial=$partial', (tester) async {
      final (service, vocab) = await _open(tester);
      await tester.tap(find.text('Travel'));
      if (partial) await tester.tap(find.text('Business'));
      await tester.tap(save);
      service.pending.complete(_result());
      await _expectNotice(
        tester,
        partial
            ? 'vocabulary.savedToCollections · vocabulary.addToDeckFailed'
            : 'vocabulary.savedToCollections',
        partial ? Icons.warning_amber_rounded : Icons.check_circle_rounded,
      );
      expect(vocab.additions, [('a', 'uv'), if (partial) ('b', 'uv')]);
    });
  }

  testWidgets('a deck that already holds the word says so, not "saved"', (
    tester,
  ) async {
    final (service, vocab) = await _open(tester);
    await tester.tap(find.text('Archive'));
    await tester.tap(save);
    service.pending.complete(_result(duplicate: true));
    await _expectNotice(
      tester,
      'vocabulary.alreadyInCollections',
      Icons.info_rounded,
    );
    expect(vocab.additions, [('c', 'uv')]);
  });

  testWidgets('failed save stays inline and can be retried without motion', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(320, 640);
    addTearDown(tester.view.reset);
    final (service, _) = await _open(tester, reduced: true);
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pump();
    expect(find.byType(AppLoader), findsNothing);
    service.pending.completeError(StateError('offline'));
    await tester.pumpAndSettle();
    expect(find.text('vocabulary.saveWordFailed'), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    service.pending = Completer<QuickSaveVocabularyResult>();
    await tester.ensureVisible(save);
    await tester.tap(save);
    service.pending.complete(_result());
    await _expectNotice(
      tester,
      'vocabulary.savedNewWord',
      Icons.check_circle_rounded,
    );
    expect(service.calls.length, 2);
  });

  testWidgets(
    'a covering dialog cannot swallow success or be popped by the save',
    (tester) async {
      final (service, _) = await _open(tester);
      await tester.tap(save);
      await tester.pump();
      final sheet = tester.element(find.byType(BottomSheet));
      showDialog<void>(
        context: sheet,
        builder: (context) => AlertDialog(
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('close overlay'),
            ),
          ],
        ),
      );
      await tester.pump(const Duration(milliseconds: 300));
      service.pending.complete(_result());
      await tester.pumpAndSettle();
      expect(find.text('close overlay'), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
      await tester.tap(find.text('close overlay'));
      await _expectNotice(
        tester,
        'vocabulary.savedNewWord',
        Icons.check_circle_rounded,
      );
    },
  );

  testWidgets('late response during reverse transition cannot pop the host', (
    tester,
  ) async {
    final (service, _) = await _open(tester);
    await tester.tap(save);
    await tester.pump();
    await tester.binding.handlePopRoute();
    service.pending.complete(_result());
    await tester.pumpAndSettle();
    expect(find.text('Resilient'), findsOneWidget);
    expect(find.byType(BottomSheet), findsNothing);
    expect(find.byType(SnackBar), findsNothing);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('reset while saving drops stale feedback and deck writes', (
    tester,
  ) async {
    final (service, vocab) = await _open(tester);
    await tester.tap(find.text('Travel'));
    await tester.tap(save);
    vocab.reset();
    service.pending.complete(_result());
    await tester.pump();
    await tester.pumpAndSettle();
    expect(vocab.additions, isEmpty);
    expect(find.byType(BottomSheet), findsNothing);
    expect(find.byType(SnackBar), findsNothing);
    expect(find.byType(FxPop), findsNothing);
  });
}
