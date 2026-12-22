import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/services/app_navigation_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

enum AppNoticeKind { success, error, info, warning }

typedef AppNoticeController =
    ScaffoldFeatureController<SnackBar, SnackBarClosedReason>;

/// The one place a transient message is shown. Works without a [BuildContext]
/// through [scaffoldMessengerKey], which `MaterialApp` owns, so a notice raised
/// after an `await` or from a provider cannot hit a dead context.
abstract final class AppNotifier {
  static final scaffoldMessengerKey = GlobalKey<ScaffoldMessengerState>();

  static const errorDuration = Duration(seconds: 5);
  static const warningDuration = Duration(seconds: 4);
  static const successDuration = Duration(seconds: 3);
  static const infoDuration = Duration(seconds: 3);
  static const actionMinDuration = Duration(seconds: 6);
  static const enterDuration = Duration(milliseconds: 200);
  static const _maxWidth = 480.0;
  static const _repeatWindow = Duration(milliseconds: 800);

  static String? _lastKey;
  static DateTime? _lastShownAt;
  static AppNoticeController? _current;
  static bool _currentHasAction = false;

  static AppNoticeController? success(
    Object message, {
    String? actionLabel,
    VoidCallback? onAction,
    Duration? duration,
    bool queue = false,
    Widget Function(Widget icon)? iconBuilder,
  }) => _show(
    AppNoticeKind.success,
    message,
    actionLabel,
    onAction,
    duration,
    queue,
    iconBuilder: iconBuilder,
  );

  static AppNoticeController? error(
    Object message, {
    String? actionLabel,
    VoidCallback? onAction,
    Duration? duration,
    bool queue = false,
  }) => _show(
    AppNoticeKind.error,
    message,
    actionLabel,
    onAction,
    duration,
    queue,
  );

  static AppNoticeController? info(
    Object message, {
    String? actionLabel,
    VoidCallback? onAction,
    Duration? duration,
    bool queue = false,
  }) => _show(
    AppNoticeKind.info,
    message,
    actionLabel,
    onAction,
    duration,
    queue,
  );

  static AppNoticeController? warning(
    Object message, {
    String? actionLabel,
    VoidCallback? onAction,
    Duration? duration,
    bool queue = false,
  }) => _show(
    AppNoticeKind.warning,
    message,
    actionLabel,
    onAction,
    duration,
    queue,
  );

  static void hide() => scaffoldMessengerKey.currentState
      ?.removeCurrentSnackBar(reason: SnackBarClosedReason.hide);

  static Duration defaultDuration(
    AppNoticeKind kind, {
    bool hasAction = false,
  }) {
    final base = switch (kind) {
      AppNoticeKind.error => errorDuration,
      AppNoticeKind.warning => warningDuration,
      AppNoticeKind.success => successDuration,
      AppNoticeKind.info => infoDuration,
    };
    return hasAction && base < actionMinDuration ? actionMinDuration : base;
  }

  @visibleForTesting
  static void resetForTest() {
    _lastKey = null;
    _lastShownAt = null;
    _current = null;
    _currentHasAction = false;
  }

  /// Deliver feedback inside a nested MaterialApp without dismissing a
  /// pending learner notice or moving it into a different navigator.
  static void local(BuildContext context, AppNoticeKind kind, String message) {
    if (!context.mounted || message.trim().isEmpty) return;
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    messenger.showSnackBar(
      buildSnackBar(
        context,
        kind: kind,
        message: message,
        duration: defaultDuration(kind, hasAction: false),
      ),
      snackBarAnimationStyle: animationStyle(context),
    );
  }

