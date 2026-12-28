import 'package:lexilingo_app/features/social/data/datasources/social_remote_datasource.dart';
import 'package:lexilingo_app/features/social/domain/entities/public_profile_entity.dart';
import 'package:lexilingo_app/features/social/domain/entities/social_entities.dart';

/// Repository layer — isolates Provider from raw API calls.
class SocialRepository {
  final SocialRemoteDataSource _remote;

  SocialRepository({required SocialRemoteDataSource remote}) : _remote = remote;

  Future<({List<ActivityFeedItemEntity> activities, bool hasMore})>
  getActivityFeed({int limit = 20, int offset = 0}) =>
      _remote.getActivityFeed(limit: limit, offset: offset);

  Future<({List<UserSocialProfileEntity> users, int total})> getFollowers(
    String userId, {
    int limit = 50,
    int offset = 0,
  }) => _remote.getFollowers(userId, limit: limit, offset: offset);

  Future<({List<UserSocialProfileEntity> users, int total})> getFollowing(
    String userId, {
    int limit = 50,
    int offset = 0,
  }) => _remote.getFollowing(userId, limit: limit, offset: offset);

  Future<PublicProfileEntity> getPublicProfile(String userId) =>
      _remote.getPublicProfile(userId);

  /// Throws the API error, or [SocialException] when the server says no.
  Future<void> followUser(String userId) async {
    if (!await _remote.followUser(userId)) throw const SocialException('');
  }

  Future<void> unfollowUser(String userId) async {
    if (!await _remote.unfollowUser(userId)) throw const SocialException('');
  }

  Future<List<UserSocialProfileEntity>> getSuggestions({
    int limit = 10,
    int offset = 0,
  }) => _remote.getSuggestions(limit: limit, offset: offset);

  Future<List<UserSocialProfileEntity>> searchUsers(
    String query, {
    int limit = 20,
  }) => _remote.searchUsers(query, limit: limit);

  Future<({List<UserSocialProfileEntity> users, bool locationEnabled})>
  getNearbyUsers({int limit = 10, double radiusKm = 25}) =>
      _remote.getNearbyUsers(limit: limit, radiusKm: radiusKm);

  Future<void> updateLocation({
    required bool enabled,
    double? latitude,
    double? longitude,
    double? accuracyMeters,
  }) => _remote.updateLocation(
    enabled: enabled,
    latitude: latitude,
    longitude: longitude,
    accuracyMeters: accuracyMeters,
  );
}

class SocialException implements Exception {
  final String message;
  const SocialException(this.message);

  @override
  String toString() => message;
}
