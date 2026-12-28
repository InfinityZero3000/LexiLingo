import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/app_button.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/core/widgets/stat_card.dart';
import 'package:lexilingo_app/core/widgets/view_state.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_asset_icon.dart';
import 'package:lexilingo_app/features/social/domain/entities/public_profile_entity.dart';
import 'package:lexilingo_app/features/social/presentation/providers/social_provider.dart';
import 'package:provider/provider.dart';

Future<void> openPublicProfile(BuildContext context, String userId) =>
    LearnerRoute.push<void>(context, (_) => PublicProfilePage(userId: userId));

class PublicProfilePage extends StatefulWidget {
  const PublicProfilePage({super.key, required this.userId});

  final String userId;

  @override
  State<PublicProfilePage> createState() => _PublicProfilePageState();
}

class _PublicProfilePageState extends State<PublicProfilePage> {
  PublicProfileEntity? _profile;
  UiText? _error;
  bool _loading = true;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (!_loading) setState(() => _loading = true);
    try {
      final profile = await context.read<SocialProvider>().loadPublicProfile(
        widget.userId,
      );
      if (!mounted) return;
      setState(() {
        _profile = profile;
        _error = null;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      final hidden =
          e is ApiErrorException &&
          e.details?['reason'] == 'profile_unavailable';
      setState(() {
        if (hidden) _profile = null;
        _error = hidden
            ? const UiText.key('social.profileUnavailable')
            : UiText.raw(userErrorText(e));
        _loading = false;
      });
    }
  }

  Future<void> _toggleFollow(PublicProfileEntity profile) async {
    final follow = !profile.isFollowing;
    final social = context.read<SocialProvider>();
    setState(() => _saving = true);
    final error = follow
        ? await social.followUser(profile.userId)
        : await social.unfollowUser(profile.userId);
    if (!mounted) return;
    setState(() {
      _saving = false;
      if (error == null) _profile = _profile?.withFollowing(follow);
    });
    if (error != null) AppNotifier.error(error);
  }

  @override
  Widget build(BuildContext context) {
    final profile = _profile;
    return Scaffold(
      appBar: AppBar(
        leading: const AppBackButton(),
        title: Text(profile?.displayName ?? 'profile.title'.tr()),
      ),
      body: SafeArea(
        top: false,
        child: ViewStateBody(
          isLoading: _loading,
          hasData: profile != null,
          error: _error,
          onRetry: _load,
          builder: (context) => ContentWidth(
            maxWidth: ContentWidth.reading,
            child: RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(AppSpacing.lg),
                children: [
                  _Header(profile: profile!),
                  if (!profile.isSelf) ...[
                    const SizedBox(height: AppSpacing.lg),
                    Center(
                      child: profile.isFollowing
                          ? AppButton.outlined(
                              label: 'social.unfollow'.tr(),
                              loading: _saving,
                              onPressed: () => _toggleFollow(profile),
                            )
                          : AppButton(
                              label: 'social.follow'.tr(),
                              loading: _saving,
                              onPressed: () => _toggleFollow(profile),
                            ),
                    ),
                  ],
                  const SizedBox(height: AppSpacing.xl),
                  _Stats(profile: profile),
                  const SizedBox(height: AppSpacing.xl),
                  _Badges(profile: profile),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.profile});

  final PublicProfileEntity profile;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodyMedium?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
    );
    final name = profile.displayName;
    return Column(
      children: [
        CircleAvatar(
          radius: 44,
          backgroundColor: theme.colorScheme.primary.withValues(alpha: 0.12),
          child: ClipOval(
            child: NetworkAvatarImage(
              imageUrl: profile.avatarUrl,
              width: 88,
              height: 88,
              cacheSize: 88,
              fallback: Center(
                child: Text(
                  name.isEmpty ? '?' : name.characters.first.toUpperCase(),
                  style: theme.textTheme.headlineMedium?.copyWith(
                    color: theme.colorScheme.primary,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        Text(
          name,
          textAlign: TextAlign.center,
          style: theme.textTheme.heading?.copyWith(fontWeight: FontWeight.w800),
        ),
        Text('@${profile.username}', style: muted),
        const SizedBox(height: AppSpacing.sm),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            RankAssetIcon(rank: profile.rank, size: 28, decorated: false),
            const SizedBox(width: AppSpacing.sm),
            Flexible(
              child: Text(
                rankDisplayNameFor(profile.rank),
                style: theme.textTheme.bodyMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        Text(
          '${'social.followersTab'.tr()}: ${profile.followers}  ·  '
          '${'social.followingTab'.tr()}: ${profile.following}',
          textAlign: TextAlign.center,
          style: muted,
        ),
      ],
    );
  }
}

class _Stats extends StatelessWidget {
  const _Stats({required this.profile});

  final PublicProfileEntity profile;

  @override
  Widget build(BuildContext context) {
    final count = NumberFormat.decimalPattern(context.locale.languageCode);
    return LayoutBuilder(
      builder: (context, box) {
        final scale = MediaQuery.textScalerOf(context).scale(1);
        final wide = box.maxWidth >= 320 * scale;
        // Beside an icon a third of a phone's width cannot hold the label.
        final icons = !wide || box.maxWidth >= 520 * scale;
        final cards = [
          StatCard(
            label: 'profile.levelTitle'.tr(),
            value: count.format(profile.level),
            icon: icons ? Icons.trending_up_rounded : null,
          ),
          StatCard(
            label: 'common.streak'.tr(),
            value: count.format(profile.currentStreak),
            icon: icons ? Icons.local_fire_department_rounded : null,
            accent: AppColors.orange,
          ),
          StatCard(
            label: 'profile.totalXp'.tr(),
            value: count.format(profile.totalXp),
            icon: icons ? Icons.bolt_rounded : null,
            accent: AppColors.gold,
          ),
        ];
        return wide
            ? Row(
                spacing: AppSpacing.sm,
                children: [for (final card in cards) Expanded(child: card)],
              )
            : Column(
                spacing: AppSpacing.sm,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: cards,
              );
      },
    );
  }
}

class _Badges extends StatelessWidget {
  const _Badges({required this.profile});

  final PublicProfileEntity profile;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '${'social.badges'.tr()} (${profile.badgeCount})',
          style: theme.textTheme.sectionTitle?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        if (profile.badges.isEmpty)
          Text(
            'social.noBadgesYet'.tr(),
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          )
        else
          Wrap(
            spacing: AppSpacing.lg,
            runSpacing: AppSpacing.lg,
            children: [
              for (final badge in profile.badges)
                SizedBox(
                  width: 88,
                  child: Column(
                    children: [
                      AchievementBadge(
                        achievement: badge,
                        isUnlocked: true,
                        size: 72,
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      Text(
                        badge.localizedName(),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        textAlign: TextAlign.center,
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ),
                ),
            ],
          ),
      ],
    );
  }
}
