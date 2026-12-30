import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/app_localizations.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/locale_service.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/core/services/theme_preference_store.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/features/user/domain/entities/settings.dart';
import 'package:lexilingo_app/features/user/domain/repositories/settings_repository.dart';

class SettingsProvider extends ChangeNotifier with ResetEpoch {
  final SettingsRepository _repository;
  final NotificationService _notificationService;
  final ThemePreferenceStore _themePreferenceStore;
  final ApiClient _apiClient;
  // Pushes from the server already carry the due count, so the local daily
  // reminder is only a fallback for devices that cannot receive them.
  final bool Function()? _hasServerPush;

  Settings? _settings;
  String? _activeUserId;
  String? _confirmedLanguage;
  late String _theme;
  Future<void> _localThemePersistenceQueue = Future.value();
  Future<void> _settingsPersistenceQueue = Future.value();
  bool _isLoading = false;
  String? _error;

  SettingsProvider({
    required SettingsRepository repository,
    required NotificationService notificationService,
    required ThemePreferenceStore themePreferenceStore,
    required ApiClient apiClient,
    bool Function()? hasServerPush,
  }) : _repository = repository,
       _notificationService = notificationService,
       _themePreferenceStore = themePreferenceStore,
       _apiClient = apiClient,
       _hasServerPush = hasServerPush {
    _theme = _themePreferenceStore.readTheme();
    LocaleService.languageSwitches.addListener(_resyncReminder);
    NotificationService.permissionGrants.addListener(_resyncReminder);
  }

  /// The daily reminder is rendered when it is scheduled, so it keeps the old
  /// language until rescheduled.
  void _resyncReminder() {
    final settings = _settings;
    if (settings == null) return;
    _syncReminderWithSettings(settings).catchError((_) {});
  }

  @override
  void dispose() {
    LocaleService.languageSwitches.removeListener(_resyncReminder);
    NotificationService.permissionGrants.removeListener(_resyncReminder);
    super.dispose();
  }

  /// Sign-out or account switch. The theme stays: it belongs to the device.
  /// The next learner's settings arrive with their own [loadSettings].
  void reset() {
    bumpResetEpoch();
    _settings = null;
    _activeUserId = null;
    _confirmedLanguage = null;
    _isLoading = false;
    _error = null;
    notifyListeners();
  }

  Future<Map<String, dynamic>> getReferralCode() {
    return _apiClient.get('/referral/my-code');
  }

  Settings? get settings => _settings;
  bool get isLoading => _isLoading;
  String? get error => _error;

  // Default values
  String get language => _settings?.language ?? 'en';
  int get dailyGoalXP => _settings?.dailyGoalXP ?? 50;
  String get theme => _theme;
  bool get notificationEnabled => _settings?.notificationEnabled ?? true;
  String get notificationTime => _settings?.notificationTime ?? '09:00';
  bool get soundEnabled => _settings?.soundEnabled ?? true;
  bool get pushReminderEnabled => _settings?.pushReminderEnabled ?? true;
  bool get emailReminderEnabled => _settings?.emailReminderEnabled ?? false;
  int get emailCadenceDays => _settings?.emailCadenceDays ?? 7;
  bool get nurtureEmailsEnabled => _settings?.nurtureEmailsEnabled ?? true;
  int get reminderMinDueCount => _settings?.reminderMinDueCount ?? 1;

  /// Available languages for settings selection.
  /// Must match supported locales in EasyLocalization (assets/i18n/*.json)
  static const List<Map<String, String>> availableLanguages = [
    {'code': 'vi', 'name': 'Tiếng Việt'},
    {'code': 'en', 'name': 'English'},
    {'code': 'ja', 'name': '日本語'},
    {'code': 'ko', 'name': '한국어'},
    {'code': 'zh', 'name': '中文'},
    {'code': 'fr', 'name': 'Français'},
    {'code': 'es', 'name': 'Español'},
  ];

