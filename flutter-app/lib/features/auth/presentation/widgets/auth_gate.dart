import 'package:lexilingo_app/core/navigation/word_link.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/app_splash.dart';
import 'package:provider/provider.dart';

import '../providers/auth_provider.dart';

/// The route a signed-out visitor asked for, replayed once they sign in.
abstract final class PendingRoute {
  static String? _name;
  static String? _owner;

  static String? get name => _name;

  static set name(String? value) {
    _name = value;
    _owner = null;
  }

  /// [owner] is the account whose session ended on that screen; it reopens for
  /// nobody else.
  static void remember(String route, {required String? owner}) {
    _name = route;
    _owner = owner;
  }

  static String? take(String? userId) {
    final value = _owner == null || _owner == userId ? _name : null;
    name = null;
    return value;
  }
}

/// Keeps signed-out visitors off learner screens that would only fetch 401s.
///
/// A deep link (web URL) pushes the screen on top of [AuthWrapper], so the
/// guard remembers the route, pops back to the root where the login page
/// lives, and [AuthWrapper] reopens the route after sign-in.
class AuthGate extends StatefulWidget {
  final Widget child;

  const AuthGate({super.key, required this.child});

  @override
  State<AuthGate> createState() => _AuthGateState();
}

class _AuthGateState extends State<AuthGate> {
  bool _redirecting = false;
  String? _userId;

  void _redirectToLogin() {
    if (_redirecting) return;
    _redirecting = true;
    final route = ModalRoute.of(context);
    final name = route?.settings.name;
    if (name != null && name != '/' && route?.settings.arguments == null) {
      PendingRoute.remember(name, owner: _userId);
    } else if (name == dailyWordPath && route?.settings.arguments is Map) {
      PendingRoute.remember(
        dailyWordRoute((route!.settings.arguments as Map)['vocabulary_id']),
        owner: _userId,
      );
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      Navigator.of(context).popUntil((r) => r.isFirst);
    });
  }

  @override
  Widget build(BuildContext context) {
    final AuthProvider auth;
    try {
      auth = Provider.of<AuthProvider>(context);
    } on ProviderNotFoundException {
      return widget.child;
    }

    if (auth.isAuthenticated) {
      _redirecting = false;
      _userId = auth.currentUser?.id;
      return widget.child;
    }
    if (!auth.isCheckingAuth) _redirectToLogin();
    return const Scaffold(body: AppSplash());
  }
}
