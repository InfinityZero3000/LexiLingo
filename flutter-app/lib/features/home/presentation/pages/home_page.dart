import 'package:lexilingo_app/features/recommendations/recommendation_section.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/widgets/learning_eval_home_card.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/email_verification_sync.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/network/api_config.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/home/domain/progressive_unlock.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/home/presentation/providers/promo_banner_provider.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/discover_section.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/home_header.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/home_skeleton_loading.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/next_up_hero.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/progress_chips_row.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/promo_banner_section.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/quick_actions_grid.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/section_title.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/streak_goal_strip.dart';
import 'package:lexilingo_app/features/user/presentation/providers/user_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/daily_reward_dialog.dart';
import 'package:lexilingo_app/features/level/level.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/level_up_dialog.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_up_dialog.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/word_of_day_card.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/network/bootstrap_prime.dart';

class HomePageNew extends StatefulWidget {
  const HomePageNew({super.key});

  @override
  State<HomePageNew> createState() => _HomePageNewState();
}

class _HomePageNewState extends State<HomePageNew> {
  LevelProvider? _levelProvider;
  StreakProvider? _streakProvider;
  bool _isDailyRewardDialogShowing = false;
  bool _pendingDailyReward = false;
  bool _presentingMilestone = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final homeProvider = context.read<HomeProvider>();
      // Captured synchronously so dispose() can remove the listener without
      // touching context after an async gap.
      _levelProvider = context.read<LevelProvider>();
      final banners = context.read<PromoBannerProvider>();
      final primed = primeBootstrap();
      primed.then((_) async {
        if (!mounted) return;
        await homeProvider.loadHomeData().then((_) {
          if (!mounted) return;
          _levelProvider?.fetchLevelFull(maxAge: kPassiveReloadWindow);
          // Banners do not affect first paint; they wait for the home data.
          banners.load();
        });
      });
      _levelProvider?.addListener(_onLevelProviderChange);

      _streakProvider = context.read<StreakProvider>();
      _streakProvider?.addListener(_onStreakProviderChange);
      // Loaded here, after the auth token is ready, rather than in main.dart.
      primed.then((_) {
        if (mounted) _streakProvider?.loadStreak(maxAge: kPassiveReloadWindow);
      });
    });
  }

  @override
  void dispose() {
    _levelProvider?.removeListener(_onLevelProviderChange);
    _streakProvider?.removeListener(_onStreakProviderChange);
    super.dispose();
  }

  void _onStreakProviderChange() {
    final streakProvider = _streakProvider;
    if (streakProvider == null || !mounted) return;

    final streak = streakProvider.streak;
    if (streak != null &&
        streak.isDailyRewardAvailable &&
        !_isDailyRewardDialogShowing) {
      if (_presentingMilestone) {
        _pendingDailyReward = true;
        return;
      }
      _isDailyRewardDialogShowing = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        showDailyRewardDialog(context, streakProvider).whenComplete(() {
          _isDailyRewardDialogShowing = false;
          _onLevelProviderChange();
        });
      });
    }
  }

  void _onLevelProviderChange() {
    final level = _levelProvider;
    if (!mounted ||
        level == null ||
        _presentingMilestone ||
        _isDailyRewardDialogShowing ||
        (!level.showLevelUpDialog && !level.showRankUpDialog)) {
      return;
    }

    // Dismissing either flag synchronously notifies this same listener.
    // Present one route at a time, then drain any remaining milestone.
    _presentingMilestone = true;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      try {
        if (level.showLevelUpDialog) {
          level.dismissLevelUpDialog();
          await LevelUpDialog.show(
            context,
            newLevel: level.displayLevel,
            xpAwarded: level.displayXpForNextLevel,
          );
        } else if (level.showRankUpDialog) {
          final oldRank = level.previousRank;
          level.dismissRankUpDialog();
          if (oldRank != null) {
            await RankUpDialog.show(
              context,
              newRank: level.rank,
              oldRank: oldRank,
            );
          }
        }
      } finally {
        _presentingMilestone = false;
        if (mounted) {
          _onLevelProviderChange();
          if (_pendingDailyReward && !_presentingMilestone) {
            _pendingDailyReward = false;
            _onStreakProviderChange();
          }
        }
      }
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      resizeToAvoidBottomInset: false,
      backgroundColor: Theme.of(context).brightness == Brightness.dark
          ? Theme.of(context).scaffoldBackgroundColor
          : AppColors.skyBackground,
      body: SafeArea(
        bottom: false,
        child: Consumer3<HomeProvider, UserProvider, AuthProvider>(
          builder: (context, homeProvider, userProvider, authProvider, child) {
            final hasContent =
                homeProvider.featuredCourses.isNotEmpty ||
                homeProvider.enrolledCourses.isNotEmpty;

            if (homeProvider.isLoading && !hasContent) {
              return const HomeSkeletonLoading();
            }

            // A failed fetch replaces the page only when there is nothing to
            // show; with data on screen the discover rail carries the retry.
            if (homeProvider.errorMessage != null && !hasContent) {
              return ErrorDisplayWidget.fromMessage(
                message: homeProvider.errorMessage!,
                onRetry: () => homeProvider.loadHomeData(),
              );
            }

            final locked = secondaryFeaturesLocked(
              flagEnabled: ApiConfig.progressiveUnlock,
              lessonsCompleted: authProvider.currentUser?.lessonsCompleted,
              totalXp: authProvider.currentUser?.totalXp,
            );

            return RefreshIndicator(
              onRefresh: () async {
                final streakProvider = context.read<StreakProvider>();
                await Future.wait([
                  if (sl.isRegistered<ProgressRefreshCoordinator>())
                    sl<ProgressRefreshCoordinator>().refresh(),
                  homeProvider.refreshData(),
                  RecommendationSection.refresh(RecSurface.home),
                  streakProvider.loadStreak(),
                ]);
                final error =
                    homeProvider.errorMessage ?? homeProvider.enrolledError;
                if (mounted && error != null) {
                  AppNotifier.error(error);
                }
              },
              child: SingleChildScrollView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: EdgeInsets.only(
                  bottom: MainScreen.bottomBarClearance(context),
                ),
                child: Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 1180),
                    child: StaggeredList(
                      itemDelay: const Duration(milliseconds: 55),
                      itemDuration: const Duration(milliseconds: 460),
                      slideOffset: 22,
                      children: [
                        const HomeHeader(),
                        const EmailVerificationSync(),
                        const NextUpHero(),
                        const StreakGoalStrip(),
                        const LearningEvalHomeCard(),
                        ProgressChipsRow(showShopEntry: !locked),
                        Padding(
                          padding: const EdgeInsets.only(top: 16),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              SectionTitle(title: 'home.quickActions'.tr()),
                              const SizedBox(height: 8),
                              QuickActionsGrid(lockSecondary: locked),
                            ],
                          ),
                        ),
                        const WordOfDayCard(),
                        const RecommendationSection(RecSurface.home),
                        const PromoBannerSection(),
                        const DiscoverSection(),
                      ],
                    ),
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}