  /// Daily goal presets with IconData
  static final List<Map<String, dynamic>> dailyGoalPresets = [
    {
      'xp': 10,
      'label': 'settings.goal_casual_label',
      'description': 'settings.goal_casual_description',
      'icon': Icons.eco,
    },
    {
      'xp': 30,
      'label': 'settings.goal_regular_label',
      'description': 'settings.goal_regular_description',
      'icon': Icons.menu_book,
    },
    {
      'xp': 50,
      'label': 'settings.goal_serious_label',
      'description': 'settings.goal_serious_description',
      'icon': Icons.local_fire_department,
    },
    {
      'xp': 100,
      'label': 'settings.goal_intense_label',
      'description': 'settings.goal_intense_description',
      'icon': Icons.fitness_center,
    },
    {
      'xp': 200,
      'label': 'settings.goal_insane_label',
      'description': 'settings.goal_insane_description',
      'icon': Icons.emoji_events,
    },
  ];

  /// Load settings for user
  Future<void> loadSettings(String userId, [BuildContext? context]) async {
    // Skip reload if already loaded for this user — avoids spinner flash on re-entry
    if (_activeUserId == userId && _settings != null && !_isLoading) return;
    if (_activeUserId == userId && _isLoading) return;

    final epoch = resetEpoch;
    _activeUserId = userId;
    _isLoading = true;
    _error = null;
    notifyListeners();

    // Read the app's current active locale before touching settings so we
    // can honour it even when the stored settings still carry the entity
    // default ('en'). We read from EasyLocalization's live context rather
    // than LocaleService.getSavedLocale(): the app boots into 'vi' via
    // startLocale without ever persisting that choice, so getSavedLocale()
    // can't tell "never explicitly chosen" apart from "explicitly chose
    // English" — both normalize to 'en' and silently override the real vi
    // default the user is looking at.
    final savedLocale = (context != null && context.mounted)
        ? LocaleService.normalizeLanguageCode(context.locale.languageCode)
        : await LocaleService.getSavedLocale();

    var shouldPersistMigratedTheme = false;
    try {
      final result = await _repository.getSettings(userId);
      if (isStale(epoch)) return;
      result.fold(
        (failure) {
          _error = userErrorText(failure);
          // Create default settings seeded with the locally-chosen locale.
          _settings = Settings(
            id: 0,
            userId: userId,
            language: savedLocale,
            theme: _theme,
          );
          _confirmedLanguage = savedLocale;
        },
        (settings) {
          // If the stored language is still the entity default ('en') but the
          // user has explicitly selected a different locale locally, honour
          // their local choice instead of overriding it.
          final effectiveLang =
              (settings.language == 'en' && savedLocale != 'en')
              ? savedLocale
              : settings.language;
          if (!_themePreferenceStore.hasPreference) {
            _theme = ThemePreferenceStore.normalizeTheme(settings.theme);
            shouldPersistMigratedTheme = true;
          }
          _settings = settings.copyWith(theme: _theme, language: effectiveLang);
          _confirmedLanguage = LocaleService.normalizeLanguageCode(
            effectiveLang,
          );
        },
      );
      if (shouldPersistMigratedTheme) {
        try {
          await _themePreferenceStore.writeTheme(_theme);
        } catch (e) {
          _error = userErrorText(e);
        }
      }
    } catch (e) {
      if (isStale(epoch)) return;
      _error = userErrorText(e);
      // Keep settings usable even if cached payload is malformed.
      _settings = Settings(
        id: 0,
        userId: userId,
        language: savedLocale,
        theme: _theme,
      );
      _confirmedLanguage = savedLocale;
    }
    if (isStale(epoch)) return;
    _isLoading = false;
    SoundService.instance.setEnabled(_settings?.soundEnabled ?? true);
    notifyListeners();
    final effectiveLanguage = _settings?.language;
    if (effectiveLanguage != null && context?.mounted == true) {
      try {
        await LocaleService.updateAppLocale(context!, effectiveLanguage);
      } catch (e) {
        if (isStale(epoch)) return;
        _error = userErrorText(e);
        notifyListeners();
      }
    }
    // Sync reminder asynchronously — must not block isLoading flag.
    final loaded = _settings;
    if (loaded != null && _error == null && !isStale(epoch)) {
      _syncReminderWithSettings(loaded).catchError((_) {});
    }
  }

