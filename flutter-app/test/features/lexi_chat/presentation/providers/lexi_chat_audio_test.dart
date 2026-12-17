import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:just_audio/just_audio.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/repositories/lexi_chat_repository.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Repository implements LexiChatRepository {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Player implements AudioPlayer {
  String? path;
  List<int>? bytes;
  int plays = 0;
  bool failToLoad = false;
  final started = Completer<void>();
  Completer<void>? playback;

  @override
  Future<Duration?> setFilePath(
    String filePath, {
    Duration? initialPosition,
    bool preload = true,
    dynamic tag,
  }) async {
    path = filePath;
    bytes = await File(filePath).readAsBytes();
    if (failToLoad) throw StateError('decoder failed');
    return null;
  }

  @override
  Future<void> setSpeed(double speed) async {}

  @override
  Future<void> play() async {
    plays++;
    if (!started.isCompleted) started.complete();
    if (playback != null) await playback!.future;
  }

  @override
  Future<void> stop() async => playback?.complete();

  @override
  Future<void> dispose() async {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory temporaryDirectory;
  late _Player player;
  late LexiChatProvider provider;
  const audioBytes = [0x49, 0x44, 0x33, 0x04, 0x00];

  LexiMessage message([String? audio]) => LexiMessage(
    id: 'reply',
    role: 'assistant',
    content: 'Hello',
    timestamp: DateTime(2026),
    audioBase64: audio ?? base64Encode(audioBytes),
  );

  setUp(() async {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    temporaryDirectory = await Directory.systemTemp.createTemp(
      'chat_audio_test_',
    );
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('plugins.flutter.io/path_provider'),
          (_) async => temporaryDirectory.path,
        );
    player = _Player();
    provider = LexiChatProvider(
      repository: _Repository(),
      aiClient: AiApiClient(),
      ttsPlayer: player,
    );
  });

  tearDown(() async {
    provider.dispose();
    await temporaryDirectory.delete(recursive: true);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('plugins.flutter.io/path_provider'),
          null,
        );
  });

  test(
    'native chat plays decoded MP3 file and removes it on completion',
    () async {
      player.playback = Completer<void>();
      final replay = provider.replayAudio(message());
      await player.started.future.timeout(const Duration(seconds: 5));

      expect(player.plays, 1);
      expect(player.path, endsWith('.mp3'));
      expect(player.bytes, audioBytes);
      expect(await File(player.path!).exists(), isTrue);

      player.playback!.complete();
      await replay;
      expect(await File(player.path!).exists(), isFalse);
      expect(await temporaryDirectory.list().toList(), isEmpty);
    },
  );

  test('failed loading also removes temporary audio', () async {
    player.failToLoad = true;
    await provider.replayAudio(message());
    expect(player.bytes, audioBytes);
    expect(player.plays, 0);
    expect(await temporaryDirectory.list().toList(), isEmpty);
  });

  test('malformed audio does not start playback or leave files', () async {
    await provider.replayAudio(message('invalid base64!'));
    expect(player.plays, 0);
    expect(await temporaryDirectory.list().toList(), isEmpty);
  });

  test('leaving chat stops playback and releases its temporary file', () async {
    player.playback = Completer<void>();
    final replay = provider.replayAudio(message());
    await player.started.future.timeout(const Duration(seconds: 5));
    expect(player.plays, 1);
    await provider.stopSpeaking();
    await replay;
    expect(await temporaryDirectory.list().toList(), isEmpty);
    await provider.replayAudio(message());
    expect(player.plays, 1);
  });
}
