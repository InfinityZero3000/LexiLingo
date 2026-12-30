import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/ielts/data/datasources/ielts_data_source.dart';
import 'package:lexilingo_app/features/ielts/domain/entities/ielts_entities.dart';
import 'package:lexilingo_app/features/ielts/presentation/pages/ielts_sitting_page.dart';
import 'package:lexilingo_app/features/ielts/presentation/providers/ielts_provider.dart';
import 'package:lexilingo_app/features/voice/data/datasources/voice_remote_datasource.dart';
import 'package:record/record.dart';

class _Recorder extends Fake implements RecordPlatform {
  _Recorder(this.path);
  final String path;

  @override
  Future<void> create(String recorderId) async {}
  @override
  Stream<RecordState> onStateChanged(String recorderId) => const Stream.empty();
  @override
  Future<bool> hasPermission(String recorderId, {bool request = true}) async =>
      true;
  @override
  Future<bool> isRecording(String recorderId) async => false;
  @override
  Future<void> start(
    String recorderId,
    RecordConfig config, {
    required String path,
  }) async {}
  @override
  Future<String?> stop(String recorderId) async => path;
  @override
  Future<void> cancel(String recorderId) async {}
  @override
  Future<void> dispose(String recorderId) async {}
}

class _Voice extends Fake implements VoiceRemoteDataSource {
  final requested = Completer<void>();
  final reply = Completer<Map<String, dynamic>>();

  @override
  Future<Map<String, dynamic>> transcribeAudio({
    required Uint8List audioData,
    required String filename,
    String? language,
  }) {
    requested.complete();
    return reply.future;
  }
}

class _Papers extends IeltsDataSource {
  _Papers() : super(apiClient: ApiClient());

  @override
  Future<IeltsAttemptState> startAttempt(
    String testId, {
    String skillScope = 'full',
  }) async => const IeltsAttemptState(
    attemptId: 'attempt',
    status: 'in_progress',
    skillScope: 'full',
    paper: IeltsPaper(
      sections: [
        IeltsSection(
          skill: IeltsSkill.speaking,
          parts: [
            IeltsPart(
              order: 1,
              partKey: 'speaking_part_1',
              prompt: 'Where do you live?',
            ),
          ],
        ),
        IeltsSection(skill: IeltsSkill.writing, parts: []),
      ],
    ),
  );

  @override
  Future<void> saveAnswers(
    String attemptId,
    Map<String, dynamic> answers, {
    int timeSpentSeconds = 0,
  }) async {}
}

void main() {
  late Directory temp;
  late RecordPlatform original;
  late _Voice voice;
  late IeltsProvider provider;
  const paths = MethodChannel('plugins.flutter.io/path_provider');

  setUp(() {
    temp = Directory.systemTemp.createTempSync('ielts_transcript');
    final file = File('${temp.path}/answer.wav')
      ..writeAsBytesSync(List.filled(4096, 1));
    original = RecordPlatform.instance;
    RecordPlatform.instance = _Recorder(file.path);
    voice = _Voice();
    provider = IeltsProvider(dataSource: _Papers());
    sl.registerFactory<IeltsProvider>(() => provider);
    sl.registerFactory<VoiceRemoteDataSource>(() => voice);
    TestWidgetsFlutterBinding.ensureInitialized();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(paths, (_) async => temp.path);
  });
  tearDown(() async {
    await sl.reset();
    RecordPlatform.instance = original;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(paths, null);
    if (temp.existsSync()) temp.deleteSync(recursive: true);
  });

  Future<void> recordThenOpenWriting(WidgetTester tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: IeltsSittingPage(
          test: IeltsTestSummary(
            id: 'paper',
            title: 'IELTS',
            testType: 'academic',
            skillScope: 'full',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('ielts.recordAnswer'));
    await tester.pumpAndSettle();
    await tester.runAsync(() async {
      await tester.tap(find.text('ielts.stop'));
      await voice.requested.future.timeout(const Duration(seconds: 5));
    });
    await tester.tap(find.byType(ChoiceChip).last);
    await tester.pump(const Duration(seconds: 1));
    expect(find.byType(TextFormField), findsNothing);
  }

  Future<void> transcribe(WidgetTester tester) async {
    await tester.runAsync(() async {
      voice.reply.complete({'text': 'I live by the sea'});
      await Future<void>.delayed(Duration.zero);
    });
    await tester.pumpAndSettle();
  }

  testWidgets('a transcript that arrives in another section is kept', (
    tester,
  ) async {
    await recordThenOpenWriting(tester);
    await transcribe(tester);
    expect(provider.answerFor('speaking_part_1'), 'I live by the sea');

    await tester.tap(find.byType(ChoiceChip).first);
    await tester.pumpAndSettle();
    expect(find.text('I live by the sea'), findsOneWidget);
  });

  testWidgets('a transcript that arrives after coming back fills the field', (
    tester,
  ) async {
    await recordThenOpenWriting(tester);
    await tester.tap(find.byType(ChoiceChip).first);
    await tester.pumpAndSettle();
    await transcribe(tester);
    expect(find.text('I live by the sea'), findsOneWidget);
  });

  testWidgets('a late transcript never replaces what was typed meanwhile', (
    tester,
  ) async {
    await recordThenOpenWriting(tester);
    await tester.tap(find.byType(ChoiceChip).first);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField), 'My own words');
    await transcribe(tester);
    expect(provider.answerFor('speaking_part_1'), 'My own words');
    expect(find.text('My own words'), findsOneWidget);
  });
}
