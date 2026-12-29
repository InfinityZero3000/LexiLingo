import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/deferred_library.dart';
import 'package:lexilingo_app/core/navigation/reload_app.dart';
import 'package:lexilingo_app/core/utils/app_logger.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';

typedef DeferredLibraryLoader = Future<void> Function();

/// Why a deferred library did not load.
enum DeferredFailure { chunk, network }

/// On the web a failed `loadLibrary` is almost always a chunk that no longer
/// exists after a deploy (or a stale service-worker copy), and the browser's
/// error text cannot tell that from being offline, so the web assumes the
/// chunk. Elsewhere `loadLibrary` never fetches, so a failure is the network.
DeferredFailure classifyDeferredFailure(Object error, {required bool isWeb}) {
  final text = '${error.runtimeType} $error'.toLowerCase();
  const chunkHints = ['deferred', 'chunk', 'part.js', 'dynamically imported'];
  if (chunkHints.any(text.contains)) return DeferredFailure.chunk;
  return isWeb ? DeferredFailure.chunk : DeferredFailure.network;
}

/// Loads a `deferred as` library, then builds the page that lives in it.
///
/// On the web each deferred library is its own JS chunk, fetched here on first
/// use. Production pins chunks by content and retains two earlier releases.
/// Retry transient failures before offering a manual reload for older tabs.
/// Never discard in-progress work by automatically reloading the browser.
class DeferredPage extends StatefulWidget {
  const DeferredPage({
    super.key,
    this.library,
    this.loadLibrary,
    required this.builder,
    this.placeholder,
    this.onSettled,
    this.offerReload = kIsWeb,
    this.onReload = reloadApp,
    this.retryDelay = const Duration(milliseconds: 400),
  }) : assert((library == null) != (loadLibrary == null));

  /// One that has loaded before is built at once, without [placeholder].
  final DeferredLibrary? library;
  final DeferredLibraryLoader? loadLibrary;
  final WidgetBuilder builder;

  /// Shown while loading, instead of a skeleton page.
  final Widget? placeholder;

  /// The page is there, or its library could not be loaded.
  final VoidCallback? onSettled;
  final bool offerReload;
  final VoidCallback onReload;
  final Duration retryDelay;

  @override
  State<DeferredPage> createState() => _DeferredPageState();
}

class _DeferredPageState extends State<DeferredPage> {
  late bool _loaded = widget.library?.isLoaded ?? false;
  bool _failed = false;
  int _failures = 0;
  DeferredFailure _kind = DeferredFailure.network;

  @override
  void initState() {
    super.initState();
    _loaded ? _reportSettled() : _load();
  }

  void _reportSettled() {
    final onSettled = widget.onSettled;
    if (onSettled == null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) => onSettled());
  }

  Future<void> _load({bool automatic = false}) async {
    if (_failed) setState(() => _failed = false);
    try {
      await (widget.library?.load ?? widget.loadLibrary!)();
      if (!mounted) return;
      setState(() => _loaded = true);
      _reportSettled();
    } catch (error) {
      final detail = '$error';
      logWarn(
        'DeferredPage',
        'loadLibrary failed (${error.runtimeType}): '
            '${detail.length > 200 ? detail.substring(0, 200) : detail}',
      );
      if (!mounted) return;
      _failures++;
      if (_failures == 1 && !automatic) {
        await Future<void>.delayed(widget.retryDelay);
        if (!mounted) return;
        return _load(automatic: true);
      }
      setState(() {
        _failed = true;
        _kind = classifyDeferredFailure(error, isWeb: widget.offerReload);
      });
      _reportSettled();
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_loaded) return widget.builder(context);
    final placeholder = widget.placeholder;
    if (!_failed && placeholder != null) return placeholder;
    // A tab of the main screen has nothing to go back to.
    final canPop = Navigator.of(context).canPop();
    return Scaffold(
      appBar: canPop ? AppBar(leading: const AppBackButton()) : null,
      body: SafeArea(
        child: _failed ? _buildFailure(context) : const SkeletonList(),
      ),
    );
  }

  Widget _buildFailure(BuildContext context) {
    final theme = Theme.of(context);
    final updated = _kind == DeferredFailure.chunk && widget.offerReload;
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              updated
                  ? Icons.system_update_alt_rounded
                  : Icons.wifi_off_rounded,
              size: 40,
              color: theme.colorScheme.onSurfaceVariant,
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              updated
                  ? 'errors.appUpdatedReload'.tr()
                  : 'errors.networkRetry'.tr(),
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyLarge,
            ),
            const SizedBox(height: AppSpacing.lg),
            FilledButton(
              style: FilledButton.styleFrom(
                minimumSize: const Size(kMinTapTarget, kMinTapTarget),
              ),
              onPressed: updated ? widget.onReload : _load,
              child: Text(
                updated ? 'home.reload'.tr() : 'common.tryAgain'.tr(),
              ),
            ),
            if (updated)
              TextButton(
                style: TextButton.styleFrom(
                  minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                ),
                onPressed: _load,
                child: Text('common.tryAgain'.tr()),
              ),
          ],
        ),
      ),
    );
  }
}
