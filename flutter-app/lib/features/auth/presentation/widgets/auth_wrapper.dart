import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/deferred_screens.dart';
import 'package:lexilingo_app/core/widgets/app_splash.dart';
import 'package:lexilingo_app/core/widgets/startup_splash.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:lexilingo_app/core/utils/constants.dart';
import 'package:lexilingo_app/core/theme/app_tactile_theme.dart';
import 'package:lexilingo_app/core/di/injection_container.dart' as di;
import 'package:lexilingo_app/core/services/entitlement_service.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import '../providers/auth_provider.dart';
import 'auth_gate.dart';
import '../pages/login_page.dart';
import '../pages/register_page.dart';
import '../pages/welcome_page.dart';
import '../pages/onboarding_page.dart';
import '../pages/pre_auth_questions_page.dart';
import 'package:lexilingo_app/features/level/presentation/level_sync.dart';
import 'package:lexilingo_app/features/level/presentation/pages/placement_test_page.dart';
import 'session_sync_gate.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

class AuthWrapper extends StatefulWidget {
  const AuthWrapper({super.key, @visibleForTesting this.mainScreen});

  final Widget? mainScreen;

  @override
  State<AuthWrapper> createState() => _AuthWrapperState();
}

class _AuthWrapperState extends State<AuthWrapper> {
  // One instance, so a change in AuthProvider does not rebuild the whole screen.
  late final Widget _mainScreen =
      widget.mainScreen ??
      LearnerTheme(
        child: DeferredScreens.mainScreen(
          onSettled: StartupSplash.markAppReady,
        ),
      );
  bool _showOnboarding = false;
  bool _showPreAuthWelcome = false;
  bool _showPreAuthQuestions = false;
  bool _isResolvingFlow = false;
  bool _awaitingProfile = false;
  bool _isResolvingPreAuthFlow = false;
  bool _isShowingRegister = false;
  bool _preAuthFlowResolved = false;
  String? _flowResolvedForUserId;
  // Tracks the last user we linked to RevenueCat + synced entitlements for,
  // so this only fires once per login (mirrors _flowResolvedForUserId). Only
  // set after a successful sync — a failed attempt must retry on the next
  // rebuild, not be silently skipped for the rest of the session.
  String? _entitlementSyncedForUserId;
  bool _isSyncingEntitlements = false;
  PreAuthAnswers? _pendingPreAuthAnswers;

  bool get _hadPreAuthSteps => _pendingPreAuthAnswers != null;

  static const String _preAuthAnswersKey = 'pre_auth_answers_pending';

  String _onboardingCompletedKey(String userId) =>
      '${AppConstants.firstTimeUserKey}_completed_$userId';
  // Answers the server has not taken yet, per account, so a failed save is
  // retried on the next launch instead of losing the starter answers.
  String _unsentOnboardingKey(String userId) =>
      '${AppConstants.firstTimeUserKey}_unsent_$userId';

  Future<void> _resolvePreAuthFlow() async {
    if (_isResolvingPreAuthFlow || _preAuthFlowResolved) {
      return;
    }

    setState(() {
      _isResolvingPreAuthFlow = true;
    });

    final prefs = await SharedPreferences.getInstance();
    final shouldShowWelcome =
        prefs.getBool(AppConstants.firstTimeUserKey) ?? true;
    final savedAnswers = prefs.getString(_preAuthAnswersKey);
    if (_pendingPreAuthAnswers == null && savedAnswers != null) {
      try {
        _pendingPreAuthAnswers = PreAuthAnswers.fromJson(
          jsonDecode(savedAnswers) as Map<String, dynamic>,
        );
      } catch (_) {}
    }

    if (!mounted) return;
    setState(() {
      _showPreAuthWelcome = shouldShowWelcome;
      _isShowingRegister = false;
      _preAuthFlowResolved = true;
      _isResolvingPreAuthFlow = false;
    });
  }

  Future<void> _dismissPreAuthWelcome({required bool openRegister}) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool(AppConstants.firstTimeUserKey, false);