  static AppNoticeController? _show(
    AppNoticeKind kind,
    Object message,
    String? actionLabel,
    VoidCallback? onAction,
    Duration? duration,
    bool queue, {
    Widget Function(Widget icon)? iconBuilder,
  }) {
    final messenger = scaffoldMessengerKey.currentState;
    if (messenger == null) return null;
    final text = message is UiText ? message.resolve() : message.toString();
    if (text.trim().isEmpty) return null;

    final key = '${kind.name}|$text|${actionLabel ?? ''}';
    final now = DateTime.now();
    if (actionLabel == null &&
        _lastKey == key &&
        _lastShownAt != null &&
        now.difference(_lastShownAt!) < _repeatWindow) {
      return null;
    }
    _lastKey = key;
    _lastShownAt = now;

    final context =
        AppNavigationService.navigatorKey.currentContext ?? messenger.context;
    final hasAction = actionLabel != null && onAction != null;
    final bar = buildSnackBar(
      context,
      kind: kind,
      iconBuilder: iconBuilder,
      message: text,
      actionLabel: hasAction ? actionLabel : null,
      onAction: hasAction ? onAction : null,
      duration: duration ?? defaultDuration(kind, hasAction: hasAction),
    );
    // A notice with an action (Undo) is not swept away by an unrelated one;
    // that one waits its turn. Another actionable notice does replace it.
    // `queue` asks to wait behind whatever is showing, action or not.
    final queued = queue ? _current != null : _currentHasAction && !hasAction;
    if (!queued) {
      messenger
        ..clearSnackBars()
        ..removeCurrentSnackBar(reason: SnackBarClosedReason.hide);
    }
    final controller = messenger.showSnackBar(
      bar,
      snackBarAnimationStyle: animationStyle(context),
    );
    if (queued) return controller;
    _current = controller;
    _currentHasAction = hasAction;
    controller.closed.whenComplete(() {
      if (identical(_current, controller)) {
        _current = null;
        _currentHasAction = false;
      }
    });
    return controller;
  }

  @visibleForTesting
  static AnimationStyle animationStyle(BuildContext context) =>
      (MediaQuery.maybeOf(context)?.disableAnimations ?? false)
      ? AnimationStyle.noAnimation
      : AnimationStyle(
          duration: enterDuration,
          reverseDuration: enterDuration,
          curve: Curves.easeOutCubic,
          reverseCurve: Curves.easeInCubic,
        );

  @visibleForTesting
  static SnackBar buildSnackBar(
    BuildContext context, {
    required AppNoticeKind kind,
    required String message,
    required Duration duration,
    Widget Function(Widget icon)? iconBuilder,
    String? actionLabel,
    VoidCallback? onAction,
  }) {
    final scheme = Theme.of(context).colorScheme;
    final status = context.status;
    final media = MediaQuery.maybeOf(context);

    final (container, onContainer, accent, icon) = switch (kind) {
      AppNoticeKind.success => (
        status.successContainer,
        status.onSuccessContainer,
        status.success,
        Icons.check_circle_rounded,
      ),
      AppNoticeKind.error => (
        scheme.errorContainer,
        scheme.onErrorContainer,
        scheme.error,
        Icons.error_rounded,
      ),
      AppNoticeKind.warning => (
        status.warningContainer,
        status.onWarningContainer,
        status.warning,
        Icons.warning_amber_rounded,
      ),
      AppNoticeKind.info => (
        status.infoContainer,
        scheme.onSurface,
        status.info,
        Icons.info_rounded,
      ),
    };

    final screenWidth = media?.size.width ?? _maxWidth;
    final width = (screenWidth - AppSpacing.lg * 2).clamp(0.0, _maxWidth);

    final leading = Icon(icon, color: accent, size: 20);
    return SnackBar(
      width: width,
      behavior: SnackBarBehavior.floating,
      backgroundColor: container,
      elevation: 3,
      duration: duration,
      persist: false,
      shape: RoundedRectangleBorder(
        borderRadius: AppRadius.mdAll,
        side: BorderSide(color: accent.withValues(alpha: 0.5)),
      ),
      showCloseIcon: actionLabel == null,
      closeIconColor: onContainer,
      action: actionLabel == null
          ? null
          : SnackBarAction(
              label: actionLabel,
              textColor: onContainer,
              onPressed: onAction!,
            ),
      content: Semantics(
        liveRegion: true,
        container: true,
        child: Row(
          children: [
            iconBuilder?.call(leading) ?? leading,
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(
                message,
                style: Theme.of(
                  context,
                ).textTheme.bodyMedium?.copyWith(color: onContainer),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
