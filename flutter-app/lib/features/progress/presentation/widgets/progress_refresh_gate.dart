import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';

import '../../../../core/services/local_cache_service.dart';
import '../../../../core/services/progress_refresh_coordinator.dart';
import '../../../auth/presentation/user_session_sync.dart';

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
  static const _firstRetry = Duration(seconds: 3);
  static const _maxRetry = Duration(minutes: 5);
  static const _noticeFor = Duration(seconds: 4);

  Timer? _retryTimer;
  int _failures = 0;
  Object? _seen;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.coordinator.addListener(_changed);
    widget.coordinator.attach(_reload);
  }

  void _changed() {
    if (!mounted) return;
    final coordinator = widget.coordinator;
    // Any run that starts (resume, mutation, tap) replaces the pending retry.
    if (coordinator.isRefreshing) {
      _retryTimer?.cancel();
      return;
    }
    final error = coordinator.lastError;
    if (error == null) {
      _failures = 0;
      _seen = null;
      return;
    }
    if (identical(error, _seen)) return;
    _seen = error;
    _failures++;
    // Keeps retrying, backing off to 5 minutes, so a long outage heals unattended.
    final backoff = _firstRetry * (1 << (_failures - 1).clamp(0, 7));
    _retryTimer?.cancel();
    _retryTimer = Timer(backoff > _maxRetry ? _maxRetry : backoff, () {
      if (mounted) unawaited(coordinator.refresh());
    });
    // One failed reload is usually a blip; say so from the second in a row.
    if (_failures == 2) {
      WidgetsBinding.instance
        ..addPostFrameCallback((_) => _announce())
        ..ensureVisualUpdate();
    }
  }

  void _announce() {
    if (!mounted || widget.coordinator.lastError == null) return;
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    // Queued behind whatever another screen shows (an Undo), never replacing it.
    messenger.showSnackBar(
      SnackBar(
        content: Text('progress.syncRetry'.tr()),
        duration: _noticeFor,
        persist: false,
        behavior: SnackBarBehavior.floating,
        action: SnackBarAction(
          label: 'common.retry'.tr(),
          onPressed: () => unawaited(widget.coordinator.refresh()),
        ),
      ),
    );
  }

  Future<void> _reload() async {
    final epoch = widget.coordinator.sessionEpoch;
    // Due cards and cached leaderboards are learner projections too.
    Object? cacheError;
    try {
      await LocalCacheService.instance.clearUserEntries();
    } catch (error) {
      cacheError = error;
    }
    if (!mounted || epoch != widget.coordinator.sessionEpoch) return;
    await UserSessionSync.refreshProgress(context);
    if (cacheError != null) {
      throw StateError('Progress cache invalidation failed');
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(widget.coordinator.refresh());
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
