import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import '../../../core/network/admin_api_error.dart';
import '../data/auth_repository.dart';

/// [forbidden]: signed in, but the account has no admin role.
/// [unauthenticated]: no learner session; the panel closes.
/// [failed]: the account could not be checked (network, server); retry.
enum AuthState { unknown, authenticated, forbidden, unauthenticated, failed }

/// Who is using the panel. There is no admin login: the panel borrows the
/// learner's session and only checks that the account is an admin.
class AuthProvider extends ChangeNotifier {
  AuthProvider({AuthRepository? repository})
    : _repo = repository ?? AuthRepository();

  final AuthRepository _repo;

  AuthState _state = AuthState.unknown;
  AdminUser? _user;
  UiText? _error;

  AuthState get state => _state;
  AdminUser? get user => _user;
  UiText? get errorText => _error;
  bool get isAuthenticated => _state == AuthState.authenticated;
  bool get isSuperAdmin => _user?.isSuperAdmin ?? false;
  bool get hasUserZoneAccess => _user?.hasUserZoneAccess ?? false;

  int _generation = 0;
  @override
  void dispose() {
    ++_generation;
    super.dispose();
  }

  Future<void> init() async {
    final request = ++_generation;
    if (_state != AuthState.unknown) {
      _state = AuthState.unknown;
      _user = null;
      notifyListeners();
    }
    _error = null;
    try {
      final user = await _repo.getMe();
      if (request != _generation) return;
      _user = user;
      if (_user == null) {
        _state = AuthState.unauthenticated;
      } else {
        _state = _user!.mayUsePanel
            ? AuthState.authenticated
            : AuthState.forbidden;
      }
    } catch (e) {
      if (request != _generation) return;
      _user = null;
      _error = AdminApiError.from(e).message;
      _state = AuthState.failed;
    }
    notifyListeners();
  }

  Future<void> retry() => init();
}
