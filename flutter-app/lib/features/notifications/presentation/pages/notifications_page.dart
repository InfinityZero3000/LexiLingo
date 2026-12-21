import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import '../providers/notification_provider.dart';
import '../widgets/empty_notification_widget.dart';
import '../../domain/entities/notification_entity.dart';
import '../../domain/services/notification_navigation_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/utils/hex_color.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

extension LocalizedNotificationText on NotificationEntity {
  String localizedTitle() {
    if (isStarterReward) return 'gamification.starterReward.title'.tr();
    if (adminGiftType != null) return 'notifications.adminGiftTitle'.tr();
    if (followerName != null) return 'notifications.newFollowerTitle'.tr();
    return title;
  }

  String localizedBody() {
    if (isStarterReward) {
      return 'gamification.starterReward.confirmation'.tr(
        namedArgs: {'gems': '${data?['gems'] ?? 100}'},
      );
    }
    if (followerName case final name?) {
      return 'notifications.newFollowerBody'.tr(namedArgs: {'name': name});
    }
    final giftType = adminGiftType;
    final reason = data?['reason'];
    if (giftType == null || reason is! String || reason.trim().isEmpty) {
      return body;
    }
    final name = data?['name'];
    final amount = data?['amount'];
    final quantity = data?['quantity'];
    final gift = switch (giftType) {
      'gems' when amount is int => 'notifications.adminGiftGems'.tr(
        namedArgs: {'amount': '$amount'},
      ),
      'course' when name is String => 'notifications.adminGiftCourse'.tr(
        namedArgs: {'name': name},
      ),
      'avatar' || 'shop_item' when name is String && quantity is int =>
        'notifications.adminGiftItem'.tr(
          namedArgs: {'name': name, 'quantity': '$quantity'},
        ),
      _ => data?['gift_desc'],
    };
    if (gift is! String || gift.trim().isEmpty) return body;
    return 'notifications.adminGiftBody'.tr(
      namedArgs: {'gift': gift, 'reason': reason},
    );
  }
}

/// Notifications Page
/// Displays all notifications grouped by date with real-time updates
class NotificationsPage extends StatefulWidget {
  const NotificationsPage({super.key});

  @override
  State<NotificationsPage> createState() => _NotificationsPageState();
}

