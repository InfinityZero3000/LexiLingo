import 'package:lexilingo_app/core/widgets/increase_pop.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_ui_components.dart';
import 'package:lexilingo_app/features/level/level.dart';
import 'package:lexilingo_app/features/notifications/presentation/pages/notifications_page.dart';
import 'package:lexilingo_app/features/notifications/presentation/providers/notification_provider.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';

class HomeHeader extends StatelessWidget {
  const HomeHeader({super.key});

  @override
  Widget build(BuildContext context) {
    final user = context.watch<AuthProvider>().currentUser;
    final displayName = user?.displayName.isNotEmpty == true
        ? user!.displayName
        : user?.username ?? 'profile.guestUser'.tr();
    final unread = context.select<NotificationProvider, int>((p) => p.unreadCount);
    final theme = Theme.of(context);
    final dark = theme.brightness == Brightness.dark;
    final day = DayPart.now();

    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.md,
        AppSpacing.lg,
        0,
      ),
      child: Row(
        children: [
          IconButton(
            tooltip: 'home.openProfile'.tr(),
            padding: EdgeInsets.zero,
            iconSize: AppSpacing.xl * 2,
            onPressed: () => Navigator.of(context).pushNamed('/profile'),
            icon: CircleAvatar(
              radius: AppSpacing.xl,
              backgroundColor: theme.colorScheme.primary,
              child: ClipOval(
                child: SizedBox.square(
                  dimension: kMinTapTarget,
                  child: NetworkAvatarImage(
                    imageUrl: user?.avatarUrl,
                    fallback: ColoredBox(
                      color: theme.colorScheme.primaryContainer,
                      child: Icon(
                        Icons.person_rounded,
                        size: AppSpacing.xl,
                        color: theme.colorScheme.onPrimaryContainer,
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Flexible(
                      child: Text(
                        day.phraseKey.tr(),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                    const SizedBox(width: AppSpacing.xs),
                    Icon(day.icon, size: AppSpacing.lg, color: day.color(dark)),
                  ],
                ),
                Text(
                  displayName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          _HeaderXp(key: ValueKey(user?.id)),
          const SizedBox(width: AppSpacing.sm),
          IconButton.filledTonal(
            tooltip: 'home.notificationsSemantics'.tr(
              namedArgs: {'count': '$unread'},
            ),
            onPressed: () =>
                LearnerRoute.push(context, (_) => const NotificationsPage()),
            icon: IncreasePop(
              key: ValueKey(user?.id),
              value: unread,
              child: Badge(
                isLabelVisible: unread > 0,
                label: ExcludeSemantics(
                  child: Text(unread > 9 ? '9+' : '$unread'),
                ),
                child: const Icon(PhosphorIconsBold.bell),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _HeaderXp extends StatefulWidget {
  const _HeaderXp({super.key});

  @override
  State<_HeaderXp> createState() => _HeaderXpState();
}

class _HeaderXpState extends State<_HeaderXp> {
  int? _value;
  int _revision = 0;
  bool _optimistic = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final level = context.watch<LevelProvider>();
    final total = level.totalXP;
    final saved = level.rawLevelFull['total_xp'];
    final next = saved == null && total == 0 ? null : total;
    // A refresh can correct the local award. Keep its event through settlement.
    if (_value != next && !(_optimistic && !level.isLoading)) _revision++;
    _optimistic = level.isLoading && saved != null && saved != total;
    _value = next;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final dark = theme.brightness == Brightness.dark;
    final color = dark ? AppColors.orange : AppColors.warningDark;
    return Material(
      color: AppColors.accentYellow.withValues(alpha: dark ? 0.18 : 0.28),
      shape: const StadiumBorder(),
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: AppSpacing.xs,
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.star_rounded, size: AppSpacing.lg, color: color),
            const SizedBox(width: AppSpacing.xs),
            FxCount(
              value: _value,
              eventId: _revision,
              semanticLabel: '${_value ?? 0} XP',
              builder: (_, count) => Text(
                '${formatXp(count)} XP',
                style: theme.textTheme.labelLarge?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: color,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
