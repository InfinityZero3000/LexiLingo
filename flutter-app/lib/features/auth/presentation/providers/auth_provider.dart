import 'dart:async';
import 'dart:typed_data';
import 'package:lexilingo_app/core/auth/popup_loading.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';

import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/deep_link_service.dart';
import 'package:lexilingo_app/core/services/firebase_messaging_service.dart';
import 'package:lexilingo_app/core/services/apple_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/services/session_expired_service.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_apple_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';

import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';

/// What opening an email verification link did.
enum VerifyEmailOutcome {
  signedIn,
  verified,

  /// The link itself is no use any more.
  failed,

  /// The answer never came or refused this attempt; the link may still work.
  tryAgain,

  /// Nothing changed yet: ask for the password chosen at registration.
  needsPassword,

  /// The same, for an account that has no password to confirm.
  needsNewPassword,
}

enum FacebookMergeStep { none, proveWithGoogle, confirmFacebook, signInToMerge }

/// A Facebook sign-in the backend refused until its owner proves the account.
class _PendingMerge {
  _PendingMerge(this.idToken, this.email, this.methods);

  final String idToken;
  final String? email;
  final List<String> methods;
  final DateTime _since = DateTime.now();

  /// Firebase ID tokens live an hour.
  bool get expired =>
      DateTime.now().difference(_since) > const Duration(minutes: 50);
}

class AuthProvider extends ChangeNotifier {
  final SignInWithGoogleUseCase signInWithGoogleUseCase;
  final SignInWithFacebookUseCase signInWithFacebookUseCase;
  final SignInWithEmailPasswordUseCase signInWithEmailPasswordUseCase;
  final SignOutUseCase signOutUseCase;
  final GetCurrentUserUseCase getCurrentUserUseCase;
  final RegisterUseCase registerUseCase;
  final AuthRepository authRepository;
  final GoogleSignInService googleSignInService;
  final FacebookSignInService facebookSignInService;
  final SignInWithAppleUseCase signInWithAppleUseCase;
  final AppleSignInService appleSignInService;

  /// The learner this device last confirmed with the server. With it a cold
  /// start opens the app at once, offline included, and the network only
  /// confirms; without it every start waits on the network and any hiccup lands
  /// a signed-in learner on the login page.
  final Future<UserEntity?> Function()? loadCachedUser;

  UserEntity? _user;
  Future<void>? _userRefresh;
  Timer? _profileRetry;
  int _profileRetries = 0;
  final Freshness _userFreshness = Freshness();
  String? _userFreshFor;
  bool _isLoading = false;
  // Closing a popup releases loading before Firebase settles. A new action
  // supersedes that pending result without shortening Firebase's grace period.
  int _authOperation = 0;
  void Function()? _stopPopupWatch;
  final void Function() Function(void Function()) popupClosureWatcher;

  int _beginAuthOperation() {
    // A new account operation must not reuse a refresh owned by the old one.
    // The operation guard below also prevents its late result from landing.
    _userRefresh = null;
    _userFreshness.invalidate();
    _stopPopupWatch?.call();
    _stopPopupWatch = null;
    _isLoading = true;
    return ++_authOperation;
  }

  void _watchPopup(int operation) {
    _stopPopupWatch = popupClosureWatcher(() {
      if (_disposed || operation != _authOperation) return;
      _isLoading = false;
      notifyListeners();
    });
  }

  bool _isCurrentOperation(int operation) =>
      !_disposed && operation == _authOperation;
  bool _isCheckingAuth = true;
  bool _isJustLoggedIn = false;
  UiText? _errorMessage;
  bool _emailTaken = false;
  FacebookLinkRequired? _pendingFacebookLink;
  bool _awaitingFacebookConfirm = false;
  _PendingMerge? _pendingMerge;
  UiText? _accountNotice;
  late final StreamSubscription<void> _sessionExpiredSub;

  AuthProvider({
    required this.signInWithGoogleUseCase,
    required this.signInWithFacebookUseCase,
    required this.signInWithEmailPasswordUseCase,
    required this.signOutUseCase,
    required this.getCurrentUserUseCase,
    required this.registerUseCase,
    required this.authRepository,
    required this.googleSignInService,
    required this.facebookSignInService,
    SignInWithAppleUseCase? signInWithAppleUseCase,
    AppleSignInService? appleSignInService,
    this.loadCachedUser,
    this.popupClosureWatcher = watchAuthPopupClosure,
    Future<void> Function(String code)? claimReferral,
  }) : signInWithAppleUseCase =
           signInWithAppleUseCase ?? SignInWithAppleUseCase(authRepository),
       appleSignInService = appleSignInService ?? AppleSignInService(),
       _claimReferral = claimReferral ?? _postReferralClaim {
    _checkCurrentUser();
    _sessionExpiredSub = SessionExpiredService.instance.onSessionExpired.listen(
      (_) => _onSessionExpired(),
    );
  }

