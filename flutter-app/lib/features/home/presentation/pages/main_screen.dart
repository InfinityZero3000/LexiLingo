import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:http/http.dart' as http;
import 'package:provider/provider.dart';
import '../../../chat/presentation/providers/story_provider.dart';
import '../../../auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/core/navigation/deferred_prefetch.dart';
import 'home_page.dart';
import '../../../course/presentation/screens/course_list_screen.dart';
import '../../../practice/presentation/pages/practice_lab_page.dart';
import '../../../profile/presentation/pages/profile_page.dart';
import '../../../lexi_chat/presentation/pages/lexi_hub_page.dart';
import 'package:lexilingo_app/core/network/api_config.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import '../../../gamification/presentation/providers/gamification_provider.dart';
import '../../../gamification/presentation/widgets/starter_reward_dialog.dart';
import '../../../level/presentation/providers/level_provider.dart';
import '../../../progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/core/services/app_navigation_service.dart';
import '../../domain/progressive_unlock.dart';
import '../providers/home_provider.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

class MainScreen extends StatefulWidget {
  final int initialIndex;

  const MainScreen({super.key, this.initialIndex = 0});

  static const int learningTab = 1;
  static const int lexiTab = 2;

  /// Switches the enclosing MainScreen to [index]; false when there is none.
  static bool switchTab(BuildContext context, int index) {
    final state = context.findAncestorStateOfType<_MainScreenState>();
    if (state == null) return false;
    state._selectTab(index);
    return true;
  }

  /// Bottom scroll clearance so content clears the floating bottom bar on
  /// compact phones (including iPhone 7/8 with zero home-indicator inset).
  static double bottomBarClearance(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    final bottomPadding = MediaQuery.paddingOf(context).bottom;
    if (width >= ContentWidth.touchLayoutBelow) return bottomPadding + 24;
    // Scaffold(extendBody: true) already folds the floating bottom bar's full
    // height into MediaQuery.padding.bottom; only add a small breathing gap
    // when that bar inset is present.
    return bottomPadding >= 72 ? bottomPadding + 12 : bottomPadding + 88;
  }

  @override
  State<MainScreen> createState() => _MainScreenState();
}

const _tabs = <({IconData icon, IconData activeIcon, String label})>[
  (
    icon: PhosphorIconsRegular.compass,
    activeIcon: PhosphorIconsFill.compass,
    label: 'home.navDiscovery',
  ),
  (
    icon: PhosphorIconsRegular.graduationCap,
    activeIcon: PhosphorIconsFill.graduationCap,
    label: 'home.navLearning',
  ),
  (
    icon: PhosphorIconsRegular.sparkle,
    activeIcon: PhosphorIconsFill.sparkle,
    label: 'home.navLexi',
  ),
  (
    icon: PhosphorIconsRegular.flask,
    activeIcon: PhosphorIconsFill.flask,
    label: 'home.navPracticeLab',
  ),
  (
    icon: PhosphorIconsRegular.userCircle,
    activeIcon: PhosphorIconsFill.userCircle,
    label: 'home.navAccount',
  ),
];

/// Signed out, every progress request would go out with no token and 401, and
/// popping back to this screen during a sign-out is exactly when that happens.
@visibleForTesting
bool progressRefreshDue({
  required bool authenticated,
  required DateTime? last,
  required DateTime now,
}) =>
    authenticated &&
    (last == null || now.difference(last) >= const Duration(seconds: 2));

class _MainScreenState extends State<MainScreen> with RouteAware {
  late int _currentIndex;
  bool _lexiWarmedUp = false;
  bool _starterRewardChecked = false;

