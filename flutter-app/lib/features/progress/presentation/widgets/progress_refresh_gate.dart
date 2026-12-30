import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

import '../../../../core/services/local_cache_service.dart';
import '../../../../core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/di/user_session_sync.dart';

/// Lives above the navigator so a completion on any route updates retained tabs.
class ProgressRefreshGate extends StatefulWidget {
  const ProgressRefreshGate({
    super.key,
    required this.coordinator,
    required this.child,
  });

  final ProgressRefreshCoordinator coordinator;
  final Widget child;

  @override
  State<ProgressRefreshGate> createState() => _ProgressRefreshGateState();
}

class _ProgressRefreshGateState extends State<ProgressRefreshGate>
    with WidgetsBindingObserver {
  // A failed pass may contain dozens of reads. Repeating the whole pass at
  // 3/6/12/24 seconds can exhaust the global per-IP budget by itself.
  static const _firstRetry = Duration(minutes: 1);
  static const _maxRetry = Duration(minutes: 5);
  static const _noticeFor = Duration(seconds: 4);

  Timer? _retryTimer;
  int _failures = 0;
  Object? _seen;
  bool _foreground = true;

  @override
  void initState() {
    super.initState();
    _foreground =
        WidgetsBinding.instance.lifecycleState == null ||
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    WidgetsBinding.instance.addObserver(this);
    widget.coordinator.addListener(_changed);
    widget.coordinator.attach(
      _reload,
      reloadReviews: () => _reload(reviewsOnly: true),
    );
  }

  void _changed() {
    if (!mounted) return;
    final coordinator = widget.coordinator;
    // Any run that starts (resume, mutation, tap) replaces the pending retry.
    if (coordinator.isRefreshing) {
      _retryTimer?.cancel();
      _retryTimer = null;
      return;
    }
    final error = coordinator.lastError;
    if (error == null || !coordinator.hasSession) {
      _retryTimer?.cancel();
      _retryTimer = null;
      _failures = 0;
      _seen = null;
      return;
    }
    if (identical(error, _seen)) return;
    _seen = error;
    _failures++;
    _scheduleRetry();
    // One failed reload is usually a blip; say so from the second in a row.
    if (_failures == 2) {
      WidgetsBinding.instance
        ..addPostFrameCallback((_) => _announce())
        ..ensureVisualUpdate();
    }
  }

  void _scheduleRetry() {
    if (!_foreground || !mounted || _retryTimer?.isActive == true) return;
    final coordinator = widget.coordinator;
    if (!coordinator.hasSession || coordinator.lastError == null) return;
    final backoff = _firstRetry * (1 << (_failures - 1).clamp(0, 7));
    _retryTimer = Timer(backoff > _maxRetry ? _maxRetry : backoff, () {
      _retryTimer = null;
      if (mounted && _foreground) unawaited(coordinator.retryPending());
    });
  }

  void _announce() {
    if (!mounted || widget.coordinator.lastError == null) return;
    // Queued behind whatever another screen shows (an Undo), never replacing it.
    AppNotifier.warning(
      'progress.syncRetry'.tr(),
      actionLabel: 'common.retry'.tr(),
      onAction: () => unawaited(widget.coordinator.refresh()),
      duration: _noticeFor,
      queue: true,
    );
  }

  Future<void> _reload({bool reviewsOnly = false}) async {
    final epoch = widget.coordinator.sessionEpoch;
    // Due cards and cached leaderboards are learner projections too.
    Object? cacheError;
    try {
      await LocalCacheService.instance.clearUserEntries();
    } catch (error) {
      cacheError = error;
    }
    if (!mounted || epoch != widget.coordinator.sessionEpoch) return;
    await UserSessionSync.refreshProgress(context, reviewsOnly: reviewsOnly);
    if (cacheError != null) {
      throw StateError('Progress cache invalidation failed');
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    if (!_foreground) {
      _retryTimer?.cancel();
      _retryTimer = null;
      return;
    }
    if (widget.coordinator.lastError != null) {
      _scheduleRetry();
    } else {
      unawaited(widget.coordinator.refreshIfStale());
    }
  }

  @override
  void dispose() {
    _retryTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    widget.coordinator.removeListener(_changed);
    widget.coordinator.detach();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
