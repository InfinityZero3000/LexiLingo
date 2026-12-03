import 'package:audio_session/audio_session.dart';
import 'package:flutter/foundation.dart';

/// Puts the shared audio session back on loudspeaker playback before speech.
///
/// Recording (the `record` plugin) switches the iOS session to playAndRecord
/// behind audio_session's back. audio_session still believes its own category
/// is active, so just_audio does not reset it and the next reply plays from
/// the earpiece, close to inaudible. Configuring on every play, not once,
/// undoes whatever a recording left behind.
Future<void> prepareSpokenAudioSession({
  Future<AudioSession> Function()? session,
}) async {
  if (kIsWeb) return;
  try {
    final s = await (session ?? () => AudioSession.instance)();
    await s.configure(const AudioSessionConfiguration.speech());
  } catch (e) {
    // Playback without the right route still beats no playback.
    debugPrint('prepareSpokenAudioSession failed: $e');
  }
}
