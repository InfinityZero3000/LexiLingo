import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

import 'recording_blob_cleanup.dart'
    if (dart.library.js_interop) 'recording_blob_cleanup_web.dart';

/// Records the same Whisper-compatible format on mobile and in the browser.
class IeltsSpeakingRecorder {
  final AudioRecorder _recorder;
  final http.Client _client;
  final bool _isWeb;
  final Future<String> Function() _temporaryDirectory;
  bool _disposed = false;
  Future<bool>? _starting;
  Future<void>? _disposing;

  static const filename = 'speaking.wav';

  IeltsSpeakingRecorder({
    AudioRecorder? recorder,
    http.Client? client,
    bool? isWeb,
    Future<String> Function()? temporaryDirectory,
  }) : _recorder = recorder ?? AudioRecorder(),
       _client = client ?? http.Client(),
       _isWeb = isWeb ?? kIsWeb,
       _temporaryDirectory =
           temporaryDirectory ??
           (() async => (await getTemporaryDirectory()).path);

  Future<bool> start(String partKey) async {
    if (_disposed) throw StateError('Recorder is disposed');
    if (_starting != null) throw StateError('Recorder is starting');
    final starting = _start(partKey);
    _starting = starting;
    try {
      return await starting;
    } finally {
      _starting = null;
    }
  }

  Future<bool> _start(String partKey) async {
    bool granted;
    try {
      granted = await _recorder.hasPermission();
    } catch (_) {
      if (!_isWeb) rethrow;
      // Some browsers support getUserMedia but not the microphone permission
      // query. start() still requests actual access; this does not bypass it.
      granted = true;
    }
    if (!granted || _disposed) return false;
    final name =
        'ielts_${partKey}_${DateTime.now().microsecondsSinceEpoch}.wav';
    final path = _isWeb ? name : '${await _temporaryDirectory()}/$name';
    if (_disposed) return false;
    await _recorder.start(
      const RecordConfig(
        encoder: AudioEncoder.wav,
        numChannels: 1,
        sampleRate: 16000,
      ),
      path: path,
    );
    return !_disposed;
  }

  Future<Uint8List?> stop() async {
    final String? path;
    try {
      path = await _recorder.stop();
    } catch (_) {
      // A failed stop must not leave capture running behind an idle button.
      try {
        await _recorder.cancel();
      } catch (_) {
        try {
          await dispose();
        } catch (_) {}
      }
      rethrow;
    }
    if (path == null || path.isEmpty) return null;
    final Uint8List bytes;
    if (_isWeb) {
      // record_web returns a blob URL, not a path in the device filesystem.
      try {
        final response = await _client.get(Uri.parse(path));
        if (response.statusCode != 200) {
          throw StateError('Unable to read the browser recording');
        }
        bytes = response.bodyBytes;
      } finally {
        releaseRecordedBlob(path);
      }
    } else {
      bytes = await File(path).readAsBytes();
    }
    if (bytes.isEmpty) throw StateError('Empty recording');
    return bytes;
  }

  Future<void> dispose() {
    _disposed = true;
    return _disposing ??= _dispose();
  }

  Future<void> _dispose() async {
    // A permission prompt or native start can finish after the page is gone.
    // Wait for it before disposing, so it cannot reopen an orphaned microphone.
    try {
      await _starting;
    } catch (_) {}
    try {
      if (await _recorder.isRecording()) {
        final path = await _recorder.stop();
        if (_isWeb && path != null) releaseRecordedBlob(path);
      }
    } finally {
      try {
        await _recorder.dispose();
      } finally {
        _client.close();
      }
    }
  }
}
