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
  static const _autoRetryAfter = Duration(seconds: 3);
  static const _noticeFor = Duration(seconds: 4);

  Timer? _retryTimer;
  bool _retried = false;
  Object? _announced;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.coordinator.addListener(_changed);
    widget.coordinator.attach(_reload);
  }

  void _changed() {
    if (!mounted) return;
    final error = widget.coordinator.lastError;
    if (error == null) {
      _retryTimer?.cancel();
      _retried = false;
      _announced = null;
    } else if (!widget.coordinator.isRefreshing) {
      if (!_retried) {
        // One failed reload is usually a blip; try again before bothering anyone.
        _retried = true;
        _retryTimer?.cancel();
        _retryTimer = Timer(_autoRetryAfter, () {
          if (mounted) unawaited(widget.coordinator.refresh());
        });
      } else if (!identical(_announced, error)) {
        _announced = error;
        WidgetsBinding.instance.addPostFrameCallback((_) => _announce());
      }
    }
    setState(() {});
  }

  void _announce() {
    if (!mounted || widget.coordinator.lastError == null) return;
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    messenger
      ..clearSnackBars()
      ..showSnackBar(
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