  // Pages are built lazily — only when the tab is first visited.
  static const int _pageCount = 5;
  static const int _lexiTab = 2;
  static const int _profileTab = 4;
  final Map<int, Widget> _pageCache = {};
  DateTime? _lastProgressRefresh;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final route = ModalRoute.of(context);
    if (route != null) {
      AppNavigationService.routeObserver.subscribe(this, route);
    }
  }

  @override
  void dispose() {
    AppNavigationService.routeObserver.unsubscribe(this);
    super.dispose();
  }

  @override
  void didPopNext() => _refreshProgress(afterActivity: true);

  // A tab switch is passive and may reuse data loaded moments ago; coming back
  // from a pushed screen (a lesson, a game) is not, so it always refetches.
  void _refreshProgress({bool afterActivity = false}) {
    final now = DateTime.now();
    if (!progressRefreshDue(
      authenticated: context.read<AuthProvider>().isAuthenticated,
      last: _lastProgressRefresh,
      now: now,
    )) {
      return;
    }
    _lastProgressRefresh = now;
    if (sl.isRegistered<ProgressRefreshCoordinator>()) {
      final coordinator = sl<ProgressRefreshCoordinator>();
      // Writes already mark progress dirty and trigger synchronization.
      // Visiting a read-only page must not invalidate every retained tab.
      if (coordinator.needsRefresh) coordinator.refresh();
      return;
    }
    final maxAge = afterActivity ? null : kPassiveReloadWindow;
    context.read<HomeProvider>().refreshWeeklyProgressSilently(maxAge: maxAge);
    context.read<LevelProvider>().fetchLevelFull(maxAge: maxAge);
    context.read<StreakProvider>().loadStreak(maxAge: maxAge);
    final auth = context.read<AuthProvider>();
    if (afterActivity) {
      auth.invalidateFreshness();
      context.read<ProgressProvider>().invalidateFreshness();
    }
    if (secondaryFeaturesLocked(
      flagEnabled: ApiConfig.progressiveUnlock,
      lessonsCompleted: auth.currentUser?.lessonsCompleted,
      totalXp: auth.currentUser?.totalXp,
    )) {
      auth.refreshCurrentUser(maxAge: maxAge);
    }
  }

  Widget _buildPage(int index) {
    switch (index) {
      case 0:
        return const HomePageNew();
      case 1:
        return const CourseListScreen();
      case 2:
        return const LexiHubPage();
      case 3:
        return const PracticeLabPage();
      case 4:
        return const ProfilePage();
      default:
        throw StateError('Unknown page index: $index');
    }
  }

  Widget _getPage(int index) =>
      _pageCache.putIfAbsent(index, () => _buildPage(index));

  @override
  void initState() {
    super.initState();
    _currentIndex = widget.initialIndex.clamp(0, _pageCount - 1);
    // Only build the initial page; all other pages are deferred.
    _getPage(_currentIndex);
    if (_currentIndex == 2) {
      _lexiWarmedUp = true;
      // Model warm-up is not first-paint data; let the first frame's requests go first.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        Future<void>.delayed(const Duration(seconds: 1), () {
          if (mounted) _warmupAiModels();
        });
      });
    }
    _triggerPreWarming();
    prefetchDeferredFeatures(
      isSignedIn: () => mounted && context.read<AuthProvider>().isAuthenticated,
    );
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _showPendingStarterReward();
    });
  }

  Future<void> _showPendingStarterReward() async {
    if (_starterRewardChecked || !mounted) return;
    _starterRewardChecked = true;

    final gamification = context.read<GamificationProvider>();
    final reward = await gamification.loadPendingStarterReward();
    if (!mounted || reward == null) return;

    await gamification.loadWallet();
    if (!mounted) return;
    await StarterRewardDialog.show(context, gems: reward.gemsAwarded);
    if (!mounted) return;

    final acknowledged = await gamification.acknowledgeStarterReward();
    if (!mounted || !acknowledged) return;

    AppNotifier.success(
      'gamification.starterReward.confirmation'.tr(
        namedArgs: {'gems': '${reward.gemsAwarded}'},
      ),
      duration: const Duration(seconds: 4),
    );
  }

  void _triggerPreWarming() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      try {
        final auth = context.read<AuthProvider>();
        final storyProvider = context.read<StoryProvider>();
        final userId = auth.user?.id ?? 'guest';

        storyProvider.preWarmRecents(userId);
      } catch (e) {
        debugPrint('Pre-warming skipped: $e');
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    final useRail = width >= ContentWidth.touchLayoutBelow;

    return Scaffold(
      resizeToAvoidBottomInset: false,
      extendBody: true,
      // Keep the stack in the same child slot across every window resize.
      // The mounted Lexi session, course search and tab scroll offsets survive.
      body: Row(
        children: [
          if (useRail)
            PrimaryScrollController.none(
              child: _buildNavigationRail(context, width),
            )
          else
            const SizedBox.shrink(),
          Expanded(child: _buildPageStack()),
        ],
      ),
      bottomNavigationBar: useRail ? null : _buildBottomNavigationBar(context),
    );
  }

  Widget _buildPageStack() => _buildIndexedPages();

  Widget _buildIndexedPages() {
    return IndexedStack(
      index: _currentIndex,
      children: List.generate(_pageCount, (i) {
        // Use a lightweight placeholder until the tab is first visited.
        if (!_pageCache.containsKey(i)) return const SizedBox.shrink();
        // Lexi keeps its mic and speaker; it has to be told when it is hidden.
        final page = switch (i) {
          _lexiTab => LexiHubPage(isActive: _currentIndex == i),
          // The tab stays mounted, so Profile reloads when it is selected.
          _profileTab => ProfilePage(isActive: _currentIndex == i),
          _ => _pageCache[i]!,
        };
        return TickerMode(
          enabled: _currentIndex == i,
          child: RepaintBoundary(child: page),
        );
      }),
    );
  }

  void _selectTab(int index) {
    if (index == 2 && !_lexiWarmedUp) {
      _lexiWarmedUp = true;
      _warmupAiModels();
    }
    final changed = index != _currentIndex;
    setState(() {
      _getPage(index); // build page lazily on first visit
      _currentIndex = index;
    });
    if (changed && (index == 0 || index == _profileTab)) _refreshProgress();
  }

  Widget _buildNavigationRail(BuildContext context, double width) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final surface = Theme.of(context).colorScheme.surface;
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    // Opening the rail must leave room for Lexi's 960 px conversation panel
    // and the two-column layouts on Home and Practice.
    const expandedWidth = 180.0;
    final extended =
        width >= 960 + expandedWidth &&
        MediaQuery.textScalerOf(context).scale(1) <= 1.4;
    final railWidth = extended ? expandedWidth : 88.0;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: surface,
        border: BorderDirectional(
          end: BorderSide(
            color: isDark ? AppColors.surfaceDarkMuted : AppColors.slate200,
          ),
        ),
      ),
      child: SafeArea(
        child: SizedBox(
          width: railWidth,
          child: NavigationRail(
            key: ValueKey(extended),
            scrollable: true,
            leadingAtTop: false,
            backgroundColor: Colors.transparent,
            selectedIndex: _currentIndex,
            extended: extended,
            minExtendedWidth: expandedWidth,
            minWidth: 72,
            labelType: extended
                ? NavigationRailLabelType.none
                : NavigationRailLabelType.selected,
            leading: Padding(
              padding: const EdgeInsets.symmetric(vertical: 18),
              child: extended
                  ? Image.asset(
                      'assets/out-app/lexilingo-text.png',
                      width: 152,
                      height: 50,
                      fit: BoxFit.contain,
                      cacheWidth: 360,
                      semanticLabel: 'LexiLingo',
                    )
                  : Icon(
                      PhosphorIconsFill.graduationCap,
                      size: 30,
                      color: scheme.primary,
                      semanticLabel: 'LexiLingo',
                    ),
            ),
            useIndicator: true,
            indicatorColor: scheme.primaryContainer,
            selectedIconTheme: IconThemeData(
              color: scheme.onPrimaryContainer,
              size: 24,
            ),
            unselectedIconTheme: IconThemeData(
              color: scheme.onSurfaceVariant,
              size: 23,
            ),
            selectedLabelTextStyle: theme.textTheme.titleSmall?.copyWith(
              color: scheme.primary,
              fontWeight: FontWeight.w800,
            ),
            unselectedLabelTextStyle: theme.textTheme.titleSmall?.copyWith(
              color: scheme.onSurfaceVariant,
            ),
            onDestinationSelected: _selectTab,
            destinations: [
              for (final tab in _tabs)
                NavigationRailDestination(
                  padding: const EdgeInsets.symmetric(vertical: 5),
                  icon: Tooltip(
                    message: tab.label.tr(),
                    excludeFromSemantics: true,
                    child: Icon(tab.icon),
                  ),
                  selectedIcon: Tooltip(
                    message: tab.label.tr(),
                    excludeFromSemantics: true,
                    child: Icon(tab.activeIcon),
                  ),
                  label: Text(
                    tab.label.tr(),
                    textAlign: extended ? TextAlign.start : TextAlign.center,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildBottomNavigationBar(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final selectedColor = AppColorRoles.primary(isDark);
    return SafeArea(
      minimum: const EdgeInsets.fromLTRB(
        AppSpacing.md,
        0,
        AppSpacing.md,
        AppSpacing.md,
      ),
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: theme.colorScheme.surface,
          borderRadius: BorderRadius.circular(AppRadius.xl + AppSpacing.sm),
          boxShadow: [
            BoxShadow(
              color: isDark
                  ? Colors.black.withValues(alpha: 0.4)
                  : Colors.black.withValues(alpha: 0.08),
              blurRadius: 20,
              offset: const Offset(0, 4),
            ),
          ],
        ),
        child: SizedBox(
          height: 44,
          child: LayoutBuilder(
            builder: (context, constraints) {
              const pillWidth = 52.0;
              final cell = constraints.maxWidth / _tabs.length;
              return Stack(
                children: [
                  AnimatedPositioned(
                    duration: const Duration(milliseconds: 460),
                    curve: Curves.easeInOutCubic,
                    left: cell * _currentIndex + (cell - pillWidth) / 2,
                    top: 0,
                    width: pillWidth,
                    height: 44,
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        color: selectedColor.withValues(alpha: 0.14),
                        borderRadius: AppRadius.pillAll,
                      ),
                    ),
                  ),
                  Row(
                    children: [
                      for (var i = 0; i < _tabs.length; i++)
                        Expanded(
                          child: Semantics(
                            button: true,
                            selected: i == _currentIndex,
                            label: _tabs[i].label.tr(),
                            child: Tooltip(
                              message: _tabs[i].label.tr(),
                              child: InkResponse(
                                onTap: () => _selectTab(i),
                                radius: 32,
                                child: SizedBox(
                                  height: 44,
                                  child: Center(
                                    child: AnimatedScale(
                                      scale: i == _currentIndex ? 1.12 : 1,
                                      duration: const Duration(
                                        milliseconds: 380,
                                      ),
                                      curve: Curves.easeOutCubic,
                                      child: AnimatedSwitcher(
                                        duration: const Duration(
                                          milliseconds: 280,
                                        ),
                                        child: Icon(
                                          i == _currentIndex
                                              ? _tabs[i].activeIcon
                                              : _tabs[i].icon,
                                          key: ValueKey(i == _currentIndex),
                                          size: 26,
                                          color: i == _currentIndex
                                              ? selectedColor
                                              : theme
                                                    .colorScheme
                                                    .onSurfaceVariant,
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                ],
              );
            },
          ),
        ),
      ),
    );
  }

  void _warmupAiModels() async {
    final endpoints = ['/ai/warmup', '/warmup'];

    for (final endpoint in endpoints) {
      try {
        final url = Uri.parse('${ApiConfig.aiServiceUrl}$endpoint');
        final response = await http
            .post(url)
            .timeout(const Duration(seconds: 8));

        if (response.statusCode >= 200 && response.statusCode < 300) {
          return;
        }
      } catch (_) {
        // Try next endpoint.
      }
    }
  }
}
