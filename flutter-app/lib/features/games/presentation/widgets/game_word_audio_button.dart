import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/features/games/data/services/game_pronunciation_service.dart';

/// One player per route, shared by the words shown on that route.
class GameWordAudio extends ChangeNotifier {
  GamePronunciationService? _service;
  String? _playingWord;

  bool get isPlaying => _playingWord != null;
  bool isPlayingWord(String word) => _playingWord == word;

  Future<bool> play(String word) async {
    if (isPlaying) return true;
    final service = _service ??= sl<GamePronunciationService>();
    _playingWord = word;
    notifyListeners();
    try {
      final remaining = await service.play(
        text: word,
        playsLeft: 1,
        onPlayingChanged: () {},
      );
      return remaining == 0 || !identical(_service, service);
    } finally {
      if (identical(_service, service)) {
        _playingWord = null;
        notifyListeners();
      }
    }
  }

  /// Cancel playback if the player advances to the next word.
  void stop() {
    final service = _service;
    if (service == null) return;
    _service = null;
    unawaited(service.dispose());
    if (_playingWord != null) {
      _playingWord = null;
      notifyListeners();
    }
  }

  @override
  void dispose() {
    final service = _service;
    _service = null;
    if (service != null) unawaited(service.dispose());
    super.dispose();
  }
}

class GameWordAudioButton extends StatelessWidget {
  final GameWordAudio audio;
  final String word;

  const GameWordAudioButton({
    super.key,
    required this.audio,
    required this.word,
  });

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: audio,
      builder: (context, _) => IconButton(
        tooltip: 'games.listenToWord'.tr(),
        icon: audio.isPlayingWord(word)
            ? const SizedBox.square(
                dimension: 18,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : const Icon(Icons.volume_up_outlined),
        onPressed: audio.isPlaying
            ? null
            : () async {
                bool played;
                try {
                  played = await audio.play(word);
                } catch (_) {
                  played = false;
                }
                if (!played && context.mounted) {
                  ScaffoldMessenger.maybeOf(context)?.showSnackBar(
                    SnackBar(content: Text('games.wordAudioUnavailable'.tr())),
                  );
                }
              },
      ),
    );
  }
}
