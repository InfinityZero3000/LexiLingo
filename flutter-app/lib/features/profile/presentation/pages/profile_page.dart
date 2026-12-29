import 'package:lexilingo_app/core/navigation/deferred_screens.dart';
import 'package:lexilingo_app/features/admin/core/theme/admin_palette.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/core/widgets/tap_target.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/navigation/deferred_page.dart';
import 'package:lexilingo_app/features/admin/admin_app.dart'
    deferred as admin_app;
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/gamification/gamification.dart';
import 'package:lexilingo_app/features/level/level.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/admin_panel_tile.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/learning_stats_section.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/profile_header.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/quick_actions_row.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/recent_badges_section.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/weekly_activity_section.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';
import 'package:lexilingo_app/core/network/bootstrap_prime.dart';

class ProfilePage extends StatefulWidget {
  final bool isActive;

  const ProfilePage({super.key, this.isActive = true});

  @override
  State<ProfilePage> createState() => _ProfilePageState();
}

class _ProfilePageState extends State<ProfilePage> {
  // Preserve the in-progress selection when the column count changes.
  final _showcaseKey = GlobalKey();
  Future<void>? _profileLoad;
  DateTime? _lastSuccessfulLoad;
  String? _loadedUserId;
  String? _loadingUserId;
  int? _loadedSessionEpoch;
  int? _loadingSessionEpoch;
  bool _loadingForced = false;

  int? get _sessionEpoch => sl.isRegistered<ProgressRefreshCoordinator>()
      ? sl<ProgressRefreshCoordinator>().sessionEpoch
      : null;

  bool get _hasLoadError {
    final profile = context.read<ProfileProvider>();
    return context.read<AuthProvider>().errorMessage != null ||
        context.read<LevelProvider>().errorMessage != null ||
        context.read<ProgressProvider>().errorMessage != null ||
        profile.statsError != null ||
        profile.activityError != null ||
        profile.badgesError != null ||
        context.read<GamificationProvider>().walletError != null ||
        context.read<ProficiencyProvider>().errorMessage != null;
  }

  @override
  void initState() {
    super.initState();
    _schedulePassiveLoad();
  }

