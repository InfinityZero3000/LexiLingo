import 'dart:async';

import 'package:flutter/foundation.dart';

/// Coordinates server-confirmed progress changes without depending on pages.
/// A revision also lets the HTTP client discard reads started before a write.
class ProgressRefreshCoordinator extends ChangeNotifier {
  ProgressRefreshCoordinator({
    DateTime Function()? now,
    this.burstPasses = 3,
    this.burstWindow = const Duration(minutes: 1),
  }) : _now = now ?? DateTime.now;

  /// One pass re-reads ~25 endpoints. A review session commits a write per card, and
  /// before this budget it reran the whole pass back to back until the per-IP limiter
  /// answered 429. Writes past the budget are merged into one pass when it frees up.
  final int burstPasses;
  final Duration burstWindow;

  final DateTime Function() _now;
  DateTime? _lastSuccessfulRefresh;
  String? _userId;
  int _sessionEpoch = 0;
  int _revision = 0;
  bool _dirty = false;
  bool _reviewPending = false;
  // Only a batch consisting entirely of ratings can skip course reads.
  bool _reviewsOnly = false;
  Future<void> Function()? _reloadReviews;
  bool get hasPendingReview => _reviewPending;
  Object? _lastError;
  Future<void>? _running;
  Future<void> Function()? _reload;
  bool _disposed = false;
  final List<DateTime> _passStarts = [];
  Timer? _deferred;
  bool _bypassBudget = false;

  int get sessionEpoch => _sessionEpoch;
  int get revision => _revision;
  String? get sessionUserId => _userId;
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
    _reviewsOnly = false;
    _reviewPending = false;
    _lastError = null;
    _lastSuccessfulRefresh = null;
    _cancelDeferred();
    _passStarts.clear();
    _bypassBudget = false;
    // An old run may still finish, but cannot own the new session's state.
    _running = null;
    _notify();
    if (userId != null) unawaited(_start());
  }

  void attach(
    Future<void> Function() reload, {
    Future<void> Function()? reloadReviews,
  }) {
    _reloadReviews = reloadReviews;
    _reload = reload;
    if (_dirty) unawaited(_start());
  }

  void detach() {
    _reload = null;
    _reloadReviews = null;
  }

  void mutationCommitted({required int sessionEpoch, bool review = false}) {
    if (!hasSession || sessionEpoch != _sessionEpoch || _disposed) return;
    _revision++;
    _reviewsOnly = review && (!_dirty || _reviewsOnly);
    _dirty = true;
    if (review) _reviewPending = true;
    if (_deferIfOverBudget()) return;
    // Review writes invalidate in-flight reads immediately. Group only the
    // expensive projection reads, with a fixed window from the first rating.
    // Other mutations, pull-to-refresh and session changes remain immediate.
    if (review && _running == null && _reload != null) {
      _scheduleReload(const Duration(seconds: 1));
      return;
    }
    _cancelDeferred();
    unawaited(_start());
  }

  Duration? _waitForBudget() {
    final now = _now();
    _passStarts.removeWhere((t) => now.difference(t) >= burstWindow);
    if (_passStarts.length < burstPasses) return null;
    return burstWindow - now.difference(_passStarts.first);
  }

  bool _deferIfOverBudget() {
    final wait = _waitForBudget();
    if (wait == null) return false;
    _scheduleReload(wait);
    return true;
  }

  void _scheduleReload(Duration wait) {
    _deferred ??= Timer(wait, () {
      _deferred = null;
      if (_dirty) unawaited(_start());
    });
  }

  void _cancelDeferred() {
    _deferred?.cancel();
    _deferred = null;
  }

  /// Explicit refresh also invalidates reads which were already in flight.
  Future<void> refresh() {
    if (!hasSession || _disposed) return Future<void>.value();
    _revision++;
    _reviewsOnly = false;
    _dirty = true;
    _cancelDeferred();
    _bypassBudget = true;
    return _start();
  }

  /// Browser focus is passive: it must not invalidate reads already running
  /// or fan out to every retained page each time the user switches tabs.
  Future<void> refreshIfStale({Duration maxAge = const Duration(minutes: 2)}) {
    if (!hasSession || _disposed) return Future<void>.value();
    final running = _running;
    if (running != null) return running;
    // The refresh gate owns the retry backoff after a failure. Refocusing the
    // window must not bypass it; explicit refresh and real writes still can.
    if (_lastError != null) return Future<void>.value();
    final last = _lastSuccessfulRefresh;
    if (!_dirty && last != null && _now().difference(last) < maxAge) {
      return Future<void>.value();
    }
    _reviewsOnly = false;
    if (!_dirty) _revision++;
    _dirty = true;
    return _start();
  }

  /// Retry the failed projection without claiming another progress mutation.
  Future<void> retryPending() {
    if (!hasSession || _disposed || !_dirty) return Future<void>.value();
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
      final bypass = _bypassBudget;
      _bypassBudget = false;
      if (!bypass && _deferIfOverBudget()) return;
      _passStarts.add(_now());
      final reviewPass = _reviewsOnly ? _reloadReviews : null;
      _dirty = false;
      _reviewsOnly = false;
      try {
        await (reviewPass ?? _reload!)();
        if (epoch != _sessionEpoch) return;
        _lastError = null;
        if (!_dirty) _reviewPending = false;
        // A rating must not postpone the next full refresh on resume.
        if (reviewPass == null) _lastSuccessfulRefresh = _now();
      } catch (error) {
        if (epoch != _sessionEpoch) return;
        _lastError = error;
        _reviewsOnly = false;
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
    _cancelDeferred();
    detach();
    super.dispose();
  }
}
