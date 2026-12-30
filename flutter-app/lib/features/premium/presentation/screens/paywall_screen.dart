import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:purchases_flutter/purchases_flutter.dart';
import 'package:lexilingo_app/core/di/injection_container.dart' as di;
import 'package:lexilingo_app/core/navigation/deferred_screens.dart';
import 'package:lexilingo_app/core/services/entitlement_service.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';

class PaywallScreen extends StatefulWidget {
  const PaywallScreen({super.key, @visibleForTesting this.loadPackages});

  /// Defaults to the store's offerings; tests pass their own.
  final Future<List<Package>> Function()? loadPackages;

  @override
  State<PaywallScreen> createState() => _PaywallScreenState();
}

class _PaywallScreenState extends State<PaywallScreen> {
  List<Package> _packages = [];
  bool _loading = true;
  bool _purchasing = false;
  Package? _buying;
  final _availability = PurchasesService.instance.availability;

  @override
  void initState() {
    super.initState();
    _availability.addListener(_loadOfferings);
    _loadOfferings();
  }

  @override
  void dispose() {
    _availability.removeListener(_loadOfferings);
    super.dispose();
  }

  Future<void> _loadOfferings() async {
    if (!_loading) setState(() => _loading = true);
    List<Package> packages;
    try {
      packages =
          await (widget.loadPackages ??
              PurchasesService.instance.getOfferings)();
    } catch (_) {
      packages = const [];
    }
    if (mounted) {
      setState(() {
        _packages = packages;
        _loading = false;
      });
    }
  }

  Future<void> _purchase(Package pkg) async {
    setState(() {
      _purchasing = true;
      _buying = pkg;
    });
    try {
      final success = await PurchasesService.instance.purchase(pkg);
      if (!mounted) return;
      if (success) {
        await di.sl<EntitlementService>().sync();
        if (!mounted) return;
        AppNotifier.success('premium.success'.tr());
        Navigator.of(context).pop(true);
      }
    } on PlatformException catch (e) {
      if (!mounted) return;
      final msg = (e.message?.isNotEmpty == true)
          ? e.message!
          : 'premium.purchaseFailed'.tr();
      AppNotifier.error(msg);
    } catch (_) {
      if (!mounted) return;
      AppNotifier.error('premium.purchaseFailed'.tr());
    } finally {
      if (mounted) {
        setState(() {
          _purchasing = false;
          _buying = null;
        });
      }
    }
  }

  Future<void> _restore() async {
    setState(() => _purchasing = true);
    var success = false;
    try {
      success = await PurchasesService.instance.restore();
      if (success) await di.sl<EntitlementService>().sync();
    } catch (_) {
      success = false;
    }
    if (!mounted) return;
    setState(() => _purchasing = false);
    if (success) {
      AppNotifier.success('premium.restored'.tr());
    } else {
      AppNotifier.info('premium.no_purchases'.tr());
    }
    if (success && mounted) Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      automaticallyImplyLeading: false,
      actions: [
        IconButton(
          tooltip: 'common.close'.tr(),
          icon: const Icon(Icons.close),
          onPressed: () => Navigator.of(context).pop(false),
        ),
      ],
    ),
    body: SafeArea(
      child: ContentWidth(
        maxWidth: 520,
        child: LayoutBuilder(
          builder: (context, box) => SingleChildScrollView(
            child: ConstrainedBox(
              constraints: BoxConstraints(minHeight: box.maxHeight),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  0,
                  AppSpacing.lg,
                  AppSpacing.lg,
                ),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        _PremiumHero(),
                        SizedBox(height: AppSpacing.lg),
                        _Benefits(),
                      ],
                    ),
                    Padding(
                      padding: const EdgeInsets.only(top: AppSpacing.xl),
                      child: _buildPurchase(context),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );

  Widget _buildPurchase(BuildContext context) {
    final muted = Theme.of(context).textTheme.bodyMedium?.copyWith(
      color: Theme.of(context).colorScheme.onSurfaceVariant,
    );
    if (!_availability.value) {
      return Text(
        'premium.notAvailableYet'.tr(),
        textAlign: TextAlign.center,
        style: muted,
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_loading)
          const Center(child: AppLoader())
        else if (_packages.isEmpty) ...[
          Text(
            'premium.unavailable'.tr(),
            textAlign: TextAlign.center,
            style: muted,
          ),
          TextButton(
            onPressed: _loadOfferings,
            child: Text('common.retry'.tr()),
          ),
        ] else
          for (final (index, pkg) in _packages.indexed)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: _buildPackage(pkg, primary: index == 0),
            ),
        TextButton(
          onPressed: _purchasing ? null : _restore,
          child: Text('premium.restore'.tr()),
        ),
        if (_packages.isNotEmpty)
          Text(
            'premium.renewal'.tr(),
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        Wrap(
          alignment: WrapAlignment.center,
          children: [
            for (final (terms, label) in const [
              (true, 'legal.terms_title'),
              (false, 'legal.privacy_title'),
            ])
              TextButton(
                onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute<void>(
                    builder: (_) => DeferredScreens.legalPage(terms: terms),
                  ),
                ),
                child: Text(label.tr()),
              ),
          ],
        ),
      ],
    );
  }