  void _onSessionExpired() {
    final ended = _user?.id;
    // A visitor with no session keeps the merge they are in the middle of.
    if (ended != null) _forgetAccountState();
    // The server may have dropped this device with the session; the next sign-in registers it again.
    unawaited(FirebaseMessagingService.instance.clearRegisteredToken());
    unawaited(PurchasesService.instance.logout());
    _user = null;
    _errorMessage = null;
    _isJustLoggedIn = false;
    UserScopeService.clearActiveUserId(expected: ended);
    notifyListeners();
  }

  bool _disposed = false;

  @override
  void dispose() {
    _disposed = true;
    _stopPopupWatch?.call();
    _profileRetry?.cancel();
    _sessionExpiredSub.cancel();
    super.dispose();
  }

  /// The session check and the sign-in flows finish after awaits; the learner
  /// may have left by then, and notifying a disposed notifier throws.
  @override
  void notifyListeners() {
    if (_disposed) return;
    super.notifyListeners();
  }

  // Getters
  UserEntity? get user => _user;
  UserEntity? get currentUser => _user;
  bool get isAuthenticated => _user != null;
  bool get isLoading => _isLoading;
  bool get isCheckingAuth => _isCheckingAuth;
  bool get isJustLoggedIn => _isJustLoggedIn;
  String? get errorMessage => _errorMessage?.resolve();

  /// The last sign-up was refused because the address already has an account.
  bool get emailTaken => _emailTaken;

  /// What stands between the learner and a merged Facebook sign-in.
  FacebookMergeStep get facebookMergeStep {
    if (_awaitingFacebookConfirm) return FacebookMergeStep.confirmFacebook;
    if (_pendingFacebookLink != null) return FacebookMergeStep.proveWithGoogle;
    if (_pendingMerge != null) return FacebookMergeStep.signInToMerge;
    return FacebookMergeStep.none;
  }

  String? get facebookMergeEmail =>
      _pendingFacebookLink?.email ?? _pendingMerge?.email;

  bool get facebookMergeAllowsGoogle =>
      _pendingMerge?.methods.contains('google') ?? false;

  bool get facebookMergeAllowsPassword =>
      _pendingMerge?.methods.contains('password') ?? false;

  /// A one-off message about the account, for whoever shows it first.
  String? takeAccountNotice() {
    final notice = _accountNotice?.resolve();
    _accountNotice = null;
    return notice;
  }

  void dismissFacebookLink() {
    _clearFacebookMerge();
    notifyListeners();
  }

  void _clearFacebookMerge() {
    if (_awaitingFacebookConfirm) unawaited(facebookSignInService.cancelLink());
    _awaitingFacebookConfirm = false;
    _pendingFacebookLink = null;
    _pendingMerge = null;
  }

  /// Nothing about one account may reach the next one.
  void _forgetAccountState() {
    _clearFacebookMerge();
    _accountNotice = null;
  }

  /// Runs after a sign-in other than Facebook: it proved the account, so the
  /// Facebook sign-in waiting for it can be merged.
  Future<void> _applyPendingMerge(UserEntity user) async {
    final merge = _pendingMerge;
    _pendingMerge = null;
    if (merge == null) return;

    final email = merge.email;
    if (email != null && email.toLowerCase() != user.email.toLowerCase()) {
      _accountNotice = const UiText.key('auth.fbMergeOtherAccount');
    } else if (merge.expired) {
      _accountNotice = const UiText.key('auth.fbMergeLater');
    } else {
      final result = await authRepository.linkFacebook(merge.idToken);
      if (_user?.id != user.id) return;
      _accountNotice = UiText.key(
        result.isRight() ? 'auth.fbMerged' : 'auth.fbMergeLater',
      );
    }
    notifyListeners();
  }

  // Clear just logged in flag (call after welcome screen)
  void clearJustLoggedIn() {
    _isJustLoggedIn = false;
    notifyListeners();
  }

  /// Concurrent calls share one `/users/me`. [maxAge] lets passive callers skip
  /// a reload for the same user fetched that recently.
  Future<void> refreshCurrentUser({Duration? maxAge}) {
    final current = _user;
    if (current != null &&
        current.id == _userFreshFor &&
        _userFreshness.isFresh(maxAge)) {
      return Future<void>.value();
    }
    final inFlight = _userRefresh;
    if (inFlight != null) return inFlight;
    final run = _refreshCurrentUser();
    _userRefresh = run;
    return run.whenComplete(() {
      if (identical(_userRefresh, run)) _userRefresh = null;
    });
  }

