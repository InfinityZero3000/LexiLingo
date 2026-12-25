import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

/// Daily Challenges Provider
/// Manages daily challenges state for gamification UI
/// Clean Architecture: Presentation layer state management
class DailyChallengesProvider extends ChangeNotifier {
  final ProgressRepository _repository;

  DailyChallengesProvider({required ProgressRepository repository})
    : _repository = repository;

  int _generation = 0;
  Future<void>? _challengesLoad;
  bool _disposed = false;

  @override
  void notifyListeners() {
    if (!_disposed) super.notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  // State
  DailyChallengesResponse? _challengesResponse;
  bool _isLoading = false;
  UiText? _errorMessage;
  final Set<String> _claimedRewards = {};
  bool _bonusClaimedLocally = false;

  // Getters
  DailyChallengesResponse? get challengesResponse => _challengesResponse;
  List<DailyChallengeEntity> get challenges =>
      _challengesResponse?.challenges ?? [];
  bool get isLoading => _isLoading;
  String? get errorMessage => _errorMessage?.resolve();

  /// Total number of challenges
  int get totalChallenges => _challengesResponse?.totalChallenges ?? 0;

  /// Number of completed challenges
  int get completedCount => _challengesResponse?.totalCompleted ?? 0;

  /// Whether all challenges are completed
  bool get allCompleted => _challengesResponse?.allCompleted ?? false;

  /// Bonus XP for completing all challenges
  int get bonusXp => _challengesResponse?.bonusXp ?? 0;

  /// When today's quests reset: the end of the learner's day, from the server.
  DateTime? get dayEndsAt => _challengesResponse?.dayEndsAt;

  /// Total XP earned so far
  int get xpEarned => _challengesResponse?.xpEarned ?? 0;

  /// Total available XP
  int get totalXpAvailable => _challengesResponse?.totalXpAvailable ?? 0;

  /// Progress as percentage (0.0 - 1.0)
  double get progress => _challengesResponse?.progress ?? 0.0;

  /// Whether the all-challenges bonus has been claimed today
  bool get bonusClaimed =>
      _bonusClaimedLocally || (_challengesResponse?.bonusClaimed ?? false);

  /// Check if a reward has been claimed (server state, plus this session's claims)
  bool isRewardClaimed(String challengeId) =>
      _claimedRewards.contains(challengeId) ||
      challenges.any((c) => c.id == challengeId && c.isClaimed);

  /// Load daily challenges from API
  final Freshness _challengesFreshness = Freshness();

  /// [maxAge] lets passive callers (a screen opening) skip a reload of challenges read that recently.
  Future<void> loadChallenges({Duration? maxAge}) {
    if (_challengesResponse != null && _challengesFreshness.isFresh(maxAge)) {
      return Future<void>.value();
    }
    final inFlight = _challengesLoad;
    if (inFlight != null) return inFlight;
    final run = _loadChallenges();
    _challengesLoad = run;
    return run.whenComplete(() {
      if (identical(_challengesLoad, run)) _challengesLoad = null;
    });
  }

  Future<void> _loadChallenges() async {
    _isLoading = true;
    _errorMessage = null;
    notifyListeners();

    final generation = _generation;
    final result = await _repository.getDailyChallenges();
    if (generation != _generation) return;

    result.fold(
      (failure) {
        _errorMessage = UiText.failure(failure);
      },
      (response) {
        _challengesResponse = response;
        _challengesFreshness.mark();
        // The server reports is_claimed / bonus_claimed, so local claims only
        // bridge the gap until this fresh response arrives.
        _claimedRewards.clear();
        _bonusClaimedLocally = false;
      },
    );

    _isLoading = false;
    notifyListeners();
  }

  /// Claim reward for a completed challenge
  Future<bool> claimReward(String challengeId) async {
    // Check if already claimed
    if (_claimedRewards.contains(challengeId)) {
      _errorMessage = UiText.key('dailyChallenges.rewardAlreadyClaimed');
      notifyListeners();
      return false;
    }

    // Find the challenge
    final challenge = challenges.firstWhere(
      (c) => c.id == challengeId,
      orElse: () => throw Exception('Challenge not found'),
    );

    // Check if completed
    if (!challenge.isCompleted) {
      _errorMessage = UiText.key('dailyChallenges.challengeNotCompleted');
      notifyListeners();
      return false;
    }

    _isLoading = true;
    notifyListeners();

    final generation = _generation;
    final result = await _repository.claimChallengeReward(challengeId);
    if (generation != _generation) return false;

    bool success = false;
    result.fold(
      (failure) {
        _errorMessage = UiText.failure(failure);
      },
      (data) {
        _claimedRewards.add(challengeId);
        success = true;
      },
    );

    _isLoading = false;
    notifyListeners();
    return success;
  }

  /// Claim the bonus for completing every challenge today
  Future<bool> claimBonus() async {
    if (!allCompleted || bonusClaimed) return false;

    _isLoading = true;
    notifyListeners();

    final generation = _generation;
    final result = await _repository.claimDailyBonus();
    if (generation != _generation) return false;

    bool success = false;
    result.fold((failure) => _errorMessage = UiText.failure(failure), (_) {
      _bonusClaimedLocally = true;
      success = true;
    });

    _isLoading = false;
    notifyListeners();
    return success;
  }

  /// Refresh challenges (reload from API)
  Future<void> refresh() async {
    await loadChallenges();
  }

  /// Clear error message
  void clearError() {
    _errorMessage = null;
    notifyListeners();
  }

  /// Reset state (for logout)
  void reset() {
    _generation++;
    _challengesFreshness.invalidate();
    _challengesLoad = null;
    _challengesResponse = null;
    _isLoading = false;
    _errorMessage = null;
    _claimedRewards.clear();
    _bonusClaimedLocally = false;
    notifyListeners();
  }
}
