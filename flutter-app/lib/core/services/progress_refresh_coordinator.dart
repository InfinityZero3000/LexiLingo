import 'dart:async';

import 'package:flutter/foundation.dart';

/// Coordinates server-confirmed progress changes without depending on pages.
/// A revision also lets the HTTP client discard reads started before a write.
class ProgressRefreshCoordinator extends ChangeNotifier {
  String? _userId;
  int _sessionEpoch = 0;
  int _revision = 0;
  bool _dirty = false;
  Object? _lastError;
  Future<void>? _running;
  Future<void> Function()? _reload;
  bool _disposed = false;

  int get sessionEpoch => _sessionEpoch;
  int get revision => _revision;
  bool get hasSession => _userId != null;
  bool get needsRefresh => _dirty || _lastError != null;
  bool get isRefreshing => _running != null;
  Object? get lastError => _lastError;

  void setSession(String? userId) {
    if (_userId == userId) return;
    // Signing in from "no session" is not an account change: whatever was
    // already loading used the stored token of this same learner (a cold
    // start loads Home before the session gate reports the user), so it must
    // not be cancelled. Leaving or switching accounts still starts a new epoch.
    final firstSignIn = _userId == null && userId != null;
    _userId = userId;
    if (!firstSignIn) _sessionEpoch++;
    _revision++;
    _dirty = userId != null;
    _lastError = null;
    // An old run may still finish, but cannot own the new session's state.
    _running = null;
    _notify();
    if (userId != null) unawaited(_start());
  }

  void attach(Future<void> Function() reload) {
    _reload = reload;
    if (_dirty) unawaited(_start());
  }

  void detach() => _reload = null;

  void mutationCommitted({required int sessionEpoch}) {
    if (!hasSession || sessionEpoch != _sessionEpoch || _disposed) return;
    _revision++;
    _dirty = true;
    unawaited(_start());
  }

  /// Explicit refresh also invalidates reads which were already in flight.
  Future<void> refresh() {
    if (!hasSession || _disposed) return Future<void>.value();
    _revision++;
    _dirty = true;
    return _start();
  }

  Future<void> _start() {
    if (_disposed || !hasSession || _reload == null) {
      return Future<void>.value();
    }
    final running = _running;
    if (running != null) return running;
    final epoch = _sessionEpoch;
    // Defer execution so concurrent completions share a run, and repository
    // callers can first publish their own completion/result state.
    final run = Future<void>.microtask(() => _drain(epoch));
    _running = run;
    _notify();
    return run.whenComplete(() {
      if (identical(_running, run)) {
        _running = null;
        _notify();
      }
    });
  }

  Future<void> _drain(int epoch) async {
    while (!_disposed && epoch == _sessionEpoch && _dirty && _reload != null) {
      _dirty = false;
      try {
        await _reload!();
        if (epoch != _sessionEpoch) return;
        _lastError = null;
      } catch (error) {
        if (epoch != _sessionEpoch) return;
        _lastError = error;
        _dirty = true;
        // Retry on the next explicit refresh, foreground or mutation.
        return;
      }
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _reload = null;
    super.dispose();
  }
}