  /// Update language preference
  /// This updates both the database and the app locale via EasyLocalization
  Future<void> updateLanguage(String languageCode, BuildContext context) async {
    if (_settings == null || !context.mounted) return;
    final epoch = resetEpoch;

    final oldLanguage = LocaleService.normalizeLanguageCode(
      _settings!.language,
    );
    final newLanguage = LocaleService.normalizeLanguageCode(languageCode);

    _settings = _settings!.copyWith(language: newLanguage);
    _error = null;
    notifyListeners();

    try {
      final committed = await LocaleService.updateAppLocale(
        context,
        newLanguage,
      );
      if (!committed || _settings?.language != newLanguage) return;

      final persistence = _settingsPersistenceQueue.then((_) async {
        if (_settings?.language != newLanguage) return null;
        final result = await _persistUserSettings(
          _settings!.copyWith(language: newLanguage),
        );
        if (result == null && !isStale(epoch)) _confirmedLanguage = newLanguage;
        return result;
      });
      _settingsPersistenceQueue = persistence.then<void>((_) {});
      final persistenceError = await persistence;
      if (isStale(epoch)) return;
      if (persistenceError == null) {
        _error = null;
        debugPrint('Language updated to: $newLanguage');
        return;
      }
      final rollbackLanguage = _rollbackLanguageState(
        newLanguage,
        oldLanguage,
        persistenceError,
      );
      if (rollbackLanguage != null && context.mounted) {
        await LocaleService.updateAppLocale(context, rollbackLanguage);
      }
    } catch (e) {
      if (isStale(epoch)) return;
      final rollbackLanguage = _rollbackLanguageState(
        newLanguage,
        oldLanguage,
        e,
      );
      if (rollbackLanguage != null && context.mounted) {
        await LocaleService.updateAppLocale(context, rollbackLanguage);
      }
    }
  }

  String? _rollbackLanguageState(
    String failedLanguage,
    String fallbackLanguage,
    Object error,
  ) {
    if (_settings?.language != failedLanguage) return null;
    final rollbackLanguage = _confirmedLanguage ?? fallbackLanguage;
    _settings = _settings!.copyWith(language: rollbackLanguage);
    _error = userErrorText(error);
    notifyListeners();
    return rollbackLanguage;
  }

  /// Update daily goal XP
  Future<void> updateDailyGoal(int xp) async {
    if (_settings == null) return;

    final epoch = resetEpoch;
    final oldGoal = _settings!.dailyGoalXP;
    _settings = _settings!.copyWith(dailyGoalXP: xp);
    notifyListeners();

    try {
      final result = await _repository.updateDailyGoalXP(_settings!.userId, xp);
      if (isStale(epoch)) return;
      result.fold(
        (failure) {
          _settings = _settings!.copyWith(dailyGoalXP: oldGoal);
          _error = userErrorText(failure);
          notifyListeners();
        },
        (_) {
          _error = null;
        },
      );
    } catch (e) {
      if (isStale(epoch)) return;
      _settings = _settings!.copyWith(dailyGoalXP: oldGoal);
      _error = userErrorText(e);
      notifyListeners();
    }
  }

