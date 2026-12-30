/// User entity matching backend Phase 1 schema
/// From backend-service/app/models/user.py
class UserEntity {
  final String id; // UUID from backend
  final String email;
  final String username;
  final String displayName;
  final String? avatarUrl;
  final String provider; // 'local', 'google', 'facebook'
  final bool isVerified;
  final bool canCorrectEmail;
  final bool isOnboardingCompleted;
  final String roleSlug; // 'user', 'admin', 'super_admin' or a custom role

  /// 0 learner, 1 admin (custom roles included), 2 super admin.
  final int roleLevel;
  final String cefrLevel; // CEFR level: A1, A2, B1, B2, C1, C2

  /// What a test confirmed; rank reads it. [cefrLevel] is the working level
  /// the learner may pick, and is unverified while it sits above this one.
  final String certifiedLevel;
  final bool levelVerified;
  final String nativeLanguage; // ISO code: vi, en, ja, ko, zh, fr, es

  /// Which language Lexi explains in: [lexiReplyApp] follows the UI language,
  /// [lexiReplyNative] uses [nativeLanguage].
  final String lexiReplyLanguage;
  static const lexiReplyApp = 'app';
  static const lexiReplyNative = 'native';

  /// Whether other learners can find, open and follow this profile.
  final bool profilePublic;
  final int totalXp;
  final int numericLevel;
  final int currentStreak;

  /// Null when the backend did not say, which is not the same as zero.
  final int? lessonsCompleted;
  final DateTime? lastLogin;
  final String? lastLoginIp;
  final DateTime createdAt;
  final DateTime? updatedAt;

  /// The IANA zone the learner's day follows (streak, quests, daily reward).
  final String? timezone;

  /// When the server will accept another zone change; null means now.
  final DateTime? timezoneChangeAvailableAt;

  /// Built from the sign-in answer because the profile did not load: level,
  /// onboarding and the other learning fields are defaults, not the learner's.
  final bool isProvisional;

  UserEntity({
    required this.id,
    required this.email,
    required this.username,
    required this.displayName,
    this.avatarUrl,
    this.provider = 'local',
    this.isVerified = false,
    this.canCorrectEmail = false,
    this.isOnboardingCompleted = false,
    this.roleSlug = 'user',
    this.roleLevel = 0,
    this.cefrLevel = 'A1',
    this.certifiedLevel = 'A1',
    this.levelVerified = true,
    this.nativeLanguage = 'vi',
    this.lexiReplyLanguage = lexiReplyApp,
    this.profilePublic = true,
    this.totalXp = 0,
    this.numericLevel = 1,
    this.currentStreak = 0,
    this.lessonsCompleted,
    this.lastLogin,
    this.lastLoginIp,
    required this.createdAt,
    this.updatedAt,
    this.timezone,
    this.timezoneChangeAvailableAt,
    this.isProvisional = false,
  });

  UserEntity copyWith({
    String? id,
    String? email,
    String? username,
    String? displayName,
    String? avatarUrl,
    String? provider,
    bool? isVerified,
    bool? canCorrectEmail,
    bool? isOnboardingCompleted,
    String? roleSlug,
    int? roleLevel,
    String? cefrLevel,
    String? certifiedLevel,
    bool? levelVerified,
    String? nativeLanguage,
    String? lexiReplyLanguage,
    bool? profilePublic,
    int? totalXp,
    int? numericLevel,
    int? currentStreak,
    int? lessonsCompleted,
    DateTime? lastLogin,
    String? lastLoginIp,
    DateTime? createdAt,
    DateTime? updatedAt,
    String? timezone,
    DateTime? timezoneChangeAvailableAt,
  }) {
    return UserEntity(
      id: id ?? this.id,
      email: email ?? this.email,
      username: username ?? this.username,
      displayName: displayName ?? this.displayName,
      avatarUrl: avatarUrl ?? this.avatarUrl,
      provider: provider ?? this.provider,
      isVerified: isVerified ?? this.isVerified,
      canCorrectEmail: canCorrectEmail ?? this.canCorrectEmail,
      isOnboardingCompleted:
          isOnboardingCompleted ?? this.isOnboardingCompleted,
      roleSlug: roleSlug ?? this.roleSlug,
      roleLevel: roleLevel ?? this.roleLevel,
      cefrLevel: cefrLevel ?? this.cefrLevel,
      certifiedLevel: certifiedLevel ?? this.certifiedLevel,
      levelVerified: levelVerified ?? this.levelVerified,
      nativeLanguage: nativeLanguage ?? this.nativeLanguage,
      lexiReplyLanguage: lexiReplyLanguage ?? this.lexiReplyLanguage,
      profilePublic: profilePublic ?? this.profilePublic,
      totalXp: totalXp ?? this.totalXp,
      numericLevel: numericLevel ?? this.numericLevel,
      currentStreak: currentStreak ?? this.currentStreak,
      lessonsCompleted: lessonsCompleted ?? this.lessonsCompleted,
      lastLogin: lastLogin ?? this.lastLogin,
      lastLoginIp: lastLoginIp ?? this.lastLoginIp,
      createdAt: createdAt ?? this.createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
      timezone: timezone ?? this.timezone,
      timezoneChangeAvailableAt:
          timezoneChangeAvailableAt ?? this.timezoneChangeAvailableAt,
      isProvisional: isProvisional,
    );
  }

  /// The language Lexi should explain in, given the one the UI shows.
  String lexiReplyLanguageFor(String appLanguage) =>
      lexiReplyLanguage == lexiReplyNative ? nativeLanguage : appLanguage;

  bool get canAccessAdminPanel {
    if (roleLevel >= 1) return true;
    // Responses and cached profiles without a level still name the built-ins.
    final normalizedRole = roleSlug.trim().toLowerCase();
    return normalizedRole == 'admin' || normalizedRole == 'super_admin';
  }
}
