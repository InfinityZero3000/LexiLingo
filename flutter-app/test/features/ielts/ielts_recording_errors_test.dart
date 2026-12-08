import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/ielts/data/datasources/ielts_data_source.dart';
import 'package:lexilingo_app/features/ielts/domain/entities/ielts_entities.dart';
import 'package:lexilingo_app/features/ielts/presentation/pages/ielts_sitting_page.dart';
import 'package:lexilingo_app/features/ielts/presentation/providers/ielts_provider.dart';
import 'package:record/record.dart';

class _RecordPlatform extends Fake implements RecordPlatform {
  bool permission = true;
  bool recording = false;
  bool failToStart = false;
  bool failToStop = false;
  int startCount = 0;

  @override
  Future<void> create(String recorderId) async {}
  @override
  Stream<RecordState> onStateChanged(String recorderId) => const Stream.empty();
  @override
  Future<bool> hasPermission(String recorderId, {bool request = true}) async =>
      permission;
  @override
  Future<bool> isRecording(String recorderId) async => recording;
  @override
  Future<void> start(
    String recorderId,
    RecordConfig config, {
    required String path,
  }) async {
    startCount++;
    if (failToStart) throw StateError('Browser recorder failed');
    recording = true;
  }

  @override
  Future<String?> stop(String recorderId) async {
    if (failToStop) throw StateError('Browser stop failed');
    recording = false;
    return '/nonexistent-ielts-recording.wav';
  }

  @override
  Future<void> cancel(String recorderId) async => recording = false;

  @override
  Future<void> dispose(String recorderId) async {}
}

class _DataSource extends IeltsDataSource {
  _DataSource() : super(apiClient: ApiClient());
  @override
  Future<IeltsAttemptState> startAttempt(
    String testId, {
    String skillScope = 'full',
  }) async {
    return const IeltsAttemptState(
      attemptId: 'attempt-speaking',
      status: 'in_progress',
      skillScope: 'speaking',
      paper: IeltsPaper(
        sections: [
          IeltsSection(
            skill: IeltsSkill.speaking,
            parts: [
              IeltsPart(
                order: 1,
                partKey: 'speaking_part_1',
                prompt: 'Describe your hometown.',
              ),
            ],
          ),
        ],
      ),
    );
  }

  @override
  Future<void> saveAnswers(
    String attemptId,
    Map<String, dynamic> answers, {
    int timeSpentSeconds = 0,
  }) async {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late RecordPlatform original;
  late _RecordPlatform recorder;
  setUp(() {
    original = RecordPlatform.instance;
    recorder = _RecordPlatform();
    RecordPlatform.instance = recorder;
    sl.registerFactory<IeltsProvider>(
      () => IeltsProvider(dataSource: _DataSource()),
    );
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('plugins.flutter.io/path_provider'),
          (_) async => '/temporary',
        );
  });
  tearDown(() async {
    await sl.reset();
    RecordPlatform.instance = original;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('plugins.flutter.io/path_provider'),
          null,
        );
  });
  Future<void> openSpeaking(WidgetTester tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: IeltsSittingPage(
          test: IeltsTestSummary(
            id: 'ielts-test',
            title: 'IELTS Speaking',
            testType: 'academic',
            skillScope: 'speaking',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets(
    'denied microphone permission explains settings and lets the learner retry',
    (tester) async {
      recorder.permission = false;
      await openSpeaking(tester);
      await tester.tap(find.text('ielts.recordAnswer'));
      await tester.pumpAndSettle();
      expect(find.text('voice.micPermissionSettings'), findsOneWidget);
      expect(recorder.startCount, 0);
      expect(
        tester
            .widget<ButtonStyleButton>(
              find
                  .ancestor(
                    of: find.text('ielts.recordAnswer'),
                    matching: find.byWidgetPredicate(
                      (w) => w is ButtonStyleButton,
                    ),
                  )
                  .first,
            )
            .onPressed,
        isNotNull,
      );
      expect(find.byType(TextFormField), findsOneWidget);
      recorder.permission = true;
      await tester.tap(find.text('ielts.recordAnswer'));
      await tester.pumpAndSettle();
      expect(find.text('voice.micPermissionSettings'), findsNothing);
      expect(find.text('ielts.stop'), findsOneWidget);
      expect(recorder.startCount, 1);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
    },
  );

  testWidgets('platform start failure is shown and recording can be retried', (
    tester,
  ) async {
    recorder.failToStart = true;
    await openSpeaking(tester);
    await tester.tap(find.text('ielts.recordAnswer'));
    await tester.pumpAndSettle();
    expect(find.text('voice.recordingStartFailed'), findsOneWidget);
    expect(tester.takeException(), isNull);
    expect(
      tester
          .widget<ButtonStyleButton>(
            find
                .ancestor(
                  of: find.text('ielts.recordAnswer'),
                  matching: find.byWidgetPredicate(
                    (w) => w is ButtonStyleButton,
                  ),
                )
                .first,
          )
          .onPressed,
      isNotNull,
    );
    recorder.failToStart = false;
    await tester.tap(find.text('ielts.recordAnswer'));
    await tester.pumpAndSettle();
    expect(find.text('voice.recordingStartFailed'), findsNothing);
    expect(find.text('ielts.stop'), findsOneWidget);
    expect(recorder.startCount, 2);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpAndSettle();
  });

  testWidgets(
    'platform stop failure resets the recording button for another take',
    (tester) async {
      await openSpeaking(tester);
      await tester.tap(find.text('ielts.recordAnswer'));
      await tester.pumpAndSettle();
      expect(find.text('ielts.stop'), findsOneWidget);
      recorder.failToStop = true;
      await tester.tap(find.text('ielts.stop'));
      await tester.pumpAndSettle();
      expect(find.text('voice.recordingStopFailed'), findsOneWidget);
      expect(find.text('ielts.stop'), findsNothing);
      expect(
        tester
            .widget<ButtonStyleButton>(
              find
                  .ancestor(
                    of: find.text('ielts.recordAnswer'),
                    matching: find.byWidgetPredicate(
                      (w) => w is ButtonStyleButton,
                    ),
                  )
                  .first,
            )
            .onPressed,
        isNotNull,
      );
      expect(tester.takeException(), isNull);
      recorder.failToStop = false;
      await tester.tap(find.text('ielts.recordAnswer'));
      await tester.pumpAndSettle();
      expect(find.text('ielts.stop'), findsOneWidget);
      expect(recorder.startCount, 2);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
    },
  );
}
