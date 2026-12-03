import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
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
/// use; elsewhere `loadLibrary` completes at once. Chunk names are not
/// content-hashed, so a tab opened before a deploy can never load the new
/// chunks. The first failure is retried once on its own; after that the page
/// says the app was updated and offers a full reload, the only thing that fixes
/// it. Keep pages on the sign-up path out of deferred libraries.
class DeferredPage extends StatefulWidget {
  const DeferredPage({
    super.key,
    required this.loadLibrary,
    required this.builder,
    this.offerReload = kIsWeb,
    this.onReload = reloadApp,
    this.retryDelay = const Duration(milliseconds: 400),
  });

  final DeferredLibraryLoader loadLibrary;
  final WidgetBuilder builder;
  final bool offerReload;
  final VoidCallback onReload;
  final Duration retryDelay;

  @override
  State<DeferredPage> createState() => _DeferredPageState();
}

class _DeferredPageState extends State<DeferredPage> {
  bool _loaded = false;
  bool _failed = false;
  int _failures = 0;
  DeferredFailure _kind = DeferredFailure.network;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool automatic = false}) async {
    if (_failed) setState(() => _failed = false);
    try {
      await widget.loadLibrary();
      if (!mounted) return;
      setState(() => _loaded = true);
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
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_loaded) return widget.builder(context);
    return Scaffold(
      appBar: AppBar(leading: const AppBackButton()),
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
