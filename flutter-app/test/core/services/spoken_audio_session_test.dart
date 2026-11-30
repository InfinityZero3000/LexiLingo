import 'dart:io';

import 'package:audio_session/audio_session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/spoken_audio_session.dart';

class _RecordingSession implements AudioSession {
  final configured = <AudioSessionConfiguration>[];

  @override
  Future<void> configure(AudioSessionConfiguration configuration) async =>
      configured.add(configuration);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _BrokenSession implements AudioSession {
  @override
  Future<void> configure(AudioSessionConfiguration configuration) =>
      Future.error(StateError('no audio session'));

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  test('every call routes speech to loudspeaker playback, not the earpiece', () async {
    final session = _RecordingSession();
    await prepareSpokenAudioSession(session: () async => session);
    await prepareSpokenAudioSession(session: () async => session);

    // Configured each time: a recording in between resets the category
    // without telling audio_session.
    expect(session.configured, hasLength(2));
    final config = session.configured.last;
    expect(config.avAudioSessionCategory, AVAudioSessionCategory.playback);
    expect(config.avAudioSessionMode, AVAudioSessionMode.spokenAudio);
  });

  test('a session that cannot be configured does not stop playback', () async {
    await expectLater(
      prepareSpokenAudioSession(session: () async => _BrokenSession()),
      completes,
    );
  });

  test('Lexi replies and podcasts configure the session before they play', () {
    String body(String path, String from, String to) {
      final src = File(path).readAsStringSync();
      final start = src.indexOf(from);
      expect(start, isNonNegative, reason: '$from not found in $path');
      return src.substring(start, src.indexOf(to, start) + to.length);
    }

    final lexi = body(
      'lib/features/lexi_chat/presentation/providers/lexi_chat_provider.dart',
      'Future<void> _playTtsAudio(',
      '_ttsPlayer.play()',
    );
    expect(lexi, contains('prepareSpokenAudioSession()'));

    final podcast = body(
      'lib/core/services/podcast_audio_handler.dart',
      'Future<void> play() async',
      '_player.play()',
    );
    expect(podcast, contains('prepareSpokenAudioSession()'));
  });
}
