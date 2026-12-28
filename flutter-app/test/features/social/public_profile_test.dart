import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/features/social/data/repositories/social_repository.dart';
import 'package:lexilingo_app/features/social/domain/entities/public_profile_entity.dart';
import 'package:lexilingo_app/features/social/domain/entities/social_entities.dart';
import 'package:lexilingo_app/features/social/presentation/providers/social_provider.dart';
import 'package:lexilingo_app/features/social/presentation/screens/public_profile_page.dart';
import 'package:lexilingo_app/features/social/presentation/widgets/activity_text.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

const _leo = {
  'user_id': 'leo',
  'username': 'leo',
  'display_name': 'Leo',
  'level': 7,
  'rank': 'gold',
  'total_xp': 1234,
  'current_streak': 9,
  'followers': 3,
  'following': 2,
  'is_following': false,
  'is_self': false,
  'badges': [
    {'name': 'Server name', 'slug': 'mistake_keeper', 'rarity': 'rare'},
  ],
  'badge_count': 1,
};

class _Repo extends Fake implements SocialRepository {
  _Repo(this.json);

  Map<String, dynamic>? json;

  @override
  Future<PublicProfileEntity> getPublicProfile(String userId) async {
    final found = json;
    if (found != null) return PublicProfileEntity.fromJson(found);
    throw ApiErrorException(
      ErrorResponseEnvelope.fromJson({
        'error': {
          'code': 'NOT_FOUND',
          'message': 'Not found',
          'details': {'reason': 'profile_unavailable'},
        },
        'meta': {'request_id': 'r', 'timestamp': '2026-12-28T00:00:00Z'},
      }),
    );
  }

  @override
  Future<void> followUser(String userId) async {}
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  Future<SocialProvider> pump(
    WidgetTester tester,
    Map<String, dynamic>? json, {
    Widget? home,
  }) async {
    final provider = SocialProvider(repository: _Repo(json));
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en')],
        path: 'assets/i18n',
        fallbackLocale: const Locale('en'),
        startLocale: const Locale('en'),
        assetLoader: const _DiskAssetLoader(),
        child: Builder(
          builder: (context) => ChangeNotifierProvider.value(
            value: provider,
            child: MaterialApp(
              locale: context.locale,
              supportedLocales: context.supportedLocales,
              localizationsDelegates: context.localizationDelegates,
              home: home ?? const PublicProfilePage(userId: 'leo'),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    return provider;
  }

  testWidgets('shows the profile and following it reaches the lists', (
    tester,
  ) async {
    final provider = await pump(tester, _leo);
    expect(find.text('@leo'), findsOneWidget);
    expect(find.text('1,234'), findsOneWidget);
    expect(find.text('Mistake Keeper'), findsOneWidget);

    await tester.tap(find.text('Follow'));
    await tester.pumpAndSettle();
    expect(find.text('Unfollow'), findsOneWidget);
    expect(find.textContaining('Followers: 4'), findsOneWidget);
    expect(provider.following.map((u) => u.userId), ['leo']);
  });

  testWidgets('my own profile has no follow button', (tester) async {
    await pump(tester, {..._leo, 'is_self': true});
    expect(find.text('@leo'), findsOneWidget);
    expect(find.text('Follow'), findsNothing);
  });

  testWidgets('a private profile says so', (tester) async {
    await pump(tester, null);
    expect(
      find.text('This profile is private or no longer exists.'),
      findsOneWidget,
    );
  });

  testWidgets('feed lines are written in the app language', (tester) async {
    ActivityFeedItemEntity item(String type, Map<String, dynamic>? data) =>
        ActivityFeedItemEntity(
          id: type,
          userId: 'leo',
          username: 'leo',
          displayName: 'Leo',
          activityType: type,
          message: 'server text',
          activityData: data,
          createdAt: DateTime(2026),
        );
    await pump(tester, null, home: const SizedBox());
    expect(activityText(item('level_up', {'level': 5})), 'reached level 5');
    expect(
      activityText(item('streak_milestone', {'days': 30})),
      'kept a 30-day streak',
    );
    expect(
      activityText(
        item('achievement', {'slug': 'mistake_keeper', 'name': 'Server name'}),
      ),
      'unlocked the badge “Mistake Keeper”',
    );
    expect(
      activityText(item('league_result', {'place': 2, 'league': 'gold'})),
      'finished #2 in the Gold league',
    );
    expect(activityText(item('level_up', null)), 'server text');
    expect(activityText(item('something_new', {})), 'server text');
  });
}
