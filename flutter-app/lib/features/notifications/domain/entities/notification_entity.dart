import 'package:lexilingo_app/core/navigation/word_link.dart';
import 'package:lexilingo_app/core/l10n/relative_time.dart';
import 'package:equatable/equatable.dart';

/// Notification types supported by the app
enum NotificationType {
  /// Reminder to complete daily learning
  streakReminder,

  /// Reminder to start a lesson
  lessonReminder,

  /// Reminder to review due vocabulary
  vocabularyReviewReminder,

  /// Achievement unlocked
  achievement,

  /// New content available
  newContent,

  /// Weekly summary ready
  weeklySummary,

  /// Social interaction (friend activity)
  social,

  /// System notification
  system,

  /// General notification
  general,
}

/// Notification Entity
/// Represents a single notification in the app
class NotificationEntity extends Equatable {
  /// Unique identifier for the notification
  final String id;

  /// Type of notification for categorization and handling
  final NotificationType type;

  /// Notification title
  final String title;

  /// Notification body/message
  final String body;

  /// Timestamp when notification was created/received
  final DateTime timestamp;

  /// Whether the notification has been read
  final bool isRead;

  /// Additional data associated with the notification
  /// Can contain targetId, route, etc.
  final Map<String, dynamic>? data;

  /// Icon identifier for display
  final String? iconIdentifier;

  /// Color hex for the notification icon background
  final String? colorHex;

  const NotificationEntity({
    required this.id,
    required this.type,
    required this.title,
    required this.body,
    required this.timestamp,
    this.isRead = false,
    this.data,
    this.iconIdentifier,
    this.colorHex,
  });

  /// Create a copy with updated fields
  NotificationEntity copyWith({
    String? id,
    NotificationType? type,
    String? title,
    String? body,
    DateTime? timestamp,
    bool? isRead,
    Map<String, dynamic>? data,
    String? iconIdentifier,
    String? colorHex,
  }) {
    return NotificationEntity(
      id: id ?? this.id,
      type: type ?? this.type,
      title: title ?? this.title,
      body: body ?? this.body,
      timestamp: timestamp ?? this.timestamp,
      isRead: isRead ?? this.isRead,
      data: data ?? this.data,
      iconIdentifier: iconIdentifier ?? this.iconIdentifier,
      colorHex: colorHex ?? this.colorHex,
    );
  }

  /// Mark notification as read
  NotificationEntity markAsRead() {
    return copyWith(isRead: true);
  }

  /// Check if notification is from today
  bool get isToday {
    final now = DateTime.now();
    return timestamp.year == now.year &&
        timestamp.month == now.month &&
        timestamp.day == now.day;
  }

  /// Check if notification is from yesterday
  bool get isYesterday {
    final yesterday = DateTime.now().subtract(const Duration(days: 1));
    return timestamp.year == yesterday.year &&
        timestamp.month == yesterday.month &&
        timestamp.day == yesterday.day;
  }

  /// Get relative time string (e.g., "2m ago", "1h ago", "Yesterday")
  String get relativeTimeString => relativeTime(timestamp);

  /// Get target ID from data if available
  String? get targetId => _readString(data?['target_id']);

  /// Get route from data if available
  String? get route => _readString(data?['route']);

  /// The server's welcome-gift row. Its stored text is in whatever language
  /// the account had at sign-up, so the app words it itself.
  bool get isStarterReward =>
      _readString(data?['type']) == 'starter_reward' ||
      data?['reward_key'] != null;

  String? get adminGiftType {
    if (type != NotificationType.system) return null;
    final giftType = _readString(data?['gift_type']);
    return switch (giftType) {
      'gems' || 'course' || 'avatar' || 'shop_item' => giftType,
      _ => null,
    };
  }

  String? get followerName => type == NotificationType.social
      ? _readString(data?['follower_username'])
      : null;

  /// Whether this notification should close back to the app root.
  bool get opensRoot {
    final directRoute = route;
    if (directRoute != null) {
      return _isRootRoute(directRoute);
    }
    return _readString(data?['type']) == 'starter_reward';
  }

  /// Best app route for this notification.
  ///
  /// Backend/FCM payloads can override this with `data.route`. If no explicit
  /// route is provided, the app falls back to the closest existing screen.
  String? get destinationRoute {
    if (route == dailyWordPath || data?['type'] == 'word_of_day') {
      return dailyWordRoute(data?['vocabulary_id']);
    }
    final directRoute = route;
    if (directRoute != null && !_isRootRoute(directRoute)) {
      return directRoute;
    }

    switch (type) {
      case NotificationType.streakReminder:
        return '/today-plan';
      case NotificationType.lessonReminder:
        return '/courses';
      case NotificationType.vocabularyReviewReminder:
        return '/vocabulary/review';
      case NotificationType.achievement:
        return '/achievements';
      case NotificationType.newContent:
        return '/courses';
      case NotificationType.weeklySummary:
        return '/profile';
      case NotificationType.social:
        return '/social';
      case NotificationType.system:
      case NotificationType.general:
        return null;
    }
  }

