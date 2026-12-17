// Opt-in smoke tests with real browser plugins and a synthetic microphone:
// CHROME_EXECUTABLE=<wrapper adding --use-fake-device-for-media-stream and
// --use-fake-ui-for-media-stream> flutter test --platform chrome
// --dart-define=IELTS_BROWSER_MEDIA_SMOKE=true
// --dart-define=IELTS_BROWSER_ASSET_BASE=http://localhost:<asset-port>/ <this file>
// Serve build/unit_test_assets at /assets on that local CORS-enabled asset server.
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:just_audio/just_audio.dart';
import 'package:lexilingo_app/features/ielts/data/services/ielts_speaking_recorder.dart';

import 'support/browser_audio_plugins.dart'
    if (dart.library.js_interop) 'support/browser_audio_plugins_web.dart';

const _enabled = kIsWeb && bool.fromEnvironment('IELTS_BROWSER_MEDIA_SMOKE');

void main() {
  if (_enabled) {
    WidgetsFlutterBinding.ensureInitialized();
    registerBrowserAudioPlugins();
  }
  test('browser decodes and loads a WAV listening source', () async {
    final player = AudioPlayer();
    try {
      final duration = await player.setUrl(
        Uri.dataFromBytes(_silentWav(), mimeType: 'audio/wav').toString(),
      );
      expect(duration, isNotNull);
      expect(duration!.inMilliseconds, greaterThanOrEqualTo(200));
      expect(player.processingState, ProcessingState.ready);
    } finally {
      await player.dispose();
    }
  }, skip: !_enabled);

  test(
    'browser microphone produces readable WAV bytes for transcription',
    () async {
      final recorder = IeltsSpeakingRecorder();
      try {
        expect(await recorder.start('speaking_part_1'), isTrue);
        await Future<void>.delayed(const Duration(milliseconds: 700));
        final bytes = await recorder.stop();
        expect(bytes, isNotNull);
        expect(bytes!.length, greaterThan(44));
        expect(String.fromCharCodes(bytes.sublist(0, 4)), 'RIFF');
        expect(String.fromCharCodes(bytes.sublist(8, 12)), 'WAVE');
        expect(IeltsSpeakingRecorder.filename, endsWith('.wav'));
      } finally {
        await recorder.dispose();
      }
    },
    skip: !_enabled,
  );
}

Uint8List _silentWav() {
  const samples = 4000;
  final bytes = Uint8List(44 + samples * 2);
  final header = ByteData.sublistView(bytes);
  void text(int offset, String value) =>
      bytes.setRange(offset, offset + value.length, value.codeUnits);
  text(0, 'RIFF');
  header.setUint32(4, bytes.length - 8, Endian.little);
  text(8, 'WAVE');
  text(12, 'fmt ');
  header.setUint32(16, 16, Endian.little);
  header.setUint16(20, 1, Endian.little);
  header.setUint16(22, 1, Endian.little);
  header.setUint32(24, 16000, Endian.little);
  header.setUint32(28, 32000, Endian.little);
  header.setUint16(32, 2, Endian.little);
  header.setUint16(34, 16, Endian.little);
  text(36, 'data');
  header.setUint32(40, samples * 2, Endian.little);
  return bytes;
}
