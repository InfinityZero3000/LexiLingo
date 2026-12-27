import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/navigation/link_routes.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/deep_link_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

ApiErrorException _refused(String code, {String? reason}) => ApiErrorException(
  ErrorResponseEnvelope.fromJson({
    'error': {
      'code': code,
      'message': 'refused',
      if (reason != null) 'details': {'reason': reason},
    },
    'meta': {'request_id': 'r1', 'timestamp': '2026-12-25T00:00:00Z'},
  }),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final service = DeepLinkService.instance;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await service.forgetReferralCode();
  });

  test(
    'a stored code survives a reload, because it lives in storage',
    () async {
      await service.rememberReferralCode('ABCD1234');

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString(DeepLinkService.pendingReferralKey), 'ABCD1234');
      expect(await service.pendingReferralCode(), 'ABCD1234');
    },
  );

  test(
    'a code stored before this page load is claimed and then cleared',
    () async {
      SharedPreferences.setMockInitialValues({
        DeepLinkService.pendingReferralKey: 'WXYZ5678',
      });
      final claimed = <String>[];

      await service.claimPendingReferral((code) async => claimed.add(code));

      expect(claimed, ['WXYZ5678']);
      expect(await service.pendingReferralCode(), isNull);
    },
  );

  for (final code in [
    ErrorCodes.invalidInput,
    ErrorCodes.notFound,
    ErrorCodes.conflict,
    ErrorCodes.validationError,
  ]) {
    test('a definitive refusal ($code) clears the code', () async {
      await service.rememberReferralCode('REFUSED1');
      await service.claimPendingReferral((_) async => throw _refused(code));
      expect(await service.pendingReferralCode(), isNull);
    });
  }

  final kept = <String, Object Function()>{
    'email not verified (403)': () =>
        _refused(ErrorCodes.authForbidden, reason: 'email_unverified'),
    'server error': () => _refused(ErrorCodes.internalError),
    'rate limited': () => _refused(ErrorCodes.rateLimited),
    'auth error': () => _refused(ErrorCodes.authExpired),
    'network error': () => const NetworkException('offline'),
  };
  for (final entry in kept.entries) {
    test('${entry.key} keeps the code for a retry', () async {
      await service.rememberReferralCode('KEEPME12');
      await service.claimPendingReferral((_) async => throw entry.value());
      expect(await service.pendingReferralCode(), 'KEEPME12');
    });
  }

  test('a code only in memory still answers when storage holds none', () async {
    await service.rememberReferralCode('MEMORY12');
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(DeepLinkService.pendingReferralKey);
    expect(await service.pendingReferralCode(), 'MEMORY12');
    await service.forgetReferralCode();
    expect(await service.pendingReferralCode(), isNull);
  });

  test('nothing is sent when no code is waiting', () async {
    var calls = 0;
    await service.claimPendingReferral((_) async => calls++);
    expect(calls, 0);
  });

  group('links on www and on the apex', () {
    for (final host in [
      'www.lexilingo.me',
      'lexilingo.me',
      'WWW.lexilingo.me',
    ]) {
      test('a referral link on $host stores its code', () async {
        service.handleLink(
          Uri.parse('https://$host/referral/HOST1234'),
          isWeb: false,
        );
        await pumpEventQueue();
        expect(await service.pendingReferralCode(), 'HOST1234');
      });
    }

    test('a link on a host the app does not declare is ignored', () async {
      service.handleLink(
        Uri.parse('https://evil.example/referral/EVIL1234'),
        isWeb: false,
      );
      await pumpEventQueue();
      expect(await service.pendingReferralCode(), isNull);
      expect(
        DeepLinkService.linkSegments(
          Uri.parse('https://lexilingo.me.evil.example/course/1'),
          isWeb: false,
        ),
        isNull,
      );
    });

    test('the custom scheme keeps its host as the first segment', () {
      expect(
        DeepLinkService.linkSegments(
          Uri.parse('lexilingo://referral/ABC'),
          isWeb: false,
        ),
        ['referral', 'ABC'],
      );
    });

    test('the scheme Android registers is read the same way', () {
      final manifest = File(
        'android/app/src/main/AndroidManifest.xml',
      ).readAsStringSync();
      expect(manifest, contains('android:scheme="lexilingo-app"'));
      expect(
        DeepLinkService.linkSegments(
          Uri.parse('lexilingo-app://vocabulary/review'),
          isWeb: false,
        ),
        ['vocabulary', 'review'],
      );
    });
  });

  group('web: the page URL is the link', () {
    test('/referral/<code> opened on any host keeps the code', () async {
      service.handleLink(
        Uri.parse('https://preview.vercel.app/referral/WEB12345#/'),
        isWeb: true,
      );
      await pumpEventQueue();
      expect(await service.pendingReferralCode(), 'WEB12345');
    });

    test('a hash referral link keeps the code', () async {
      service.handleLink(
        Uri.parse('https://www.lexilingo.me/#/referral/HASH1234'),
        isWeb: true,
      );
      await pumpEventQueue();
      expect(await service.pendingReferralCode(), 'HASH1234');
    });

    test('other hash routes are left to the router', () {
      expect(
        DeepLinkService.linkSegments(
          Uri.parse('https://www.lexilingo.me/#/course/42'),
          isWeb: true,
        ),
        isEmpty,
      );
    });

    test('a bare referral path stores nothing', () async {
      service.handleLink(
        Uri.parse('https://www.lexilingo.me/referral/'),
        isWeb: true,
      );
      await pumpEventQueue();
      expect(await service.pendingReferralCode(), isNull);
    });
  });

  test('every path the AASA claims opens a route the app resolves', () {
    final aasa =
        jsonDecode(
              File(
                'web/.well-known/apple-app-site-association',
              ).readAsStringSync(),
            )
            as Map<String, dynamic>;
    final details =
        ((aasa['applinks'] as Map<String, dynamic>)['details'] as List).first
            as Map<String, dynamic>;
    final routeKeys = RegExp(r"^\s*'(/[^']*)':", multiLine: true)
        .allMatches(File('lib/main.dart').readAsStringSync())
        .map((m) => m.group(1)!)
        .toSet();
    bool resolves(String route) =>
        routeKeys.contains(Uri.parse(route).path) ||
        parseContentLink(route) != null;

    for (final path in (details['paths'] as List).cast<String>()) {
      final segments = path
          .replaceAll('*', 'abc-123')
          .split('/')
          .where((s) => s.isNotEmpty)
          .toList();
      if (segments.first == 'referral') {
        expect(DeepLinkService.routeFor(segments, const {}), isNull);
        continue;
      }
      for (final query in [
        const <String, String>{},
        const {'course': 'course-9'},
      ]) {
        final route = DeepLinkService.routeFor(segments, query);
        expect(route, isNotNull, reason: path);
        expect(resolves(route!), isTrue, reason: '$path -> $route');
      }
    }
    expect(resolves(coursesListRoute), isTrue);
  });

  group('course and lesson links', () {
    test('a course link opens the course page', () {
      final route = DeepLinkService.routeFor(['course', 'c-1'], const {});
      expect(route, '/course/c-1');
      expect(
        parseContentLink(route),
        isA<CourseLink>().having((l) => l.courseId, 'courseId', 'c-1'),
      );
    });

    test('a lesson link with its course starts the lesson', () {
      final route = DeepLinkService.routeFor(
        ['lesson', 'l-2'],
        const {'course': 'c-1'},
      );
      expect(
        parseContentLink(route),
        isA<LessonLink>()
            .having((l) => l.lessonId, 'lessonId', 'l-2')
            .having((l) => l.courseId, 'courseId', 'c-1'),
      );
    });

    test('a lesson link without a course opens the course list', () {
      expect(
        DeepLinkService.routeFor(['lesson', 'l-2'], const {}),
        coursesListRoute,
      );
    });

    test('malformed or missing ids open the course list', () {
      for (final segments in [
        ['course'],
        ['course', 'a b'],
        ['course', '../admin'],
        ['lesson', 'x' * 81],
      ]) {
        expect(
          DeepLinkService.routeFor(segments, const {'course': 'c-1'}),
          coursesListRoute,
          reason: '$segments',
        );
      }
      expect(parseContentLink('/course/a%20b'), isNull);
      expect(parseContentLink('/lesson/l-2'), isNull);
      expect(parseContentLink('/course/c-1/extra'), isNull);
    });
  });
}
