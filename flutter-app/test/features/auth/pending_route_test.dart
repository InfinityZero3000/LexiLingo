import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/auth_gate.dart';
import 'package:provider/provider.dart';

class _Auth extends ChangeNotifier implements AuthProvider {
  _Auth(this._userId);
  String? _userId;

  void become(String? userId) {
    _userId = userId;
    notifyListeners();
  }

  @override
  bool get isAuthenticated => _userId != null;
  @override
  bool get isCheckingAuth => false;
  @override
  UserEntity? get currentUser => _userId == null
      ? null
      : UserEntity(
          id: _userId!,
          email: 'e@example.com',
          username: 'u',
          displayName: 'U',
          createdAt: DateTime(2026),
        );
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  tearDown(() => PendingRoute.name = null);

  Future<NavigatorState> open(WidgetTester tester, _Auth auth) async {
    await tester.pumpWidget(
      ChangeNotifierProvider<AuthProvider>.value(
        value: auth,
        child: MaterialApp(
          home: const Text('root'),
          routes: {'/settings': (_) => const AuthGate(child: Text('settings'))},
        ),
      ),
    );
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    navigator.pushNamed('/settings');
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    return navigator;
  }

  testWidgets('the screen one account signed out on opens for no other', (
    tester,
  ) async {
    final auth = _Auth('a');
    final navigator = await open(tester, auth);
    // What a deliberate sign-out does: end the session, then go to the root.
    auth.become(null);
    navigator.popUntil((route) => route.isFirst);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));

    expect(PendingRoute.take('b'), isNull);
    expect(PendingRoute.take('a'), isNull, reason: 'dropped, not kept');
  });

  testWidgets('the same account goes back to where its session ended', (
    tester,
  ) async {
    final auth = _Auth('a');
    await open(tester, auth);
    auth.become(null);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(PendingRoute.take('a'), '/settings');
  });

  testWidgets('a link opened signed out waits for whoever signs in', (
    tester,
  ) async {
    await open(tester, _Auth(null));
    expect(PendingRoute.take('b'), '/settings');
  });
}