  Future<void> _refreshCurrentUser() async {
    final userId = _user?.id;
    final operation = _authOperation;
    final result = await getCurrentUserUseCase(NoParams());
    if (_disposed || operation != _authOperation || _user?.id != userId) return;
    final before = _user;
    result.fold((failure) => _errorMessage = _getFailureMessage(failure), (
      user,
    ) {
      _user = user;
      _errorMessage = null;
      _markUserFresh(user);
      _claimIfJustVerified(before, user);
    });
    notifyListeners();
  }

  static const _profileRetryDelays = [
    Duration(seconds: 2),
    Duration(seconds: 5),
    Duration(seconds: 15),
    Duration(seconds: 30),
    Duration(minutes: 1),
  ];

  /// Keeps asking for the real profile while [currentUser] is provisional.
  /// The app stays open meanwhile, so a failed try reports nothing.
  void ensureRealProfile() {
    if (_disposed || _user?.isProvisional != true) {
      _profileRetries = 0;
      return;
    }
    if (_profileRetry != null) return;
    final last = _profileRetryDelays.length - 1;
    final delay =
        _profileRetryDelays[_profileRetries > last ? last : _profileRetries];
    _profileRetries++;
    _profileRetry = Timer(delay, () async {
      try {
        if (_user?.isProvisional == true) await _refreshProvisionalUser();
      } finally {
        _profileRetry = null;
        ensureRealProfile();
      }
    });
  }

  Future<void> _refreshProvisionalUser() async {
    final userId = _user?.id;
    final operation = _authOperation;
    final result = await getCurrentUserUseCase(NoParams());
    if (!_isCurrentOperation(operation) || _user?.id != userId) return;
    final before = _user;
    result.fold((_) {}, (user) {
      _user = user;
      _markUserFresh(user);
      _claimIfJustVerified(before, user);
      notifyListeners();
    });
  }

  /// The next passive [refreshCurrentUser] refetches; call after learning activity.
  void invalidateFreshness() => _userFreshness.invalidate();

  void _markUserFresh(UserEntity user) {
    _userFreshFor = user.id;
    _userFreshness.mark();
  }

  // Check current user on app start
  Future<void> _checkCurrentUser() async {
    try {
      _isCheckingAuth = true;
      notifyListeners();

      // Web redirect flow: if we just came back from Google, finish backend
      // sign-in before checking stored session.
      final pendingGoogleIdToken = await googleSignInService
          .consumePendingWebRedirectIdToken();
      if (pendingGoogleIdToken != null) {
        await _authenticateWithGoogleIdToken(pendingGoogleIdToken);
        return;
      }

      // Fast-path: if there are no local tokens, skip network call completely.
      final hasStoredSession = await authRepository.isAuthenticated();
      if (!hasStoredSession) {
        _user = null;
        _errorMessage = null;
        UserScopeService.clearActiveUserId();
        return;
      }

      final cached = await _readCachedUser();
      if (cached != null) {
        await UserScopeService.setActiveUserId(cached.id);
        _user = cached;
        _errorMessage = null;
        unawaited(_confirmCachedSession(cached.id));
        return;
      }

      // Nothing cached yet (first start after an update): the refresh inside
      // this call can take up to 15 s on a slow link, so wait longer than that
      // rather than send a learner with a valid session to the login page.
      final result = await getCurrentUserUseCase(NoParams()).timeout(
        const Duration(seconds: 20),
        onTimeout: () => Left(AuthFailure('Auth check timed out')),
      );
      result.fold(
        (failure) {
          // Don't show error for AuthFailure (401) - user just not logged in
          if (failure is AuthFailure || failure is UnauthorizedFailure) {
            _errorMessage = null; // Silent - normal state when not logged in
          } else {
            _errorMessage = _getFailureMessage(failure);
          }
          _user = null;
          UserScopeService.clearActiveUserId();
        },
        (user) {
          _user = user;
          _errorMessage = null;
          _markUserFresh(user);
          if (sl.isRegistered<ApiClient>()) {
            unawaited(
              FirebaseMessagingService.instance.registerTokenWithBackend(
                sl<ApiClient>(),
              ),
            );
          }
        },
      );
    } catch (e) {
      debugPrint("Check current user error: $e");
      // Don't show error for auth check failures - user just not logged in
      _errorMessage = null;
      _user = null;
      UserScopeService.clearActiveUserId();
    } finally {
      _isCheckingAuth = false;
      notifyListeners();
    }
  }

  Future<UserEntity?> _readCachedUser() async {
    try {
      return await loadCachedUser?.call();
    } catch (e) {
      debugPrint('Cached session user unreadable: $e');
      return null;
    }
  }

