import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/domain/usecases/get_recent_badges_usecase.dart';
import 'package:lexilingo_app/features/user/domain/entities/user_stats_entity.dart';
import 'package:lexilingo_app/features/user/domain/entities/weekly_activity_entity.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_user_stats_usecase.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_weekly_activity_usecase.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';

/// Provider for Profile page data management
///
/// Following agent-skills/language-learning-patterns:
/// - gamification-achievement-badges: Display recent badges for 25-40% engagement boost
class ProfileProvider with ChangeNotifier {
  static const int _recentBadgesLimit = 10;

  final GetUserStatsUseCase getUserStatsUseCase;
  final GetWeeklyActivityUseCase getWeeklyActivityUseCase;
  final GetRecentBadgesUseCase? getRecentBadgesUseCase;

  ProfileProvider({
    required this.getUserStatsUseCase,
    required this.getWeeklyActivityUseCase,
    this.getRecentBadgesUseCase,
  });

  /// Bumped by [clear]; a response that started before it belongs to the
  /// previous account and is dropped.
  int _epoch = 0;
  int _statsRequest = 0;
  int _activityRequest = 0;
  int _badgesRequest = 0;

  // State
  UserStatsEntity? _stats;
  List<WeeklyActivityEntity> _weeklyActivity = [];
  List<UserAchievementEntity> _unlocked = [];
  bool _isLoadingStats = false;
  bool _isLoadingActivity = false;
  bool _isLoadingBadges = false;
  String? _statsError;
  String? _activityError;
  String? _badgesError;

  // Getters
  UserStatsEntity? get stats => _stats;
  List<WeeklyActivityEntity> get weeklyActivity => _weeklyActivity;
  List<UserAchievementEntity> get recentBadges =>
      _unlocked.take(_recentBadgesLimit).toList(growable: false);
  List<UserAchievementEntity> get unlockedBadges =>
      List.unmodifiable(_unlocked);
  bool get isLoadingStats => _isLoadingStats;
  bool get isLoadingActivity => _isLoadingActivity;
  bool get isLoadingBadges => _isLoadingBadges;
  String? get statsError => _statsError;
  String? get activityError => _activityError;
  String? get badgesError => _badgesError;
  bool get hasStats => _stats != null;
  bool get hasBadges => _unlocked.isNotEmpty;

  /// Load user statistics
  Future<void> loadStats() async {
    final epoch = _epoch;
    final request = ++_statsRequest;
    _isLoadingStats = true;
    _statsError = null;
    notifyListeners();

    final result = await getUserStatsUseCase();
    if (epoch != _epoch || request != _statsRequest) return;

    result.fold(
      (failure) {
        _statsError = userErrorText(failure);
        _isLoadingStats = false;
        notifyListeners();
      },
      (stats) {
        _stats = stats;
        _isLoadingStats = false;
        notifyListeners();
      },
    );
  }

  /// Load weekly activity data
  Future<void> loadWeeklyActivity() async {
    final epoch = _epoch;
    final request = ++_activityRequest;
    _isLoadingActivity = true;
    _activityError = null;
    notifyListeners();

    final result = await getWeeklyActivityUseCase();
    if (epoch != _epoch || request != _activityRequest) return;

    result.fold(
      (failure) {
        _activityError = userErrorText(failure);
        _isLoadingActivity = false;
        notifyListeners();
      },
      (activities) {
        _weeklyActivity = activities;
        _isLoadingActivity = false;
        notifyListeners();
      },
    );
  }

  /// Load recent badges for profile display
  /// Following agent-skills/gamification-achievement-badges pattern
  Future<void> loadRecentBadges() async {
    if (getRecentBadgesUseCase == null) {
      _unlocked = [];
      return;
    }

    final epoch = _epoch;
    final request = ++_badgesRequest;
    _isLoadingBadges = true;
    _badgesError = null;
    notifyListeners();

    try {
      final badges = await getRecentBadgesUseCase!.showcase();
      if (epoch != _epoch || request != _badgesRequest) return;
      _unlocked = badges;
      _isLoadingBadges = false;
      notifyListeners();
    } catch (e) {
      if (epoch != _epoch || request != _badgesRequest) return;
      _badgesError = userErrorText(e);
      _isLoadingBadges = false;
      notifyListeners();
    }
  }

  /// Load all profile data
  Future<void> loadProfileData() async {
    await Future.wait([loadStats(), loadWeeklyActivity(), loadRecentBadges()]);
  }

  /// Refresh all data
  Future<void> refresh() async {
    _statsError = null;
    _activityError = null;
    _badgesError = null;
    await loadProfileData();
  }

  /// Clear all data
  void clear() {
    _epoch++;
    _stats = null;
    _weeklyActivity = [];
    _unlocked = [];
    _isLoadingStats = false;
    _isLoadingActivity = false;
    _isLoadingBadges = false;
    _statsError = null;
    _activityError = null;
    _badgesError = null;
    notifyListeners();
  }
}