class _NotificationsPageState extends State<NotificationsPage> {
  @override
  void initState() {
    super.initState();
    // Load notifications when page is opened
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<NotificationProvider>().loadNotifications(
        syncReviewReminder: true,
      );
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: PreferredSize(
        preferredSize: const Size.fromHeight(72),
        child: SafeArea(
          child: Consumer<NotificationProvider>(
            builder: (context, provider, child) {
              final unread = provider.unreadCount;
              return Container(
                height: 72,
                padding: const EdgeInsets.fromLTRB(20, 12, 12, 0),
                color: Theme.of(context).scaffoldBackgroundColor,
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.center,
                  children: [
                    if (Navigator.canPop(context))
                      AppBackButton(
                        icon: Icons.arrow_back_ios_new_rounded,
                        onPressed: () => Navigator.pop(context),
                        tooltip: 'notifications.tooltipBack'.tr(),
                        iconSize: 20,
                      ),
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Theme.of(context).colorScheme.primary,
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                      child: Icon(
                        Icons.notifications_rounded,
                        color: Theme.of(context).colorScheme.surface,
                        size: 22,
                      ),
                    ),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          FittedBox(
                            fit: BoxFit.scaleDown,
                            alignment: Alignment.centerLeft,
                            child: Text(
                              'notifications.pageTitle'.tr(),
                              maxLines: 1,
                              style: Theme.of(context).textTheme.headlineSmall
                                  ?.copyWith(fontWeight: FontWeight.bold),
                            ),
                          ),
                          Text(
                            unread > 0
                                ? 'notifications.${unread > 1 ? 'unreadCountPlural' : 'unreadCount'}'
                                      .tr(
                                        namedArgs: {'count': unread.toString()},
                                      )
                                : 'notifications.allCaughtUp'.tr(),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(
                                  color: Theme.of(
                                    context,
                                  ).colorScheme.onSurfaceVariant,
                                ),
                          ),
                        ],
                      ),
                    ),
                    if (provider.hasUnread)
                      IconButton(
                        onPressed: () => provider.markAllAsRead(),
                        icon: const Icon(Icons.done_all_rounded),
                        color: Theme.of(context).colorScheme.primary,
                        tooltip: 'notifications.markAllRead'.tr(),
                      ),
                  ],
                ),
              );
            },
          ),
        ),
      ),
      body: ContentWidth(
        maxWidth: ContentWidth.reading,
        child: Consumer<NotificationProvider>(
          builder: (context, provider, child) {
            if (provider.isLoading && provider.notifications.isEmpty) {
              return _buildLoadingState();
            }

            if (provider.errorMessage != null &&
                provider.notifications.isEmpty) {
              return _buildErrorState(context, provider);
            }

            if (!provider.hasNotifications) {
              return _buildEmptyState(context);
            }

            return RefreshIndicator(
              onRefresh: () => provider.refreshNotifications(),
              child: ListView.builder(
                padding: const EdgeInsets.only(bottom: 80),
                itemCount: provider.groupedNotifications.length,
                itemBuilder: (context, index) {
                  final group = provider.groupedNotifications[index];
                  return _buildNotificationGroup(context, group, provider);
                },
              ),
            );
          },
        ),
      ),
    );
  }

  Widget _buildLoadingState() {
    return LoadingScreen(message: 'notifications.loading'.tr());
  }

  Widget _buildErrorState(BuildContext context, NotificationProvider provider) {
    return EmptyStateWidget(
      title: 'notifications.somethingWentWrong'.tr(),
      description: provider.errorMessage ?? 'notifications.failedToLoad'.tr(),
      actionLabel: 'notifications.retry'.tr(),
      onAction: provider.loadNotifications,
    );
  }

  Widget _buildEmptyState(BuildContext context) {
    return EmptyNotificationWidget(
      title: 'notifications.emptyTitle'.tr(),
      description: 'notifications.emptyDescription'.tr(),
      buttonText: 'notifications.refresh'.tr(),
      onRefresh: () =>
          context.read<NotificationProvider>().refreshNotifications(),
    );
  }

  Widget _buildNotificationGroup(
    BuildContext context,
    NotificationGroup group,
    NotificationProvider provider,
  ) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _buildSectionHeader(context, group.title),
        ...group.notifications.asMap().entries.map((entry) {
          final index = entry.key;
          final notification = entry.value;
          return AnimatedListItem(
            index: index,
            child: _buildNotificationItem(
              context,
              notification: notification,
              onTap: () =>
                  _handleNotificationTap(context, notification, provider),
              onDismiss: () =>
                  _dismissNotification(context, notification, provider),
            ),
          );
        }),
      ],
    );
  }

  void _dismissNotification(
    BuildContext context,
    NotificationEntity notification,
    NotificationProvider provider,
  ) {
    // Delete with undo buffer
    provider.deleteNotification(notification.id, forUndo: true);

    AppNotifier.info(
      'notifications.removed'.tr(),
      duration: const Duration(seconds: 4),
      actionLabel: 'notifications.undo'.tr(),
      onAction: provider.undoDelete,
    )?.closed.then((reason) {
      // Only commit (permanent delete) when SnackBar times out or is
      // manually dismissed — NOT when it is replaced by a newer SnackBar
      // (SnackBarClosedReason.hide), which would clear the new deletion's
      // undo buffer before its own SnackBar can be acted upon.
      if (reason != SnackBarClosedReason.hide) {
        provider.commitDelete();
      }
    });
  }

  Widget _buildSectionHeader(BuildContext context, String title) {
    return Padding(
      padding: const EdgeInsets.only(
        left: AppSpacing.lg,
        right: AppSpacing.lg,
        top: AppSpacing.xl,
        bottom: 8,
      ),
      child: Text(
        title,
        style: Theme.of(context).textTheme.titleMedium?.copyWith(
          fontWeight: FontWeight.bold,
          fontSize: 18,
        ),
      ),
    );
  }

  Widget _buildNotificationItem(
    BuildContext context, {
    required NotificationEntity notification,
    required VoidCallback onTap,
    required VoidCallback onDismiss,
  }) {
    final icon = _getIconData(notification.iconIdentifier);
    final iconColor = _getColor(notification.colorHex);

    return Dismissible(
      key: Key(notification.id),
      direction: DismissDirection.endToStart,
      onDismissed: (_) => onDismiss(),
      background: Container(
        margin: const EdgeInsets.symmetric(vertical: 2),
        decoration: BoxDecoration(
          gradient: LinearGradient(
            colors: [AppColors.dangerGradient[0], const Color(0xFFDC2626)],
          ),
          borderRadius: BorderRadius.circular(AppRadius.md),
        ),
        alignment: Alignment.centerRight,
        padding: EdgeInsets.only(right: 24),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(
              Icons.delete_outline_rounded,
              color: Theme.of(context).colorScheme.surface,
              size: 24,
            ),
            SizedBox(height: AppSpacing.xs),
            Text(
              'notifications.deleteAction'.tr(),
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: Theme.of(context).colorScheme.surface,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
        ),
      ),
      child: InkWell(
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.lg,
            vertical: 12,
          ),
          decoration: BoxDecoration(
            color: notification.isRead
                ? Theme.of(context).cardColor
                : Theme.of(context).colorScheme.primary.withValues(alpha: 0.03),
            border: Border(
              bottom: BorderSide(
                color: Theme.of(
                  context,
                ).colorScheme.outlineVariant.withValues(alpha: 0.05),
              ),
            ),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (!notification.isRead)
                Container(
                  margin: const EdgeInsets.only(top: AppSpacing.xl, right: 8),
                  width: 6,
                  height: 6,
                  decoration: BoxDecoration(
                    color: Theme.of(context).colorScheme.primary,
                    shape: BoxShape.circle,
                  ),
                )
              else
                const SizedBox(width: 14),
              AppIconTile(icon: icon, color: iconColor, size: 48),
              const SizedBox(width: AppSpacing.lg),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      notification.localizedTitle(),
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      notification.localizedBody(),
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                        height: 1.3,
                      ),
                      // A gift carries the sender's note, and nothing else shows it.
                      maxLines: notification.data?['gift_type'] == null
                          ? 2
                          : 12,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Text(
                  notification.relativeTimeString,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    fontSize: 11,
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _handleNotificationTap(
    BuildContext context,
    NotificationEntity notification,
    NotificationProvider provider,
  ) {
    // Mark as read
    if (!notification.isRead) {
      provider.markAsRead(notification.id);
    }

    NotificationNavigationService.open(notification);
  }

  IconData _getIconData(String? identifier) {
    switch (identifier) {
      case 'local_fire_department':
        return Icons.local_fire_department;
      case 'schedule':
        return Icons.schedule;
      case 'emoji_events':
        return Icons.emoji_events;
      case 'new_releases':
        return Icons.new_releases;
      case 'menu_book':
        return Icons.menu_book;
      case 'people':
        return Icons.people;
      case 'info':
        return Icons.info;
      case 'update':
        return Icons.update;
      case 'mark_email_unread':
        return Icons.mark_email_unread_outlined;
      default:
        return Icons.notifications;
    }
  }

  Color _getColor(String? hexColor) {
    return colorFromHex(hexColor) ?? Theme.of(context).colorScheme.primary;
  }
}
