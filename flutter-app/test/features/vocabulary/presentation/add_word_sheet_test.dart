import 'dart:convert';

import 'package:dartz/dartz.dart' hide State;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/pages/vocab_library_page.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/voice/domain/entities/audio_synthesis.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/tts_settings_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/voice_provider.dart';
import 'package:provider/provider.dart';

class _Repo implements VocabRepository {
  @override
  Future<Either<Failure, void>> removeWord(VocabWord word) async =>
      const Right(null);

  @override
  Future<Either<Failure, void>> addWord(VocabWord word) async =>
      const Right(null);

  @override
  Future<Either<Failure, List<VocabWord>>> getWords() async => const Right([]);
}

class _Vocab extends VocabProvider {
  _Vocab()
    : super(
        getWordsUseCase: GetWordsUseCase(_Repo()),
        addWordUseCase: AddWordUseCase(_Repo()),
      );

  final lookups = <String>[];

  @override
  Future<DictionaryLookupResult> lookupWord(String word) async {
    lookups.add(word);
    return DictionaryLookupResult(
      word: word,
      pronunciation: '/$word/',
      definition: 'meaning of $word',
      partOfSpeech: 'adjective',
      found: true,
    );
  }
}

class _Voice extends ChangeNotifier implements VoiceProvider {
  final spoken = <String>[];

  @override
  Future<AudioSynthesis?> synthesizeAndPlay({required String text}) async {
    spoken.add(text);
    return null;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<(_Vocab, _Voice)> _openSheet(
  WidgetTester tester, {
  ThemeData? theme,
}) async {
  tester.view.physicalSize = const Size(420, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final vocab = _Vocab();
  final voice = _Voice();
  addTearDown(vocab.dispose);
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<VocabProvider>.value(value: vocab),
        ChangeNotifierProvider<VoiceProvider>.value(value: voice),
        ChangeNotifierProvider(create: (_) => TtsSettingsProvider()),
      ],
      child: MaterialApp(theme: theme, home: const VocabLibraryPage()),
    ),
  );
  await tester.pumpAndSettle();
  await tester.tap(find.byIcon(Icons.add_circle).first);
  await tester.pumpAndSettle();
  return (vocab, voice);
}

Finder _field(String label) => find.widgetWithText(TextField, label);

void main() {
  for (final (name, theme) in [
    ('light', ThemeData(colorScheme: const ColorScheme.light())),
    ('dark', ThemeData(colorScheme: const ColorScheme.dark())),
  ]) {
    testWidgets('the save label is readable on the button in $name mode', (
      tester,
    ) async {
      await _openSheet(tester, theme: theme);
      final label = tester.widget<Text>(find.text('vocabulary.saveWord'));
      expect(label.style!.color, theme.colorScheme.onPrimary);
    });
  }

  testWidgets('a pause in the middle of a word is not looked up', (
    tester,
  ) async {
    final (vocab, _) = await _openSheet(tester);
    await tester.enterText(_field('vocabulary.wordLabel'), 'spon');
    await tester.pump(const Duration(milliseconds: 1000));
    await tester.enterText(_field('vocabulary.wordLabel'), 'spontaneous');
    await tester.pump(const Duration(milliseconds: 1300));
    await tester.pumpAndSettle();
    expect(vocab.lookups, ['spontaneous']);
  });

  testWidgets('leaving the word field looks the word up at once', (
    tester,
  ) async {
    final (vocab, _) = await _openSheet(tester);
    await tester.enterText(_field('vocabulary.wordLabel'), 'cat');
    await tester.tap(_field('vocabulary.definition'));
    await tester.pump();
    expect(vocab.lookups, ['cat']);
    await tester.pump(const Duration(seconds: 2));
    expect(vocab.lookups, ['cat']);
  });

  testWidgets('closing the sheet does not look anything up', (tester) async {
    final (vocab, _) = await _openSheet(tester);
    await tester.enterText(_field('vocabulary.wordLabel'), 'spon');
    await tester.tap(find.text('common.cancel'));
    await tester.pumpAndSettle(const Duration(seconds: 2));
    expect(vocab.lookups, isEmpty);
    expect(tester.takeException(), isNull);
  });

  testWidgets('tapping the IPA chip speaks the word', (tester) async {
    final (_, voice) = await _openSheet(tester);
    await tester.enterText(_field('vocabulary.wordLabel'), 'spontaneous');
    await tester.pump(const Duration(milliseconds: 1300));
    await tester.pumpAndSettle();
    await tester.tap(find.text('/spontaneous/'));
    await tester.pumpAndSettle();
    expect(voice.spoken, ['spontaneous']);
  });

  testWidgets('a new word replaces the filled text but not typed text', (
    tester,
  ) async {
    await _openSheet(tester);
    String definition() => tester
        .widget<TextField>(_field('vocabulary.definition'))
        .controller!
        .text;
    Future<void> type(String word) async {
      await tester.enterText(_field('vocabulary.wordLabel'), word);
      await tester.pump(const Duration(milliseconds: 1300));
      await tester.pumpAndSettle();
    }

    await type('spa');
    expect(definition(), 'meaning of spa');
    await type('space');
    expect(definition(), 'meaning of space');
    await tester.enterText(_field('vocabulary.definition'), 'my own');
    await type('spaces');
    expect(definition(), 'my own');
  });

  test('the IPA comes from the same row as the recording', () async {
    final vocab = VocabProvider(
      getWordsUseCase: GetWordsUseCase(_Repo()),
      addWordUseCase: AddWordUseCase(_Repo()),
    );
    addTearDown(vocab.dispose);
    final result = await http.runWithClient(
      () => vocab.lookupWord('spontaneous'),
      () => MockClient(
        (_) async => http.Response.bytes(
          utf8.encode(
            jsonEncode([
              {
                'word': 'spontaneous',
                'phonetics': [
                  {'text': '/spɒnˈteɪ.ni.əs/', 'audio': ''},
                  {'text': '/spɑnˈteɪ.ni.əs/', 'audio': 'https://x/us.mp3'},
                ],
                'meanings': [],
              },
            ]),
          ),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        ),
      ),
    );
    expect(result.pronunciation, '/spɑnˈteɪ.ni.əs/');
    expect(result.audioUrl, 'https://x/us.mp3');
  });
}