  @override
  void didUpdateWidget(covariant ProfilePage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.isActive && widget.isActive) _schedulePassiveLoad();
  }

  void _schedulePassiveLoad() {
    // Provider loads notify listeners. Activation happens during the parent's
    // build, so wait until that frame is complete before starting any loads.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && widget.isActive) _loadData();
    });
  }

  Future<void> _loadData({bool force = false}) {
    if (!mounted) return Future<void>.value();
    final auth = context.read<AuthProvider>();
    final userId = auth.currentUser?.id;
    if (!auth.isAuthenticated || userId == null) return Future<void>.value();
    final epoch = _sessionEpoch;
    final pending = _profileLoad;
    if (pending != null &&
        _loadingUserId == userId &&
        _loadingSessionEpoch == epoch) {
      if (force && !_loadingForced) {
        return pending.then((_) async {
          if (!mounted ||
              context.read<AuthProvider>().currentUser?.id != userId ||
              _sessionEpoch != epoch) {
            return;
          }
          await _loadData(force: true);
        });
      }
      return pending;
    }
    final last = _lastSuccessfulLoad;
    if (!force &&
        _loadedUserId == userId &&
        _loadedSessionEpoch == epoch &&
        context.read<ProfileProvider>().stats != null &&
        !_hasLoadError &&
        last != null &&
        DateTime.now().difference(last) < kPassiveReloadWindow) {
      return Future<void>.value();
    }
    final run = _loadProfile(force: force, userId: userId, epoch: epoch);
    _profileLoad = run;
    _loadingUserId = userId;
    _loadingSessionEpoch = epoch;
    _loadingForced = force;
    return run.whenComplete(() {
      if (identical(_profileLoad, run)) {
        _profileLoad = null;
        _loadingUserId = null;
        _loadingSessionEpoch = null;
        _loadingForced = false;
      }
    });
  }

  Future<void> _loadProfile({
    required bool force,
    required String userId,
    required int? epoch,
  }) async {
    // Tab activation loads this page, not every retained feature. Confirmed
    // writes already synchronize the other tabs through the coordinator.
    final authProvider = context.read<AuthProvider>();
    final levelProvider = context.read<LevelProvider>();
    final progressProvider = context.read<ProgressProvider>();
    final profileProvider = context.read<ProfileProvider>();
    final gamificationProvider = context.read<GamificationProvider>();
    final proficiencyProvider = context.read<ProficiencyProvider>();

    // Independent loads: one failing must not hold back the wallet or the rest.
    var failed = false;
    Future<void> guarded(Future<void> Function() load) async {
      try {
        await load();
      } catch (e) {
        failed = true;
        debugPrint('Profile load step failed: $e');
      }
    }

    final maxAge = force ? null : kPassiveReloadWindow;
    if (force && sl.isRegistered<ProgressRefreshCoordinator>()) {
      final coordinator = sl<ProgressRefreshCoordinator>();
      await guarded(coordinator.refresh);
      if (coordinator.lastError != null) failed = true;
    } else {
      await primeBootstrap();
      await Future.wait([
        guarded(gamificationProvider.loadWallet),
        guarded(() async {
          // Refresh the authoritative account state so email verification
          // changes show after returning from the email link.
          if (authProvider.currentUser != null) {
            await authProvider.refreshCurrentUser(maxAge: maxAge);
            await levelProvider.fetchLevelFull(maxAge: maxAge);
          }
        }),
        guarded(() => progressProvider.fetchMyProgress(maxAge: maxAge)),
        guarded(profileProvider.loadProfileData),
        guarded(proficiencyProvider.loadProfile),
      ]);
    }
    if (mounted &&
        authProvider.currentUser?.id == userId &&
        _sessionEpoch == epoch &&
        !failed &&
        !_hasLoadError) {
      _lastSuccessfulLoad = DateTime.now();
      _loadedUserId = userId;
      _loadedSessionEpoch = epoch;
    }
  }

  bool _isAdminUser(UserEntity? user) {
    return user?.canAccessAdminPanel ?? false;
  }

  void _openAdminPanel() {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => DeferredPage(
          loadLibrary: admin_app.loadLibrary,
          builder: (_) => admin_app.AdminApp(),
        ),
        fullscreenDialog: true,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final authProvider = Provider.of<AuthProvider>(context);
    final user = authProvider.currentUser;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);

    return Scaffold(
      // "Member since" lives in the hero card, where it has the full width;
      // next to four actions it was being cut to "Member since Nov 2…".
      appBar: AppBar(
        titleSpacing: 16,
        title: Row(
          children: [
            // Shrinks rather than truncates: beside four actions a longer
            // translation was cut to a few letters.
            Expanded(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: AlignmentDirectional.centerStart,
                child: Text(
                  'profile.title'.tr(),
                  maxLines: 1,
                  style: Theme.of(
                    context,
                  ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold),
                ),
              ),
            ),
          ],
        ),
        automaticallyImplyLeading: false,
        actions: [
          // Wallet/Gems Button
          Consumer<GamificationProvider>(
            builder: (context, gamification, _) {
              final unavailable = gamification.walletUnavailable;
              final gems = gamification.wallet?.gems;
              final balance =
                  gems?.toString() ??
                  (unavailable ? 'errors.loadFailed' : 'common.loading').tr();
              return TapTarget(
                onTap: () => unavailable
                    ? gamification.loadWallet()
                    : Navigator.push(
                        context,
                        MaterialPageRoute(builder: (_) => const WalletScreen()),
                      ),
                child: Container(
                  margin: const EdgeInsets.only(right: AppSpacing.sm),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 6,
                  ),
                  decoration: BoxDecoration(
                    gradient: const LinearGradient(
                      colors: AppColors.purpleGradient,
                    ),
                    borderRadius: BorderRadius.circular(AppRadius.lg),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.diamond,
                        color: AppColors.surfaceLight,
                        size: 16,
                      ),
                      const SizedBox(width: AppSpacing.xs),
                      Semantics(
                        label: '${'gamification.gems'.tr()}, $balance',
                        button: true,
                        hint: unavailable ? 'common.retry'.tr() : null,
                        excludeSemantics: true,
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 64),
                          child: FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text(
                              gems?.toString() ?? '—',
                              style: Theme.of(context).textTheme.bodySmall
                                  ?.copyWith(
                                    color: AppColors.surfaceLight,
                                    fontWeight: FontWeight.bold,
                                  ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
          ValueListenableBuilder<bool>(
            valueListenable: PurchasesService.instance.availability,
            builder: (context, available, _) => available
                ? IconButton(
                    icon: Icon(Icons.workspace_premium_rounded, color: accent),
                    tooltip: 'premium.title'.tr(),
                    onPressed: () {
                      Navigator.pushNamed(context, '/premium');
                    },
                  )
                : const SizedBox.shrink(),
          ),
          IconButton(
            icon: Icon(Icons.settings, color: accent),
            tooltip: 'profile.settings'.tr(),
            onPressed: () {
              Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (context) => DeferredScreens.settingsPage(),
                ),
              );
            },
          ),
          if (_isAdminUser(user))
            IconButton(
              // The admin panel's own brand orange, so the way in looks
              // like where it leads.
              icon: Icon(
                Icons.admin_panel_settings_rounded,
                color: isDark
                    ? AdminBrandColors.orangeDarkMode
                    : AdminBrandColors.orange,
              ),
              tooltip: 'profile.adminMobile'.tr(),
              onPressed: _openAdminPanel,
            ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => _loadData(force: true),
        child: SingleChildScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: EdgeInsets.only(
            bottom: MainScreen.bottomBarClearance(context),
          ),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 1120),
              child: LayoutBuilder(
                builder: (context, box) {
                  final wide =
                      box.maxWidth >= 880 &&
                      MediaQuery.textScalerOf(context).scale(14) <= 19;
                  final identity = ProfileHeader(
                    user: user,
                    onProfileEdited: () => _loadData(force: true),
                  );
                  final badges = RecentBadgesSection(
                    key: _showcaseKey,
                    userId: user?.id,
                  );
                  return Column(
                    children: [
                      Padding(
                        padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                        child: wide
                            ? Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Expanded(flex: 5, child: identity),
                                  const SizedBox(width: 18),
                                  Expanded(
                                    flex: 6,
                                    child: Column(
                                      children: [
                                        const QuickActionsRow(),
                                        badges,
                                      ],
                                    ),
                                  ),
                                ],
                              )
                            : Column(
                                children: [
                                  identity,
                                  const QuickActionsRow(),
                                  badges,
                                ],
                              ),
                      ),
                      if (wide)
                        const Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(flex: 5, child: ProficiencyCard()),
                            Expanded(
                              flex: 6,
                              child: Column(
                                children: [
                                  WeeklyActivitySection(),
                                  LearningStatsSection(),
                                ],
                              ),
                            ),
                          ],
                        )
                      else ...[
                        const WeeklyActivitySection(),
                        const ProficiencyCard(),
                        const LearningStatsSection(),
                      ],
                      if (_isAdminUser(user))
                        AdminPanelTile(onTap: _openAdminPanel),
                    ],
                  );
                },
              ),
            ),
          ),
        ),
      ),
    );
  }
}