  /// Factory for creating notification from FCM message
  factory NotificationEntity.fromFcm({
    required String id,
    required String title,
    required String body,
    Map<String, dynamic>? data,
  }) {
    final typeString = data?['type'] as String?;
    final type = _parseNotificationType(typeString);

    return NotificationEntity(
      id: id,
      type: type,
      title: title,
      body: body,
      timestamp: DateTime.now(),
      isRead: false,
      data: data,
      iconIdentifier: _getIconForType(type),
      colorHex: _getColorForType(type),
    );
  }

  /// Factory for creating notification from backend persisted payload.
  factory NotificationEntity.fromBackend(Map<String, dynamic> json) {
    final typeString = json['type'] as String?;
    final type = _parseNotificationType(typeString);
    final timestampRaw =
        json['created_at'] as String? ?? json['timestamp'] as String?;
    final timestamp = timestampRaw != null
        ? DateTime.tryParse(timestampRaw) ?? DateTime.now()
        : DateTime.now();
    final data = json['data'] is Map<String, dynamic>
        ? json['data'] as Map<String, dynamic>
        : null;

    return NotificationEntity(
      id: json['id'] as String,
      type: type,
      title: json['title'] as String? ?? 'Notification',
      body: json['body'] as String? ?? '',
      timestamp: timestamp,
      isRead: json['is_read'] as bool? ?? json['isRead'] as bool? ?? false,
      data: data,
      iconIdentifier: _getIconForType(type),
      colorHex: _getColorForType(type),
    );
  }

  /// Parse notification type from string
  static NotificationType _parseNotificationType(String? typeString) {
    switch (typeString) {
      case 'streak_reminder':
        return NotificationType.streakReminder;
      case 'lesson_reminder':
        return NotificationType.lessonReminder;
      case 'vocabulary_review_reminder':
        return NotificationType.vocabularyReviewReminder;
      case 'achievement':
      case 'achievement_unlocked':
      case 'achievements':
        return NotificationType.achievement;
      case 'new_content':
      case 'new_content_available':
        return NotificationType.newContent;
      case 'weekly_summary':
        return NotificationType.weeklySummary;
      case 'social':
        return NotificationType.social;
      case 'system':
        return NotificationType.system;
      default:
        return NotificationType.general;
    }
  }

  /// Get icon identifier for notification type
  static String _getIconForType(NotificationType type) {
    switch (type) {
      case NotificationType.streakReminder:
        return 'local_fire_department';
      case NotificationType.lessonReminder:
      case NotificationType.vocabularyReviewReminder:
        return 'schedule';
      case NotificationType.achievement:
        return 'emoji_events';
      case NotificationType.newContent:
        return 'new_releases';
      case NotificationType.weeklySummary:
        return 'menu_book';
      case NotificationType.social:
        return 'people';
      case NotificationType.system:
        return 'info';
      case NotificationType.general:
        return 'notifications';
    }
  }

  /// Get color hex for notification type
  static String _getColorForType(NotificationType type) {
    switch (type) {
      case NotificationType.streakReminder:
        return '#FF9800'; // Orange
      case NotificationType.lessonReminder:
      case NotificationType.vocabularyReviewReminder:
        return '#2196F3'; // Blue
      case NotificationType.achievement:
        return '#FFD700'; // Gold
      case NotificationType.newContent:
        return '#4CAF50'; // Green
      case NotificationType.weeklySummary:
        return '#9C27B0'; // Purple
      case NotificationType.social:
        return '#00BCD4'; // Cyan
      case NotificationType.system:
        return '#607D8B'; // Blue Grey
      case NotificationType.general:
        return '#2196F3'; // Blue
    }
  }

  static String? _readString(Object? value) {
    if (value is! String) return null;
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  static bool _isRootRoute(String route) {
    return route == '/' ||
        route == '/home' ||
        route == 'home' ||
        route == 'root';
  }

  @override
  List<Object?> get props => [
    id,
    type,
    title,
    body,
    timestamp,
    isRead,
    data,
    iconIdentifier,
    colorHex,
  ];
}

/// Notification group for displaying in sections
class NotificationGroup {
  final String title;
  final List<NotificationEntity> notifications;

  const NotificationGroup({required this.title, required this.notifications});

  /// Check if group has any unread notifications
  bool get hasUnread => notifications.any((n) => !n.isRead);

  /// Get count of unread notifications in this group
  int get unreadCount => notifications.where((n) => !n.isRead).length;
}