    if (!mounted) return;
    setState(() {
      _showPreAuthWelcome = false;
      _isShowingRegister = openRegister;
    });
  }

  /// Called when "Get Started" is tapped — show pre-auth questions first.
  void _startPreAuthQuestions() {
    setState(() {
      _showPreAuthWelcome = false;
      _showPreAuthQuestions = true;
    });
  }

  /// The register form starts from the starter-question name but may be
  /// edited; whatever it holds when the learner signs up is their choice.
  Future<void> _onRegisterNameChosen(String name) async {
    final current = _pendingPreAuthAnswers;
    if (name.isEmpty || current == null || current.name == name) return;
    final updated = PreAuthAnswers(
      name: name,
      nativeLanguage: current.nativeLanguage,
    );
    _pendingPreAuthAnswers = updated;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_preAuthAnswersKey, jsonEncode(updated.toJson()));
  }

  /// Called when pre-auth questions are completed.
  Future<void> _onPreAuthQuestionsComplete(PreAuthAnswers answers) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool(AppConstants.firstTimeUserKey, false);
    await prefs.setString(_preAuthAnswersKey, jsonEncode(answers.toJson()));

    if (!mounted) return;
    setState(() {
      _pendingPreAuthAnswers = answers;
      _showPreAuthQuestions = false;
      _isShowingRegister = true;
      _preAuthFlowResolved = true;
    });
  }

  /// Links RevenueCat's app_user_id to our backend user_id and pulls
  /// server-verified entitlement state, once per login. RevenueCat's SDK
  /// otherwise tracks an anonymous device ID the backend can't look up.
  Future<void> _syncEntitlements(AuthProvider authProvider) async {
    final userId = authProvider.currentUser?.id;
    if (userId == null ||
        _entitlementSyncedForUserId == userId ||
        _isSyncingEntitlements) {
      return;
    }
    _isSyncingEntitlements = true;
    try {
      await PurchasesService.instance.identifyUser(userId);
      final active = await di.sl<EntitlementService>().sync();
      if (active != null) {
        _entitlementSyncedForUserId = userId;
      }
    } finally {
      _isSyncingEntitlements = false;
    }
  }

  Future<void> _resolvePostAuthFlow(AuthProvider authProvider) async {
    final currentUser = authProvider.currentUser;
    final userId = currentUser?.id;
    if (userId == null ||
        _isResolvingFlow ||
        _flowResolvedForUserId == userId) {
      return;
    }

    // The profile did not load at sign-in, so whether onboarding is done and
    // at which level is unknown: the main screen stays open until it does.
    if (currentUser!.isProvisional) {
      _awaitingProfile = true;
      authProvider.ensureRealProfile();
      return;
    }
    if (_awaitingProfile) {
      _awaitingProfile = false;
      context.read<LexiChatProvider>().setLearnerLevel(currentUser.cefrLevel);
    }

    // Nothing to look up or send. Going through the waiting screen would
    // unmount the main screen and run its first loads a second time.
    if (currentUser.isOnboardingCompleted) {
      setState(() {
        _showOnboarding = false;
        _flowResolvedForUserId = userId;
      });
      return;
    }

    setState(() {
      _isResolvingFlow = true;
    });

    final prefs = await SharedPreferences.getInstance();
    final localCompleted =
        prefs.getBool(_onboardingCompletedKey(userId)) ?? false;
    var isCompleted = false;

    // Onboarding finished on this device but the server never took it:
    // send what was answered. Devices from before answers were kept here have
    // only the level to send.
    if (localCompleted) {
      final unsent = prefs.getString(_unsentOnboardingKey(userId));
      final saved = unsent == null
          ? null
          : jsonDecode(unsent) as Map<String, dynamic>;
      final ok = await authProvider.submitOnboarding(
        saved ?? {'level': currentUser.cefrLevel},
        displayName: saved?['display_name'] as String?,
        nativeLanguage: saved?['native_language'] as String?,
      );
      if (ok) await prefs.remove(_unsentOnboardingKey(userId));
      isCompleted = true;
    }

    if (!mounted) return;
    setState(() {
      _showOnboarding = !isCompleted;
      _flowResolvedForUserId = userId;
      _isResolvingFlow = false;
    });
  }

  Future<void> _completeOnboarding(
    AuthProvider authProvider,
    OnboardingAnswers answers,
  ) async {
    final userId = authProvider.currentUser?.id;
    if (userId == null) return;

    // Load any pre-auth answers collected before registration.
    PreAuthAnswers? preAuth = _pendingPreAuthAnswers;
    if (preAuth == null) {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(_preAuthAnswersKey);
      if (raw != null) {
        try {
          preAuth = PreAuthAnswers.fromJson(
            jsonDecode(raw) as Map<String, dynamic>,
          );
        } catch (_) {}
      }
    }

    final displayName = (preAuth?.name.isNotEmpty ?? false)
        ? preAuth!.name
        : null;
    final nativeLanguage = preAuth?.nativeLanguage;

    // Kept under this account before sending: the starter answers are the
    // only copy, and a failed save must not be what deletes them.
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      _unsentOnboardingKey(userId),
      jsonEncode({
        ...answers.toJson(),
        'display_name': ?displayName,
        'native_language': ?nativeLanguage,
      }),
    );
    await prefs.setBool(_onboardingCompletedKey(userId), true);
    await prefs.remove(_preAuthAnswersKey);
    _pendingPreAuthAnswers = null;

    // The learner goes on either way; an unsent save is retried at next launch.
    final saved = await authProvider.submitOnboarding(
      answers.toJson(),
      displayName: displayName,
      nativeLanguage: nativeLanguage,
    );
    if (saved) await prefs.remove(_unsentOnboardingKey(userId));

    // The onboarding answer set the working level: catch every holder up.
    if (mounted) {
      try {
        await LevelSync.afterLevelChange(context);
      } catch (_) {
        // Keep onboarding non-blocking if a refresh fails.
      }
    }

    if (!mounted) return;
    // Home, not a lesson: nothing enrols the learner until they ask to start.
    setState(() => _showOnboarding = false);
    authProvider.clearJustLoggedIn();
  }

  /// The level the placement test set, or null when the learner left before
  /// finishing it (the result page pops `true` from Done, or
  /// [PlacementTestPage.levelExamResult] to go on to the level exam).
  Future<String?> _takePlacementTest(AuthProvider authProvider) async {
    final finished = await Navigator.of(
      context,
    ).pushNamed<Object?>('/placement-test');
    if (!mounted || !PlacementTestPage.finished(finished)) return null;
    // Opened by the main screen once onboarding is done.
    final next = PlacementTestPage.nextRoute(finished);
    if (next != null) PendingRoute.name = next;
    await authProvider.refreshCurrentUser();
    return authProvider.currentUser?.cefrLevel;
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.read<AuthProvider>();
    return SessionSyncGate(
      listenable: auth,
      read: () => SessionSnapshot(
        checking: auth.isCheckingAuth,
        authenticated: auth.isAuthenticated,
        userId: auth.currentUser?.id,
      ),
      onSignedOut: () {
        _showOnboarding = false;
        _awaitingProfile = false;
        _flowResolvedForUserId = null;
        _entitlementSyncedForUserId = null;
        _preAuthFlowResolved = false;
        _pendingPreAuthAnswers = null;
        unawaited(
          SharedPreferences.getInstance().then(
            (p) => p.remove(_preAuthAnswersKey),
          ),
        );
        _showPreAuthWelcome = false;
        _showPreAuthQuestions = false;
        _isShowingRegister = false;
      },
      onSignedIn: () {
        _flowResolvedForUserId = null;
        _showOnboarding = false;
      },
      onSessionStart: (context) {
        final userId = auth.currentUser?.id;
        // Load user settings when authenticated
        if (userId != null) {
          context.read<SettingsProvider>().loadSettings(userId, context);
        }
        // Lexi falls back to what the app sends when the learner card is
        // slow; it used to send a fixed B1 for everyone.
        final user = auth.currentUser;
        if (user != null && !user.isProvisional) {
          context.read<LexiChatProvider>().setLearnerLevel(user.cefrLevel);
        }
      },
      onSessionStarted: () {
        _resolvePostAuthFlow(auth);
        _syncEntitlements(auth);
      },
      child: _buildBody(context),
    );
  }

  Widget _buildBody(BuildContext context) {
    final authProvider = Provider.of<AuthProvider>(context);

    // Show loading while checking auth state
    if (authProvider.isCheckingAuth) {
      return const Scaffold(body: AppSplash());
    }

    if (authProvider.isAuthenticated) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final notice = authProvider.takeAccountNotice();
        if (notice == null || !context.mounted) return;
        AppNotifier.info(notice);
      });
    }

    if (authProvider.isAuthenticated && !_isResolvingFlow) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _resolvePostAuthFlow(authProvider);
        _syncEntitlements(authProvider);
      });
    }

    if (!authProvider.isAuthenticated &&
        !_isResolvingPreAuthFlow &&
        !_preAuthFlowResolved) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _resolvePreAuthFlow();
      });
    }

    final settled = authProvider.isAuthenticated
        ? _flowResolvedForUserId == authProvider.currentUser?.id
        : _preAuthFlowResolved;
    // The main screen reports for itself, once its code has arrived.
    final opensMain = authProvider.isAuthenticated && !_showOnboarding;
    if (settled && !opensMain) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        StartupSplash.markAppReady();
        DeferredScreens.fetchMainSoon();
      });
    }

    // Determine which page to show
    Widget currentPage;
    if (authProvider.isAuthenticated) {
      if (_isResolvingFlow) {
        currentPage = const Scaffold(body: AppSplash());
      } else if (_showOnboarding) {
        currentPage = OnboardingPage(
          stepsBefore: _hadPreAuthSteps ? kPreAuthSurveySteps : 0,
          onComplete: (answers) => _completeOnboarding(authProvider, answers),
          onTakePlacementTest: () => _takePlacementTest(authProvider),
        );
      } else {
        currentPage = _mainScreen;
        if (PendingRoute.name != null) {
          WidgetsBinding.instance.addPostFrameCallback((_) {
            final target = PendingRoute.take(authProvider.currentUser?.id);
            if (target != null && mounted) {
              Navigator.of(context).pushNamed(target);
            }
          });
        }
      }
    } else {
      if (_isResolvingPreAuthFlow || !_preAuthFlowResolved) {
        currentPage = const Scaffold(body: AppSplash());
      } else if (_showPreAuthWelcome) {
        currentPage = WelcomePage(
          onGetStarted: _startPreAuthQuestions,
          onSkip: () => _dismissPreAuthWelcome(openRegister: false),
        );
      } else if (_showPreAuthQuestions) {
        currentPage = PreAuthQuestionsPage(
          onComplete: _onPreAuthQuestionsComplete,
          onBack: () => setState(() {
            _showPreAuthQuestions = false;
            _showPreAuthWelcome = true;
          }),
          onLogin: () => setState(() {
            _showPreAuthQuestions = false;
            _isShowingRegister = false;
            _preAuthFlowResolved = true;
          }),
        );
      } else {
        currentPage = _isShowingRegister
            ? RegisterPage(
                initialName: _pendingPreAuthAnswers?.name,
                onNameChosen: _onRegisterNameChosen,
              )
            : const LoginPage();
      }
    }

    // Use AnimatedSwitcher for smooth transitions between pages
    return AnimatedSwitcher(
      duration: const Duration(milliseconds: 600),
      switchInCurve: Curves.easeOutCubic,
      switchOutCurve: Curves.easeInCubic,
      transitionBuilder: (Widget child, Animation<double> animation) {
        // Fade + Scale + Slide transition
        final fadeAnimation = Tween<double>(
          begin: 0.0,
          end: 1.0,
        ).animate(CurvedAnimation(parent: animation, curve: Curves.easeOut));

        final scaleAnimation = Tween<double>(begin: 0.95, end: 1.0).animate(
          CurvedAnimation(parent: animation, curve: Curves.easeOutCubic),
        );

        final slideAnimation =
            Tween<Offset>(
              begin: const Offset(0.0, 0.05),
              end: Offset.zero,
            ).animate(
              CurvedAnimation(parent: animation, curve: Curves.easeOutCubic),
            );

        return FadeTransition(
          opacity: fadeAnimation,
          child: ScaleTransition(
            scale: scaleAnimation,
            child: SlideTransition(position: slideAnimation, child: child),
          ),
        );
      },
      child: KeyedSubtree(
        key: ValueKey<String>(
          authProvider.isAuthenticated
              ? (_showOnboarding ? 'onboarding' : 'main')
              : (_showPreAuthWelcome
                    ? 'welcome'
                    : (_isShowingRegister ? 'register' : 'login')),
        ),
        child: currentPage,
      ),
    );
  }
}
