import 'package:lexilingo_app/core/widgets/stat_card.dart';
import 'level_progress_card.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/gamification/gamification.dart';
import 'package:lexilingo_app/features/level/level.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/profile/presentation/pages/edit_profile_screen.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/social_stats_row.dart';
import 'package:lexilingo_app/core/widgets/glassmorphic_components.dart'
    as glass;
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

String formatMemberSinceDate(DateTime createdAt, String locale) =>
    DateFormat('MMM yyyy', locale).format(createdAt);

String formatMemberSince(BuildContext context, DateTime? createdAt) {
  if (createdAt == null) return 'profile.member'.tr();
  return 'profile.memberSince'.tr(
    namedArgs: {
      'date': formatMemberSinceDate(
        createdAt,
        Localizations.localeOf(context).languageCode,
      ),
    },
  );
}

class ProfileHeader extends StatelessWidget {
  final UserEntity? user;
  final VoidCallback onProfileEdited;

  const ProfileHeader({
    super.key,
    required this.user,
    required this.onProfileEdited,
  });

  Future<void> _edit(BuildContext context) async {
    final changed = await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const EditProfileScreen()),
    );
    if (changed == true && context.mounted) onProfileEdited();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);
    final level = context.watch<LevelProvider>();
    final cefr = level.proficiencyLevel;
    return Material(
      color: theme.colorScheme.surface,
      borderRadius: BorderRadius.circular(AppRadius.xl),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              children: [
                Row(
                  children: [
                    glass.AnimatedProgressRing(
                      progress: LevelCalculator.numericLevelProgressPercent(
                        level.totalXp,
                      ),
                      size: 72,
                      strokeWidth: 4,
                      gradientColors: [accent, AppColors.purple],
                      child: ClipOval(
                        child: NetworkAvatarImage(
                          imageUrl: user?.avatarUrl,
                          fit: BoxFit.cover,
                          width: 62,
                          height: 62,
                          fallback: ColoredBox(
                            color: theme.colorScheme.primaryContainer,
                            child: SizedBox.square(
                              dimension: 62,
                              child: Icon(
                                Icons.person_rounded,
                                size: 34,
                                color: accent,
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Flexible(
                                child: Text(
                                  user?.displayName ?? 'profile.guestUser'.tr(),
                                  style: theme.textTheme.titleLarge?.copyWith(
                                    fontWeight: FontWeight.w800,
                                    letterSpacing: -.4,
                                  ),
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                              if (user?.isVerified == true) ...[
                                const SizedBox(width: 4),
                                Icon(
                                  Icons.verified,
                                  size: 18,
                                  color: accent,
                                  semanticLabel: 'profile.emailVerified'.tr(),
                                ),
                              ],
                            ],
                          ),
                          if (user != null)
                            Text(
                              user!.email,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: AppColorRoles.textSecondary(isDark),
                              ),
                            ),
                          const SizedBox(height: 4),
                          Text(
                            formatMemberSince(context, user?.createdAt),
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: theme.colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ),
                    ),
                    IconButton(
                      tooltip: 'profile.editProfile'.tr(),
                      icon: const Icon(Icons.edit_outlined, size: 20),
                      onPressed: () => _edit(context),
                    ),
                  ],
                ),
                if (user != null && !user!.isVerified)
                  TextButton(
                    onPressed: () => _edit(context),
                    child: StatusPill(
                      label: 'profile.emailNotVerified'.tr(),
                      tone: StatusTone.warning,
                    ),
                  ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Tooltip(
                      message: level.rankName,
                      child: InkWell(
                        borderRadius: BorderRadius.circular(12),
                        onTap: () => Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (_) => const LeaderboardScreen(),
                          ),
                        ),
                        child: RankAssetIcon(
                          rank: level.rank,
                          size: 56,
                          decorated: false,
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            level.rankName,
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                          Text(
                            level.levelVerified
                                ? 'CEFR $cefr'
                                : 'profile.levelUnverifiedValue'.tr(
                                    namedArgs: {
                                      'level': cefr,
                                      'certified': level.certifiedLevel,
                                    },
                                  ),
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: theme.colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const Divider(height: 24),
                const SocialStatsRow(),
              ],
            ),
          ),
          const ProfileXpStrip(),
        ],
      ),
    );
  }
}
