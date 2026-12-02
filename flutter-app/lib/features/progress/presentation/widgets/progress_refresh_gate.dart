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
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.coordinator.addListener(_changed);
    widget.coordinator.attach(_reload);
  }

  void _changed() {
    if (mounted) setState(() {});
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
    WidgetsBinding.instance.removeObserver(this);
    widget.coordinator.removeListener(_changed);
    widget.coordinator.detach();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Column(
    children: [
      if (widget.coordinator.lastError != null)
        SafeArea(
          bottom: false,
          child: MaterialBanner(
            content: Text('progress.syncRetry'.tr()),
            actions: [
              TextButton(
                onPressed: widget.coordinator.isRefreshing
                    ? null
                    : () => widget.coordinator.refresh(),
                child: Text('common.retry'.tr()),
              ),
            ],
          ),
        ),
      Expanded(
        child: widget.coordinator.lastError != null
            ? MediaQuery.removePadding(
                context: context,
                removeTop: true,
                child: widget.child,
              )
            : widget.child,
      ),
    ],
  );
}
