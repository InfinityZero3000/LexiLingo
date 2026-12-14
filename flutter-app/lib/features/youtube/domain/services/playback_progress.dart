/// Counts actual playback time, not the seek position. Checkpoint at most
/// once per quarter of the video, after a meaningful first watch.
class PlaybackProgress {
  int watchedMs = 0;
  double fraction = 0;
  int _checkpoint = -1;
  bool get isSkip => watchedMs > 0 && _checkpoint < 0;

  bool advance(int elapsedMs, int durationMs) {
    if (elapsedMs <= 0) return false;
    watchedMs += elapsedMs;
    if (durationMs > 0) fraction = (watchedMs / durationMs).clamp(0, 1);
    if (watchedMs < 10000 && (watchedMs < 3000 || fraction < .5)) return false;
    final checkpoint = (fraction * 4).floor();
    if (checkpoint <= _checkpoint) return false;
    _checkpoint = checkpoint;
    return true;
  }
}
