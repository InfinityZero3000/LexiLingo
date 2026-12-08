import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/features/ielts/data/services/ielts_speaking_recorder.dart';
import 'package:record/record.dart';

class _Recorder extends Fake implements AudioRecorder {
  bool permission = true;
  bool recording = false;
  bool disposed = false;
  Object? stopError;
  Object? cancelError;
  int cancels = 0;
  String? result;
  Future<bool>? permissionResult;
  Future<void>? startResult;
  RecordConfig? config;
  String? path;

  @override
  Future<bool> hasPermission() async =>
      await (permissionResult ?? Future.value(permission));

  @override
  Future<void> start(RecordConfig config, {required String path}) async {
    this.config = config;
    this.path = path;
    if (startResult != null) await startResult;
    recording = true;
  }

  @override
  Future<String?> stop() async {
    if (stopError != null) throw stopError!;
    recording = false;
    return result;
  }

  @override
  Future<void> cancel() async {
    cancels++;
    if (cancelError != null) throw cancelError!;
    recording = false;
  }

  @override
  Future<bool> isRecording() async => recording;

  @override
  Future<void> dispose() async => disposed = true;
}

class _Client extends MockClient {
  bool closed = false;
  _Client(super.handler);

  @override
  void close() {
    closed = true;
    super.close();
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'web records mono 16k WAV without asking for a filesystem directory',
    () async {
      final recorder = _Recorder();
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        isWeb: true,
        temporaryDirectory: () async =>
            throw StateError('No filesystem on web'),
      );
      addTearDown(service.dispose);

      expect(await service.start('speaking_part_1'), isTrue);
      expect(recorder.config!.encoder, AudioEncoder.wav);
      expect(recorder.config!.sampleRate, 16000);
      expect(recorder.config!.numChannels, 1);
      expect(recorder.path, matches(r'^ielts_speaking_part_1_\d+\.wav$'));
      expect(IeltsSpeakingRecorder.filename, 'speaking.wav');
    },
  );

  test('denied microphone permission does not start recording', () async {
    final recorder = _Recorder()..permission = false;
    final service = IeltsSpeakingRecorder(recorder: recorder, isWeb: true);
    addTearDown(service.dispose);

    expect(await service.start('speaking_part_1'), isFalse);
    expect(recorder.path, isNull);
    expect(recorder.recording, isFalse);
  });

  test('web reads the recorder blob and returns the captured bytes', () async {
    final recorder = _Recorder()
      ..result = 'blob:https://www.lexilingo.me/take-1';
    final client = _Client((request) async {
      expect(request.url.toString(), recorder.result);
      return http.Response.bytes([82, 73, 70, 70, 1, 2, 3], 200);
    });
    final service = IeltsSpeakingRecorder(
      recorder: recorder,
      client: client,
      isWeb: true,
    );
    addTearDown(service.dispose);

    expect(await service.stop(), [82, 73, 70, 70, 1, 2, 3]);
  });

  for (final path in <String?>[null, '']) {
    test(
      'missing recording path $path returns no audio and does not fetch',
      () async {
        final recorder = _Recorder()..result = path;
        final client = _Client(
          (_) async => throw StateError('Must not fetch missing audio'),
        );
        final service = IeltsSpeakingRecorder(
          recorder: recorder,
          client: client,
          isWeb: true,
        );
        addTearDown(service.dispose);
        expect(await service.stop(), isNull);
      },
    );
  }

  test(
    'failed blob fetch is reported rather than sent for transcription',
    () async {
      final recorder = _Recorder()
        ..result = 'blob:https://www.lexilingo.me/take-1';
      final client = _Client((_) async => http.Response('Not found', 404));
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        client: client,
        isWeb: true,
      );
      addTearDown(service.dispose);
      await expectLater(service.stop(), throwsStateError);
    },
  );

  test('empty browser recording is rejected', () async {
    final recorder = _Recorder()
      ..result = 'blob:https://www.lexilingo.me/take-1';
    final client = _Client((_) async => http.Response.bytes([], 200));
    final service = IeltsSpeakingRecorder(
      recorder: recorder,
      client: client,
      isWeb: true,
    );
    addTearDown(service.dispose);
    await expectLater(service.stop(), throwsStateError);
  });

  test(
    'mobile records in the temporary directory and reads the actual file',
    () async {
      final directory = await Directory.systemTemp.createTemp(
        'ielts_recorder_test_',
      );
      addTearDown(() => directory.delete(recursive: true));
      final recorder = _Recorder();
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        isWeb: false,
        temporaryDirectory: () async => directory.path,
        client: _Client(
          (_) async => throw StateError('Mobile must read a file'),
        ),
      );
      addTearDown(service.dispose);
      expect(await service.start('speaking_part_2'), isTrue);
      expect(
        recorder.path,
        startsWith('${directory.path}/ielts_speaking_part_2_'),
      );
      expect(recorder.path, endsWith('.wav'));
      await File(recorder.path!).writeAsBytes([82, 73, 70, 70, 4, 5, 6]);
      recorder.result = recorder.path;
      expect(await service.stop(), [82, 73, 70, 70, 4, 5, 6]);
    },
  );

  test('dispose stops an active recording and closes both resources', () async {
    final recorder = _Recorder()..recording = true;
    final client = _Client((_) async => http.Response('', 200));
    final service = IeltsSpeakingRecorder(
      recorder: recorder,
      client: client,
      isWeb: true,
    );
    await service.dispose();
    expect(recorder.recording, isFalse);
    expect(recorder.disposed, isTrue);
    expect(client.closed, isTrue);
  });

  test(
    'dispose releases resources even if stopping the microphone fails',
    () async {
      final recorder = _Recorder()
        ..recording = true
        ..stopError = StateError('device disconnected');
      final client = _Client((_) async => http.Response('', 200));
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        client: client,
        isWeb: true,
      );
      await expectLater(service.dispose(), throwsStateError);
      expect(recorder.disposed, isTrue);
      expect(client.closed, isTrue);
    },
  );

  test(
    'disposing during a permission prompt never starts microphone capture',
    () async {
      final permission = Completer<bool>();
      final recorder = _Recorder()..permissionResult = permission.future;
      final service = IeltsSpeakingRecorder(recorder: recorder, isWeb: true);
      final starting = service.start('speaking_part_1');
      final disposing = service.dispose();
      permission.complete(true);
      expect(await starting, isFalse);
      await disposing;
      expect(recorder.path, isNull);
      expect(recorder.recording, isFalse);
      expect(recorder.disposed, isTrue);
    },
  );

  test(
    'disposing while a mobile directory resolves cancels microphone start',
    () async {
      final directory = Completer<String>();
      final requestedDirectory = Completer<void>();
      final recorder = _Recorder();
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        isWeb: false,
        temporaryDirectory: () {
          requestedDirectory.complete();
          return directory.future;
        },
      );
      final starting = service.start('speaking_part_1');
      await requestedDirectory.future;
      final disposing = service.dispose();
      directory.complete('/temporary');
      expect(await starting, isFalse);
      await disposing;
      expect(recorder.path, isNull);
      expect(recorder.recording, isFalse);
      expect(recorder.disposed, isTrue);
    },
  );

  test(
    'disposing during plugin start waits and then stops the late capture',
    () async {
      final started = Completer<void>();
      final recorder = _Recorder()..startResult = started.future;
      final client = _Client((_) async => http.Response('', 200));
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        client: client,
        isWeb: true,
      );
      final starting = service.start('speaking_part_1');
      await Future<void>.delayed(Duration.zero);
      expect(recorder.path, isNotNull);
      final disposing = service.dispose();
      expect(recorder.disposed, isFalse);
      started.complete();
      await starting;
      await disposing;
      expect(recorder.recording, isFalse);
      expect(recorder.disposed, isTrue);
      expect(client.closed, isTrue);
    },
  );

  test('a disposed recorder rejects a new recording', () async {
    final recorder = _Recorder();
    final service = IeltsSpeakingRecorder(recorder: recorder, isWeb: true);
    await service.dispose();
    await expectLater(service.start('speaking_part_1'), throwsStateError);
    expect(recorder.path, isNull);
  });

  test(
    'failed stop cancels active capture and permits a fresh recording',
    () async {
      final failure = StateError('Unable to stop device');
      final recorder = _Recorder()
        ..recording = true
        ..stopError = failure;
      final service = IeltsSpeakingRecorder(recorder: recorder, isWeb: true);
      addTearDown(service.dispose);
      await expectLater(service.stop(), throwsA(same(failure)));
      expect(recorder.cancels, 1);
      expect(recorder.recording, isFalse);
      recorder.stopError = null;
      expect(await service.start('speaking_part_1'), isTrue);
      expect(recorder.recording, isTrue);
    },
  );

  test(
    'failed stop and cancel dispose resources and preserve the stop error',
    () async {
      final failure = StateError('Unable to stop device');
      final recorder = _Recorder()
        ..recording = true
        ..stopError = failure
        ..cancelError = StateError('Unable to cancel device');
      final client = _Client((_) async => http.Response('', 200));
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        client: client,
        isWeb: true,
      );
      await expectLater(service.stop(), throwsA(same(failure)));
      expect(recorder.cancels, 1);
      expect(recorder.disposed, isTrue);
      expect(client.closed, isTrue);
      await expectLater(service.start('speaking_part_1'), throwsStateError);
    },
  );

  test(
    'web can start when the browser permission query is unsupported',
    () async {
      final recorder = _Recorder()
        ..permissionResult = Future<bool>.error(
          UnsupportedError('Microphone permissions query is unsupported'),
        );
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        isWeb: true,
        temporaryDirectory: () async =>
            throw StateError('No filesystem on web'),
      );
      addTearDown(service.dispose);

      expect(await service.start('speaking_part_1'), isTrue);
      expect(recorder.recording, isTrue);
      expect(recorder.config!.encoder, AudioEncoder.wav);
      expect(recorder.path, matches(r'^ielts_speaking_part_1_\d+\.wav$'));
    },
  );

  test(
    'native permission probe errors propagate without starting capture',
    () async {
      final error = StateError('Microphone permission service failed');
      final recorder = _Recorder()
        ..permissionResult = Future<bool>.error(error);
      final service = IeltsSpeakingRecorder(
        recorder: recorder,
        isWeb: false,
        temporaryDirectory: () async =>
            throw StateError('Must not request a directory'),
      );
      addTearDown(service.dispose);

      await expectLater(service.start('speaking_part_1'), throwsA(same(error)));
      expect(recorder.recording, isFalse);
      expect(recorder.path, isNull);
    },
  );
}
