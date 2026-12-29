import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_asset_icon.dart';
import 'package:lexilingo_app/features/social/domain/entities/social_entities.dart';

/// What [item] says after the learner's name, in the app's language.
String activityText(ActivityFeedItemEntity item) {
  final data = item.activityData ?? const <String, dynamic>{};
  String? line(String key, Map<String, Object?> values) =>
      values.values.any((value) => value == null)
      ? null
      : key.tr(namedArgs: values.map((k, v) => MapEntry(k, '$v')));

  final text = switch (item.activityType) {
    ActivityFeedItemEntity.typeLevel => line('social.activityLevelUp', {
      'level': data['level'],
    }),
    ActivityFeedItemEntity.typeAchievement => line(
      'social.activityAchievement',
      {'name': _badgeName(data)},
    ),
    ActivityFeedItemEntity.typeStreak => line('social.activityStreak', {
      'days': data['days'],
    }),
    ActivityFeedItemEntity.typeLeague => line('social.activityLeague', {
      'place': data['place'],
      'league': switch (data['league']) {
        final String league => rankDisplayNameFor(league),
        _ => null,
      },
    }),
    _ => null,
  };
  return text ?? item.message;
}

String? _badgeName(Map<String, dynamic> data) {
  final key = 'achievements.catalog.${data['slug']}.name';
  return key.trExists() ? key.tr() : data['name'] as String?;
}