  /// Confirms, behind an already open app, that the cached learner still has a
  /// session. The session ends only when the server refuses the refresh token:
  /// that clears the tokens and reaches [_onSessionExpired] through
  /// [SessionExpiredService]. Being offline, a restarting server or a timeout
  /// prove nothing about the session, so they change nothing.
  Future<void> _confirmCachedSession(String userId) async {
    final result = await getCurrentUserUseCase(NoParams()).timeout(
      const Duration(seconds: 30),
      onTimeout: () => const Left(NetworkFailure('Session check timed out')),
    );
    // Signed out, expired or switched account while the request was in flight.
    if (_user?.id != userId) return;

    final confirmed = result.fold((_) => null, (user) => user);
    if (confirmed != null) {
      _claimIfJustVerified(_user, confirmed);
      _user = confirmed;
      _errorMessage = null;
      _markUserFresh(confirmed);
      notifyListeners();
      if (sl.isRegistered<ApiClient>()) {
        unawaited(
          FirebaseMessagingService.instance.registerTokenWithBackend(
            sl<ApiClient>(),
          ),
        );
      }
      return;
    }
    if (!await authRepository.isAuthenticated() && _user?.id == userId) {
      _onSessionExpired();
    }
  }

  // Sign in with Google
  Future<void> signInWithGoogle() async {
    // [_pendingMerge] stays: this sign-in may be what proves the account.
    _pendingFacebookLink = null;
    final operation = _beginAuthOperation();
    try {
      _watchPopup(operation);
      _errorMessage = null;
      notifyListeners();

      // Get real ID token from Google Sign-In
      final idToken = await googleSignInService.signIn();
      if (!_isCurrentOperation(operation)) return;
      _stopPopupWatch?.call();
      if (idToken == GoogleSignInService.redirectInProgressMarker) {
        // Redirect flow has started, browser will navigate away.
        _errorMessage = null;
        _isLoading = false;
        notifyListeners();
        return;
      }

      if (idToken == null) {
        final signInError = googleSignInService.lastError?.toLowerCase();
        // Closing the window is a choice, not an error to report.
        if (signInError != null && !signInError.contains('cancelled')) {
          _errorMessage = _parseErrorMessage(googleSignInService.lastError!);
        }
        _isLoading = false;
        notifyListeners();
        return;
      }

      _isLoading = true;
      notifyListeners();
      await _authenticateWithGoogleIdToken(idToken);
    } catch (e) {
      if (!_isCurrentOperation(operation)) return;
      debugPrint("Google sign in error: $e");
      _errorMessage = _parseErrorMessage(e.toString());
      _user = null;
      _isJustLoggedIn = false;
    } finally {
      if (_isCurrentOperation(operation)) {
        _stopPopupWatch?.call();
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  Future<void> _authenticateWithGoogleIdToken(String idToken) async {
    debugPrint('Google ID token obtained (length: ${idToken.length})');

    final result = await signInWithGoogleUseCase(
      SignInWithGoogleParams(idToken: idToken),
    );

    result.fold(
      (failure) {
        _errorMessage = _getFailureMessage(failure);
        _user = null;
        _isJustLoggedIn = false;
      },
      (user) {
        _user = user;
        _errorMessage = null;
        _isJustLoggedIn = true;
        FirebaseMessagingService.instance.registerTokenWithBackend(
          sl<ApiClient>(),
        );
        unawaited(_claimPendingReferral());
        unawaited(_applyPendingMerge(user));
      },
    );
  }

  /// Sign in with Apple (iOS only; see [AppleSignInService.isSupported]).
  Future<void> signInWithApple() async {
    // [_pendingMerge] stays: like Google, this sign-in may prove the account.
    _pendingFacebookLink = null;
    final operation = _beginAuthOperation();
    try {
      _errorMessage = null;
      notifyListeners();

      final credential = await appleSignInService.signIn();
      if (!_isCurrentOperation(operation)) return;
      if (credential == null) {
        final error = appleSignInService.lastError;
        if (error != null) _errorMessage = _parseErrorMessage(error);
        return;
      }

      final result = await signInWithAppleUseCase(
        SignInWithAppleParams(
          identityToken: credential.identityToken,
          rawNonce: credential.rawNonce,
          givenName: credential.givenName,
          familyName: credential.familyName,
        ),
      );
      if (!_isCurrentOperation(operation)) return;
      result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          _user = null;
          _isJustLoggedIn = false;
        },
        (user) {
          _user = user;
          _errorMessage = null;
          _isJustLoggedIn = true;
          FirebaseMessagingService.instance.registerTokenWithBackend(
            sl<ApiClient>(),
          );
          unawaited(_claimPendingReferral());
          unawaited(_applyPendingMerge(user));
        },
      );
    } catch (e) {
      if (!_isCurrentOperation(operation)) return;
      debugPrint('Apple sign in error: $e');
      _errorMessage = _parseErrorMessage(e.toString());
      _user = null;
      _isJustLoggedIn = false;
    } finally {
      if (_isCurrentOperation(operation)) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  // Sign in with Facebook
  Future<void> signInWithFacebook() {
    _clearFacebookMerge();
    // Get Firebase ID token via Facebook authentication
    return _completeFacebookSignIn(facebookSignInService.signIn);
  }

  /// First merge step after Firebase reports the email as taken. Call from a tap.
  Future<void> linkFacebookWithGoogle() {
    final request = _pendingFacebookLink;
    if (request == null) return Future<void>.value();
    _pendingFacebookLink = null;
    return _completeFacebookSignIn(
      () => facebookSignInService.linkWithGoogle(request),
    );
  }

  /// Second step, when Facebook needs its own popup. Call from a tap.
  Future<void> finishFacebookLink() {
    if (!_awaitingFacebookConfirm) return Future<void>.value();
    _awaitingFacebookConfirm = false;
    return _completeFacebookSignIn(facebookSignInService.attachFacebook);
  }

  Future<void> _completeFacebookSignIn(
    Future<String?> Function() obtainIdToken,
  ) async {
    final operation = _beginAuthOperation();
    try {
      _watchPopup(operation);
      _errorMessage = null;
      notifyListeners();

      // Null is a closed window: nothing to report.
      final idToken = await obtainIdToken();
      if (!_isCurrentOperation(operation)) return;
      _stopPopupWatch?.call();
      if (idToken == null) return;
      _isLoading = true;
      notifyListeners();

      final result = await signInWithFacebookUseCase(
        SignInWithFacebookParams(idToken: idToken),
      );

      result.fold(
        (failure) {
          if (failure is AccountLinkRequiredFailure) {
            _pendingMerge = _PendingMerge(
              idToken,
              FacebookSignInService.emailOf(idToken),
              failure.methods,
            );
          } else {
            _errorMessage = _getFailureMessage(failure);
          }
          _user = null;
          _isJustLoggedIn = false;
        },
        (user) {
          _user = user;
          _errorMessage = null;
          _isJustLoggedIn = true;
          FirebaseMessagingService.instance.registerTokenWithBackend(
            sl<ApiClient>(),
          );
          unawaited(_claimPendingReferral());
        },
      );
    } on FacebookLinkRequired catch (link) {
      if (!_isCurrentOperation(operation)) return;
      _pendingFacebookLink = link;
    } on FacebookConfirmRequired {
      if (!_isCurrentOperation(operation)) return;
      _awaitingFacebookConfirm = true;
    } catch (e) {
      if (!_isCurrentOperation(operation)) return;
      debugPrint("Facebook sign in error: $e");
      _errorMessage = _parseErrorMessage(e.toString());
      _user = null;
      _isJustLoggedIn = false;
    } finally {
      if (_isCurrentOperation(operation)) {
        _stopPopupWatch?.call();
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  // Sign in with email and password
  Future<void> signInWithEmailPassword(String email, String password) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final params = SignInWithEmailPasswordParams(
        email: email,
        password: password,
      );

      final result = await signInWithEmailPasswordUseCase(params);

      result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          _user = null;
          _isJustLoggedIn = false;
        },
        (user) {
          _user = user;
          _errorMessage = null;
          _isJustLoggedIn = true;
          FirebaseMessagingService.instance.registerTokenWithBackend(
            sl<ApiClient>(),
          );
          unawaited(_claimPendingReferral());
          unawaited(_applyPendingMerge(user));
        },
      );
    } catch (e) {
      debugPrint("Email sign in error: $e");
      _errorMessage = _parseErrorMessage(e.toString());
      _user = null;
      _isJustLoggedIn = false;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Request password reset link/email.
  Future<bool> requestPasswordReset(String email) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final result = await authRepository.requestPasswordReset(email);

      return result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          return false;
        },
        (_) {
          _errorMessage = null;
          return true;
        },
      );
    } catch (e) {
      _errorMessage = _parseErrorMessage(e.toString());
      return false;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Resend verification email.
  Future<bool> resendVerificationEmail(String email) async {
    final userId = _user?.id;
    final operation = _beginAuthOperation();
    try {
      _errorMessage = null;
      notifyListeners();

      final ownsEmail =
          _user?.email.trim().toLowerCase() == email.trim().toLowerCase();
      final result = ownsEmail
          ? await authRepository.resendCurrentUserVerificationEmail()
          : await authRepository.resendVerificationEmail(email);
      if (!_isCurrentOperation(operation) || _user?.id != userId) return false;

      return result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          return false;
        },
        (_) {
          _errorMessage = null;
          return true;
        },
      );
    } catch (e) {
      if (!_isCurrentOperation(operation) || _user?.id != userId) return false;
      _errorMessage = _parseErrorMessage(e.toString());
      return false;
    } finally {
      if (_isCurrentOperation(operation)) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  Future<bool> changeUnverifiedEmail({
    required String email,
    required String currentPassword,
  }) async {
    final userId = _user?.id;
    if (userId == null) return false;
    final operation = _beginAuthOperation();
    _errorMessage = null;
    notifyListeners();
    try {
      final result = await authRepository.changeUnverifiedEmail(
        email: email.trim(),
        currentPassword: currentPassword,
      );
      if (!_isCurrentOperation(operation) || _user?.id != userId) return false;
      return result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          return false;
        },
        (updatedUser) {
          _user = updatedUser;
          return true;
        },
      );
    } catch (e) {
      if (_isCurrentOperation(operation) && _user?.id == userId) {
        _errorMessage = _parseErrorMessage(e.toString());
      }
      return false;
    } finally {
      if (_isCurrentOperation(operation)) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  static const _deadLinkMessages = {
    'invalid or expired verification token',
    'user not found',
    'user account is inactive',
  };

  /// Browser links finish verification without creating a browser session.
  Future<VerifyEmailOutcome> verifyEmailLink(
    String token, {
    String? password,
    String? newPassword,
  }) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final result = await authRepository.confirmEmail(
        token,
        signIn: !kIsWeb,
        password: password,
        newPassword: newPassword,
      );
      return result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          return _deadLinkMessages.contains(failure.message.toLowerCase())
              ? VerifyEmailOutcome.failed
              : VerifyEmailOutcome.tryAgain;
        },
        (answer) {
          if (answer.needsPassword) {
            return answer.hasPassword
                ? VerifyEmailOutcome.needsPassword
                : VerifyEmailOutcome.needsNewPassword;
          }
          final user = answer.user;
          if (user == null) return VerifyEmailOutcome.verified;
          _user = user;
          _isJustLoggedIn = true;
          FirebaseMessagingService.instance.registerTokenWithBackend(
            sl<ApiClient>(),
          );
          unawaited(_claimPendingReferral());
          unawaited(_applyPendingMerge(user));
          return VerifyEmailOutcome.signedIn;
        },
      );
    } catch (e) {
      _errorMessage = _parseErrorMessage(e.toString());
      return VerifyEmailOutcome.tryAgain;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Reset password with token from email link.
  Future<bool> resetPassword({
    required String token,
    required String newPassword,
  }) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final result = await authRepository.resetPassword(
        token: token,
        newPassword: newPassword,
      );

      return result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          return false;
        },
        (_) {
          _errorMessage = null;
          return true;
        },
      );
    } catch (e) {
      _errorMessage = _parseErrorMessage(e.toString());
      return false;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  final Future<void> Function(String code) _claimReferral;

  static Future<void> _postReferralClaim(String code) =>
      sl<ApiClient>().post('/referral/claim/$code', body: {});

  // Claim a pending referral code stored by DeepLinkService before sign-in.
  Future<void> _claimPendingReferral() =>
      DeepLinkService.instance.claimPendingReferral(_claimReferral);

  /// A claim refused as unverified waits for this: retry once the email is.
  void _claimIfJustVerified(UserEntity? before, UserEntity after) {
    if (before != null &&
        before.id == after.id &&
        !before.isVerified &&
        after.isVerified) {
      unawaited(_claimPendingReferral());
    }
  }

  // Sign out
  Future<void> signOut() async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();
      _forgetAccountState();

      // Needs the live session, so it goes before the sign-out request.
      await FirebaseMessagingService.instance.unregisterFromBackend(
        sl<ApiClient>(),
      );
      await googleSignInService.signOut();
      await signOutUseCase(NoParams());
      // Clear stored FCM token so it gets re-registered on next login
      await FirebaseMessagingService.instance.clearRegisteredToken();
      unawaited(PurchasesService.instance.logout());
      _user = null;
    } catch (e) {
      debugPrint("Sign out error: $e");
      _errorMessage = _parseErrorMessage(e.toString());
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  // Permanently delete current user account (GDPR hard delete)
  Future<void> deleteAccount() async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final apiClient = sl<ApiClient>();
      await apiClient.delete('/users/me/permanent');
      _forgetAccountState();

      await googleSignInService.signOut();
      await signOutUseCase(NoParams());
      await FirebaseMessagingService.instance.clearRegisteredToken();
      unawaited(PurchasesService.instance.logout());
      _user = null;
    } catch (e) {
      debugPrint("Delete account error: $e");
      _errorMessage = _parseErrorMessage(e.toString());
      rethrow;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  // Register new user
  Future<void> register({
    required String email,
    required String username,
    required String password,
    String? displayName,
  }) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      _emailTaken = false;
      notifyListeners();

      final params = RegisterParams(
        email: email,
        username: username,
        password: password,
        displayName: displayName,
      );

      final result = await registerUseCase(params);

      result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          _emailTaken = failure is EmailTakenFailure;
          _user = null;
          _isJustLoggedIn = false;
        },
        (_) {
          _user = null;
          _errorMessage = null;
          _isJustLoggedIn = false;
        },
      );
    } catch (e) {
      debugPrint("Register error: $e");
      _errorMessage = _parseErrorMessage(e.toString());
      _user = null;
      _isJustLoggedIn = false;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  // Update user profile (display name, avatar)
  Future<void> updateProfile({String? displayName, String? avatarUrl}) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final result = await authRepository.updateProfile(
        displayName: displayName,
        avatarUrl: avatarUrl,
      );

      result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          throw Exception(_errorMessage);
        },
        (updatedUser) {
          _user = updatedUser;
          _errorMessage = null;
        },
      );
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Saves which language Lexi explains in.
  Future<bool> updateLexiReplyLanguage(String value) => _saveChoice(
    (user) => user.lexiReplyLanguage,
    (user, choice) => user.copyWith(lexiReplyLanguage: choice),
    value,
    () => authRepository.updateProfile(lexiReplyLanguage: value),
  );

  Future<bool> updateProfilePublic(bool value) => _saveChoice(
    (user) => user.profilePublic,
    (user, choice) => user.copyWith(profilePublic: choice),
    value,
    () => authRepository.updateProfile(profilePublic: value),
  );

  /// The choice shows at once and is put back if the server refuses it. Only
  /// this field is touched, so two choices saved together do not undo each other.
  Future<bool> _saveChoice<T>(
    T Function(UserEntity) read,
    UserEntity Function(UserEntity, T) write,
    T value,
    Future<Either<Failure, UserEntity>> Function() save,
  ) async {
    final before = _user;
    if (before == null) return false;
    if (read(before) == value) return true;
    _user = write(before, value);
    notifyListeners();

    final result = await save();
    // The session may have ended, or another learner signed in, meanwhile.
    final now = _user;
    if (_disposed || now == null || now.id != before.id) return false;
    return result.fold(
      (failure) {
        if (read(now) == value) _user = write(now, read(before));
        _errorMessage = _getFailureMessage(failure);
        notifyListeners();
        return false;
      },
      (saved) {
        _user = write(now, read(saved));
        notifyListeners();
        return true;
      },
    );
  }

  /// Upload a picked image as the avatar; throws on failure.
  Future<void> uploadAvatar(Uint8List bytes, String filename) async {
    try {
      _beginAuthOperation();
      _errorMessage = null;
      notifyListeners();

      final result = await authRepository.uploadAvatar(
        bytes: bytes,
        filename: filename,
      );

      result.fold(
        (failure) {
          _errorMessage = _getFailureMessage(failure);
          throw Exception(_errorMessage);
        },
        (updatedUser) {
          _user = updatedUser;
          _errorMessage = null;
        },
      );
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Submit onboarding payload once at the end of onboarding flow.
  ///
  /// [displayName] and [nativeLanguage] are optional overrides from the
  /// pre-auth questions page. If not provided, sensible defaults are used.
  /// Saves the onboarding answers to the account; false if the server did
  /// not take them, so the caller can keep them for a retry.
  ///
  /// A field left null is not sent: defaulting `native_language` to "vi" here
  /// overwrote a learner's real language whenever the starter questions were
  /// skipped, and push copy is now written in that language.
  Future<bool> submitOnboarding(
    Map<String, dynamic> payload, {
    String? displayName,
    String? nativeLanguage,
  }) async {
    // Defaults are not answers: nothing is sent until the profile is known.
    if (_user?.isProvisional ?? false) return false;
    final selectedLevel = (payload['level'] as String?)?.toUpperCase();

    final result = await authRepository.updateProfile(
      displayName: displayName,
      level: selectedLevel,
      goal: payload['goal'] as String?,
      interest: payload['interest'] as String?,
      lexiReplyLanguage: payload['lexi_reply_language'] as String?,
      onboardingProfile: payload['onboarding_profile'] as Map<String, dynamic>?,
      nativeLanguage: nativeLanguage,
      targetLanguage: 'en',
      isOnboardingCompleted: true,
    );

    return result.fold((_) => false, (updatedUser) {
      _user = updatedUser;
      return true;
    });
  }

  // Clear error message
  void clearError() {
    _errorMessage = null;
    _emailTaken = false;
    notifyListeners();
  }

  // Parse error messages to user-friendly format
  UiText _parseErrorMessage(String error) {
    final normalized = error.toLowerCase();

    if (normalized.contains('timeoutexception') ||
        normalized.contains('timed out')) {
      return const UiText.key('auth.errServerTimeout');
    }
    if (normalized.contains('/users/me failed')) {
      return const UiText.key('auth.errProfileLoad');
    }
    if (normalized.contains('internal server error')) {
      return const UiText.key('auth.errServer');
    }
    if (normalized.contains('google_server_client_id')) {
      return const UiText.key('auth.errGoogleConfig');
    }
    if (normalized.contains('google sign-in android config mismatch') ||
        normalized.contains('developer_error') ||
        normalized.contains('sha-1') ||
        normalized.contains('sha/client id')) {
      return const UiText.key('auth.errGoogleConfig');
    }

    if (normalized.contains('popup-blocked')) {
      return const UiText.key('auth.errPopupBlocked');
    }
    if (normalized.contains('credential-already-in-use')) {
      return const UiText.key('auth.errFacebookInUse');
    }
    if (normalized.contains(FacebookSignInService.linkedRetryCode)) {
      return const UiText.key('auth.fbMergedSignInAgain');
    }
    if (normalized.contains(FacebookSignInService.emailMismatchCode)) {
      return const UiText.key('auth.errFacebookLinkMismatch');
    }
    if (normalized.contains('account-exists-with-different-credential')) {
      return const UiText.key('auth.errAccountExists');
    }
    if (normalized.contains('access-control-allow-origin') ||
        normalized.contains('blocked by cors')) {
      return const UiText.key('auth.errCors');
    }
    if (normalized.contains('network')) {
      return const UiText.key('errors.networkRetry');
    } else if (normalized.contains('cancelled') ||
        normalized.contains('canceled')) {
      return const UiText.key('auth.errCancelled');
    } else if (normalized.contains('email')) {
      return const UiText.key('auth.invalidEmail');
    } else if (normalized.contains('password')) {
      return const UiText.key('auth.errInvalidPassword');
    } else if (normalized.contains('user-not-found')) {
      return const UiText.key('auth.errUserNotFound');
    } else if (normalized.contains('wrong-password')) {
      return const UiText.key('auth.errWrongPassword');
    } else if (normalized.contains('too-many-requests')) {
      return const UiText.key('auth.errRateLimited');
    } else {
      return const UiText.key('errors.genericRetry');
    }
  }

  // Convert Failure to user-friendly message
  UiText _getFailureMessage(Failure failure) {
    final message = failure.message.toLowerCase();
    if (message == 'current password is incorrect') {
      return const UiText.key('profile.emailCorrectionWrongPassword');
    }
    if (message ==
        'unable to send verification email. please try again later.') {
      return const UiText.key('profile.verificationDeliveryFailed');
    }
    if (message == 'too many verification requests. please try again later.') {
      return const UiText.key('profile.verificationRateLimited');
    }
    if (message ==
        'only unverified password accounts can correct their email') {
      return const UiText.key('profile.emailCorrectionNotAllowed');
    }
    if (message == 'invalid or expired reset token') {
      return const UiText.key('auth.resetLinkInvalid');
    }
    if (message == 'account does not exist' || message == 'user not found') {
      return const UiText.key('auth.errUserNotFound');
    }
    if (message ==
        'this account uses social sign-in. please sign in with google or facebook.') {
      return const UiText.key('auth.errResetSocialAccount');
    }
    if (message == 'unable to send reset email. please try again later.') {
      return const UiText.key('auth.errResetEmailDelivery');
    }
    if (failure is AuthFailure) {
      final normalized = failure.message.toLowerCase();
      if (normalized.contains('invalid google id token')) {
        return const UiText.key('auth.errGoogleConfig');
      }
      return UiText.failure(failure);
    } else if (failure is ServerFailure) {
      final normalized = failure.message.toLowerCase();
      if (normalized.contains('timeoutexception') ||
          normalized.contains('timed out')) {
        return const UiText.key('auth.errServerTimeout');
      }
      if (normalized.contains('clientexception') ||
          normalized.contains('socketexception') ||
          normalized.contains('failed to fetch')) {
        return const UiText.key('errors.networkRetry');
      }
      if (normalized.contains('/users/me failed')) {
        return const UiText.key('auth.errProfileLoad');
      }
      return UiText.failure(failure);
    } else if (failure is NetworkFailure) {
      return const UiText.key('errors.networkRetry');
    } else if (failure is CacheFailure) {
      return const UiText.key('errors.localStorage');
    } else if (failure is ValidationFailure) {
      return UiText.failure(failure);
    } else if (failure is EmailTakenFailure) {
      return const UiText.key('auth.errEmailTaken');
    } else if (failure is UsernameTakenFailure) {
      return const UiText.key('auth.errUsernameTaken');
    } else if (failure is ConflictFailure) {
      return UiText.failure(failure);
    } else if (failure is RateLimitFailure) {
      return const UiText.key('auth.errRateLimited');
    } else if (failure is PermissionFailure) {
      return UiText.failure(failure);
    } else if (failure is NotFoundFailure) {
      return UiText.failure(failure);
    } else if (failure is UnauthorizedFailure) {
      return const UiText.key('errors.sessionExpired');
    } else {
      return failure.message.isNotEmpty
          ? UiText.failure(failure)
          : const UiText.key('errors.genericRetry');
    }
  }
}