  /// Update theme preference
  Future<void> updateTheme(String theme) async {
    final epoch = resetEpoch;
    final normalizedTheme = ThemePreferenceStore.normalizeTheme(theme);
    _theme = normalizedTheme;
    if (_settings == null && _activeUserId != null) {
      _settings = Settings(id: 0, userId: _activeUserId!);
    }
    if (_settings != null) {
      _settings = _settings!.copyWith(theme: normalizedTheme);
    }
    _error = null;
    notifyListeners();

    final intendedTheme = normalizedTheme;
    final localPersistence = _localThemePersistenceQueue.then(
      (_) => _persistLocalTheme(normalizedTheme),
    );
    _localThemePersistenceQueue = localPersistence.then<void>((_) {});

    final settingsPersistence = _settingsPersistenceQueue.then(
      (_) => _persistUserSettings(
        _settings?.copyWith(
          theme: intendedTheme,
          language: _confirmedLanguage ?? _settings!.language,
        ),
      ),
    );
    _settingsPersistenceQueue = settingsPersistence.then<void>((_) {});

    final persistenceErrors = await Future.wait([
      localPersistence,
      settingsPersistence,
    ]);
    String? persistenceError;
    for (final error in persistenceErrors) {
      if (error != null) {
        persistenceError = error;
        break;
      }
    }

    if (persistenceError != null &&
        _theme == normalizedTheme &&
        !isStale(epoch)) {
      _error = persistenceError;
      notifyListeners();
    }
  }

  Future<String?> _persistLocalTheme(String normalizedTheme) async {
    try {
      await _themePreferenceStore.writeTheme(normalizedTheme);
      return null;
    } catch (e) {
      return e.toString();
    }
  }

  Future<String?> _persistUserSettings(Settings? settingsToPersist) async {
    if (settingsToPersist == null) return null;

    try {
      final result = await _repository.updateSettings(settingsToPersist);
      return result.fold((failure) => failure.message, (_) => null);
    } catch (e) {
      return e.toString();
    }
  }

  /// Update notification settings
  Future<void> updateNotificationSettings({bool? enabled, String? time}) async {
    if (_settings == null) return;

    final epoch = resetEpoch;
    final oldEnabled = _settings!.notificationEnabled;
    final oldTime = _settings!.notificationTime;

    _settings = _settings!.copyWith(
      notificationEnabled: enabled ?? oldEnabled,
      notificationTime: time ?? oldTime,
    );
    notifyListeners();

    try {
      final result = await _repository.updateSettings(_settings!);
      if (isStale(epoch)) return;
      result.fold(
        (failure) {
          _settings = _settings!.copyWith(
            notificationEnabled: oldEnabled,
            notificationTime: oldTime,
          );
          _error = userErrorText(failure);
          notifyListeners();
        },
        (_) async {
          _error = null;
          await _syncReminderWithSettings(_settings!, askPermission: true);
        },
      );
    } catch (e) {
      if (isStale(epoch)) return;
      _settings = _settings!.copyWith(
        notificationEnabled: oldEnabled,
        notificationTime: oldTime,
      );
      _error = userErrorText(e);
      notifyListeners();
    }
  }

  /// Reminder and summary emails. Optimistic; false means the server refused and the switch went back.
  Future<bool> setNurtureEmails(bool enabled) async {
    final previous = _settings;
    if (previous == null || previous.nurtureEmailsEnabled == enabled) {
      return true;
    }

    final epoch = resetEpoch;
    _settings = previous.copyWith(nurtureEmailsEnabled: enabled);
    notifyListeners();
    try {
      final result = await _repository.updateSettings(_settings!);
      if (isStale(epoch)) return true;
      return result.fold(
        (failure) {
          _settings = previous;
          _error = userErrorText(failure);
          notifyListeners();
          return false;
        },
        (_) {
          _error = null;
          return true;
        },
      );
    } catch (e) {
      if (isStale(epoch)) return true;
      _settings = previous;
      _error = userErrorText(e);
      notifyListeners();
      return false;
    }
  }

  /// Update backend-managed review reminder channels.
  Future<void> updateReminderChannels({
    bool? pushEnabled,
    bool? emailEnabled,
    int? emailCadenceDays,
    int? minDueCount,
  }) async {
    if (_settings == null) return;

    final epoch = resetEpoch;
    final oldSettings = _settings!;
    _settings = _settings!.copyWith(
      pushReminderEnabled: pushEnabled ?? oldSettings.pushReminderEnabled,
      emailReminderEnabled: emailEnabled ?? oldSettings.emailReminderEnabled,
      emailCadenceDays: emailCadenceDays ?? oldSettings.emailCadenceDays,
      reminderMinDueCount: minDueCount ?? oldSettings.reminderMinDueCount,
    );
    notifyListeners();

    try {
      final result = await _repository.updateSettings(_settings!);
      if (isStale(epoch)) return;
      result.fold(
        (failure) {
          _settings = oldSettings;
          _error = userErrorText(failure);
          notifyListeners();
        },
        (_) async {
          _error = null;
          await _syncReminderWithSettings(_settings!, askPermission: true);
        },
      );
    } catch (e) {
      if (isStale(epoch)) return;
      _settings = oldSettings;
      _error = userErrorText(e);
      notifyListeners();
    }
  }