  Widget _buildPackage(Package pkg, {required bool primary}) {
    final price = pkg.storeProduct.priceString;
    final label = switch (pkg.packageType) {
      PackageType.monthly => 'premium.monthly'.tr(namedArgs: {'price': price}),
      PackageType.annual => 'premium.annual'.tr(namedArgs: {'price': price}),
      _ => price,
    };
    final onPressed = _purchasing ? null : () => _purchase(pkg);
    final child = _buying == pkg
        ? const SizedBox.square(dimension: 20, child: AppLoader())
        : Text(
            label,
            textAlign: TextAlign.center,
            style: const TextStyle(fontWeight: FontWeight.bold),
          );
    const size = Size.fromHeight(54);
    return primary
        ? FilledButton(
            onPressed: onPressed,
            style: FilledButton.styleFrom(minimumSize: size),
            child: child,
          )
        : OutlinedButton(
            onPressed: onPressed,
            style: OutlinedButton.styleFrom(minimumSize: size),
            child: child,
          );
  }
}

class _PremiumHero extends StatelessWidget {
  const _PremiumHero();

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    const ink = AppColors.textDark;
    return Container(
      padding: const EdgeInsets.all(AppSpacing.xl),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: AppColors.goldGradient,
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: AppRadius.xlAll,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.workspace_premium_rounded, size: 56, color: ink),
          const SizedBox(height: AppSpacing.lg),
          Text(
            'premium.title'.tr(),
            style: text.headlineSmall?.copyWith(
              fontWeight: FontWeight.w800,
              color: ink,
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            'premium.subtitle'.tr(),
            style: text.bodyMedium?.copyWith(color: ink),
          ),
        ],
      ),
    );
  }
}

class _Benefits extends StatelessWidget {
  const _Benefits();

  static const _rows = [
    ('feature_ai', Icons.psychology_rounded, AppColors.purple),
    ('feature_hearts', Icons.favorite_rounded, AppColors.primary),
    ('feature_freezes', Icons.ac_unit_rounded, AppColors.primary),
    ('feature_offline', Icons.download_done_rounded, AppColors.teal),
    ('feature_ads', Icons.block_rounded, AppColors.orange),
  ];

  @override
  Widget build(BuildContext context) => AppSurface(
    padding: const EdgeInsets.symmetric(
      horizontal: AppSpacing.lg,
      vertical: AppSpacing.sm,
    ),
    child: Column(
      children: [
        for (final (key, icon, color) in _rows)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
            child: Row(
              children: [
                AppIconTile(icon: icon, color: color, size: 40),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Text(
                    'premium.$key'.tr(),
                    style: Theme.of(context).textTheme.bodyLarge,
                  ),
                ),
              ],
            ),
          ),
      ],
    ),
  );
}