  Future<void> _syncReminderWithSettings(
    Settings settings, {
    bool askPermission = false,
  }) async {
    final epoch = resetEpoch;
    await _notificationService.ensureInitialized();
    if (isStale(epoch)) return;

    if (_hasServerPush?.call() ?? false) {
      await _notificationService.cancelDailyReminder();
      await _notificationService.ensureChannels();
      return;
    }
    if (!settings.notificationEnabled || !settings.pushReminderEnabled) {
      await _notificationService.cancelDailyReminder();
      return;
    }

    // Only prompt in response to the user switching reminders on, never as a
    // side effect of opening the app.
    if (askPermission && !await _notificationService.requestPermissions()) {
      await _notificationService.cancelDailyReminder();
      return;
    }

    if (isStale(epoch)) return;
    final parts = settings.notificationTime.split(':');
    final hour = int.tryParse(parts.first);
    final minute = parts.length > 1 ? int.tryParse(parts[1]) : null;

    if (hour == null || minute == null) {
      debugPrint('Invalid notification time: ${settings.notificationTime}');
      return;
    }

    await _notificationService.scheduleDailyReminder(
      TimeOfDay(hour: hour, minute: minute),
    );
  }

  /// Update sound setting
  Future<void> updateSoundEnabled(bool enabled) async {
    if (_settings == null) return;

    SoundService.instance.setEnabled(enabled);

    final epoch = resetEpoch;
    final oldEnabled = _settings!.soundEnabled;
    _settings = _settings!.copyWith(soundEnabled: enabled);
    notifyListeners();

    try {
      final result = await _repository.updateSettings(_settings!);
      if (isStale(epoch)) return;
      result.fold(
        (failure) {
          _settings = _settings!.copyWith(soundEnabled: oldEnabled);
          SoundService.instance.setEnabled(oldEnabled);
          _error = userErrorText(failure);
          notifyListeners();
        },
        (_) {
          _error = null;
        },
      );
    } catch (e) {
      if (isStale(epoch)) return;
      _settings = _settings!.copyWith(soundEnabled: oldEnabled);
      SoundService.instance.setEnabled(oldEnabled);
      _error = userErrorText(e);
      notifyListeners();
    }
  }

  /// Get current language name
  String get currentLanguageName {
    final lang = availableLanguages.firstWhere(
      (l) => l['code'] == language,
      orElse: () => availableLanguages.first,
    );
    return lang['name'] ?? 'English';
  }

  /// Get current language flag country code.
  String get currentLanguageFlag {
    return AppLocales.flagCodeOf(language).toUpperCase();
  }

  /// Get current goal label
  String get currentGoalLabel {
    final goal = dailyGoalPresets.firstWhere(
      (g) => g['xp'] == dailyGoalXP,
      orElse: () => dailyGoalPresets[2], // Default to "Serious"
    );
    return goal['label'] as String;
  }

  /// Get current goal icon
  IconData get currentGoalIcon {
    final goal = dailyGoalPresets.firstWhere(
      (g) => g['xp'] == dailyGoalXP,
      orElse: () => dailyGoalPresets[2],
    );
    return goal['icon'] as IconData;
  }

  /// Get ThemeMode from settings
  ThemeMode get themeMode {
    switch (theme) {
      case 'light':
        return ThemeMode.light;
      case 'dark':
        return ThemeMode.dark;
      default:
        return ThemeMode.system;
    }
  }
}
