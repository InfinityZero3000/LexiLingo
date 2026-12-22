import 'dart:math' as math;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_asset_icon.dart';

/// Geometry shared by the artwork, loading state, podium and collapsed sheet.
/// The available height is the area *below* the league card and tabs.
class PodiumLayout {
  static const labelGap = 13.0;
  static const _header = 96.0;
  static const _gap = 10.0;
  static const _slots = {1: (0.5, 0.17), 2: (0.265, 0.368), 3: (0.735, 0.368)};

  final Size size;
  final double labelHeight;

  PodiumLayout(this.size, TextScaler scaler)
    : labelHeight = math.max(
        36.0,
        (scaler.scale(13) * 1.3).ceilToDouble() + 18,
      );

  double get artHeight => size.width * 1672 / 941;

  double _diameter(int rank) => (size.width * (rank == 1 ? 0.255 : 0.185))
      .clamp(rank == 1 ? 86.0 : 64.0, rank == 1 ? 150.0 : 98.0)
      .toDouble();

  double get _lowerEdge =>
      artHeight * _slots[2]!.$2 + _diameter(2) / 2 + labelGap + labelHeight;

  // Crop spare sky before giving up the triangular arrangement. Keep the
  // first avatar on screen and slide the illustration by the same amount.
  double get _crop => math.max(0.0, _lowerEdge + _gap + _header - size.height);

  bool get compact {
    final firstY = artHeight * _slots[1]!.$2;
    final secondY = artHeight * _slots[2]!.$2;
    final firstBottom = firstY + _diameter(1) / 2 + labelGap + labelHeight;
    return _crop > firstY - _diameter(1) / 2 - 8 ||
        firstBottom > secondY - _diameter(2) / 2 ||
        size.width < 320;
  }

  double get artOffset => compact ? 0.0 : _crop;

  // For very shallow landscape viewports the scrollable ranking itself
  // still contains all three leaders. Don't layer a sheet over their names.
  bool get listOnly =>
      size.width < 200 || size.height < _compactBottom + _gap + _header;

  double get _compactBottom => 68 + labelGap + labelHeight;

  double get _bottom => compact ? _compactBottom : _lowerEdge - artOffset;

  double get minExtent =>
      (1 - (_bottom + _gap) / size.height).clamp(0.0, 0.6).toDouble();
  double get maxExtent => math.max(0.67, minExtent + 0.25);

  ({double left, double top, double width, double diameter}) slot(int rank) {
    final (x, y) = _slots[rank]!;
    if (compact) {
      final column = rank == 1 ? 1 : (rank == 2 ? 0 : 2);
      final width = size.width / 3;
      final diameter = math.min(width - 8, rank == 1 ? 60.0 : 48.0);
      return (
        left: column * width + 2,
        top: 68 - diameter,
        width: width - 4,
        diameter: diameter,
      );
    }
    final diameter = _diameter(rank);
    final width = (diameter * (rank == 1 ? 1.58 : 1.76))
        .clamp(112.0, rank == 1 ? 166.0 : 150.0)
        .toDouble();
    return (
      left: size.width * x - width / 2,
      top: artHeight * y - diameter / 2 - artOffset,
      width: width,
      diameter: diameter,
    );
  }
}

/// Leaderboard Podium Widget
/// Displays the top 3 users on a podium
class LeaderboardPodium extends StatefulWidget {
  final String league;
  final List<LeaderboardEntryEntity> topThree;
  final List<LeaderboardEntryEntity> entries;
  final int totalParticipants;
  final Future<void> Function()? onRefresh;
  final void Function(LeaderboardEntryEntity?)? onEntrySelected;

  const LeaderboardPodium({
    super.key,
    required this.league,
    required this.topThree,
    required this.entries,
    required this.totalParticipants,
    this.onRefresh,
    this.onEntrySelected,
  });

  @override
  State<LeaderboardPodium> createState() => _LeaderboardPodiumState();
}

class _LeaderboardPodiumState extends State<LeaderboardPodium> {
  LeaderboardEntryEntity? _selectedEntry;

  @override
  void initState() {
    super.initState();
    _selectedEntry = _findCurrentUserEntry(widget.entries);
  }

  @override
  void didUpdateWidget(LeaderboardPodium oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.entries != widget.entries) {
      final previous = _selectedEntry;
      if (previous != null) {
        // Keep tracking the same user if they're still in the new list
        final updated = widget.entries.where(
          (e) => e.userId == previous.userId,
        );
        _selectedEntry = updated.isNotEmpty
            ? updated.first
            : _findCurrentUserEntry(widget.entries);
      } else {
        _selectedEntry = _findCurrentUserEntry(widget.entries);
      }
    }
  }

  LeaderboardEntryEntity? _findCurrentUserEntry(
    List<LeaderboardEntryEntity> entries,
  ) {
    final currentUserEntries = entries.where((e) => e.isCurrentUser);
    if (currentUserEntries.isNotEmpty) return currentUserEntries.first;
    return null;
  }

  void _onEntryTap(LeaderboardEntryEntity entry) {
    setState(() {
      _selectedEntry = entry;
    });
    widget.onEntrySelected?.call(entry);
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final layout = PodiumLayout(
          constraints.biggest,
          MediaQuery.textScalerOf(context),
        );
        if (layout.listOnly) return _buildRankingListPanel(context, null);

        return Stack(
          fit: StackFit.expand,
          children: [
            for (var rank = 1; rank <= 3; rank++)
              _buildHonorSlot(
                context,
                layout: layout,
                entry: widget.topThree.elementAtOrNull(rank - 1),
                rank: rank,
              ),
            DraggableScrollableSheet(
              initialChildSize: layout.minExtent,
              minChildSize: layout.minExtent,
              maxChildSize: layout.maxExtent,
              snap: true,
              builder: _buildRankingListPanel,
            ),
          ],
        );
      },
    );
  }

  Widget _buildHonorSlot(
    BuildContext context, {
    required PodiumLayout layout,
    required LeaderboardEntryEntity? entry,
    required int rank,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryColor = AppColorRoles.primary(isDark);
    final slot = layout.slot(rank);
    final avatarSize = slot.diameter;
    // The slot is the position; the badge is the place, which ties share (1, 1, 3).
    final place = entry?.rank ?? rank;
    final rankColor = _getRankColor(place);

    return Positioned(
      left: slot.left,
      top: slot.top,
      width: slot.width,
      child: GestureDetector(
        onTap: entry != null ? () => _onEntryTap(entry) : null,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Stack(
              alignment: Alignment.center,
              clipBehavior: Clip.none,
              children: [
                Container(
                  width: avatarSize,
                  height: avatarSize,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: LinearGradient(
                      colors: [
                        AppColors.surfaceLight.withValues(alpha: 0.98),
                        rankColor.withValues(alpha: 0.2),
                      ],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    border: Border.all(
                      color: entry?.isCurrentUser == true
                          ? primaryColor
                          : AppColors.surfaceLight.withValues(alpha: 0.96),
                      width: rank == 1 ? 4 : 3,
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: rankColor.withValues(alpha: 0.35),
                        blurRadius: rank == 1 ? 18 : 14,
                        offset: const Offset(0, 7),
                      ),
                    ],
                  ),
                  child: ClipOval(
                    child: entry != null
                        ? NetworkAvatarImage(
                            imageUrl: entry.avatarUrl,
                            cacheSize: avatarSize,
                            fallback: _buildInitialAvatar(context, entry),
                          )
                        : Icon(
                            Icons.person_outline,
                            color: AppColors.grey400,
                            size: avatarSize * 0.46,
                          ),
                  ),
                ),
                Positioned(
                  bottom: -6,
                  child: Container(
                    width: avatarSize * 0.36,
                    height: avatarSize * 0.36,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: rankColor,
                      border: Border.all(
                        color: AppColors.surfaceLight,
                        width: 2,
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: Theme.of(
                            context,
                          ).shadowColor.withValues(alpha: 0.16),
                          blurRadius: 8,
                          offset: const Offset(0, 3),
                        ),
                      ],
                    ),
                    child: Text(
                      '$place',
                      style: TextStyle(
                        color: AppColors.surfaceLight,
                        fontSize: avatarSize * 0.17,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: PodiumLayout.labelGap),
            if (entry != null)
              Container(
                key: ValueKey('podium-name-$rank'),
                height: layout.labelHeight,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.sm,
                  vertical: AppSpacing.sm,
                ),
                decoration: BoxDecoration(
                  color: AppColors.surfaceLight.withValues(alpha: 0.74),
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  border: Border.all(
                    color: AppColors.surfaceLight.withValues(alpha: 0.72),
                    width: 1,
                  ),
                  boxShadow: [
                    BoxShadow(
                      color: Theme.of(
                        context,
                      ).shadowColor.withValues(alpha: 0.08),
                      blurRadius: 10,
                      offset: const Offset(0, 4),
                    ),
                  ],
                ),
                child: Center(
                  widthFactor: 1,
                  child: Text(
                    entry.displayName.isEmpty
                        ? entry.username
                        : entry.displayName,
                    textAlign: TextAlign.center,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: rank == 1 ? 13 : 12,
                      height: 1.3,
                      fontWeight: entry.isCurrentUser
                          ? FontWeight.w800
                          : FontWeight.w700,
                      color: entry.isCurrentUser
                          ? AppColors.primaryDark
                          : AppColors.textDark,
                    ),
                  ),
                ),
              )
            else
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.sm,
                  vertical: AppSpacing.xs,
                ),
                decoration: BoxDecoration(
                  color: AppColors.surfaceLight.withValues(alpha: 0.68),
                  borderRadius: BorderRadius.circular(AppRadius.pill),
                ),
                child: Text(
                  '---',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: AppColorRoles.textMuted(isDark),
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildInitialAvatar(
    BuildContext context,
    LeaderboardEntryEntity entry,
  ) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final fallback = entry.displayName.isNotEmpty
        ? entry.displayName[0]
        : (entry.username.isNotEmpty ? entry.username[0] : '?');

    return Container(
      color: entry.isCurrentUser
          ? AppColorRoles.primary(isDark).withValues(alpha: 0.16)
          : AppColors.surfaceLight.withValues(alpha: 0.82),
      child: Center(
        child: Text(
          fallback.toUpperCase(),
          style: Theme.of(context).textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.bold,
            color: entry.isCurrentUser
                ? AppColorRoles.primary(isDark)
                : AppColors.grey600,
          ),
        ),
      ),
    );
  }

  Widget _buildRankingListPanel(
    BuildContext context,
    ScrollController? scrollController,
  ) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final borderColor = AppColors.surfaceLight.withValues(
      alpha: isDark ? 0.14 : 0.68,
    );
    final panelColor = isDark
        ? AppColors.surfaceDark.withValues(alpha: 0.94)
        : AppColors.surfaceLight.withValues(alpha: 0.94);

    return Padding(
      key: const ValueKey('ranking-panel'),
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
      child: ClipRRect(
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
        child: RepaintBoundary(
          child: Container(
            decoration: BoxDecoration(
              color: panelColor,
              borderRadius: const BorderRadius.vertical(
                top: Radius.circular(AppRadius.xl),
              ),
              border: Border(
                top: BorderSide(color: borderColor, width: 1.2),
                left: BorderSide(color: borderColor, width: 1.2),
                right: BorderSide(color: borderColor, width: 1.2),
              ),
            ),
            child: RefreshIndicator(
              onRefresh: widget.onRefresh ?? () async {},
              child: CustomScrollView(
                controller: scrollController,
                physics: const AlwaysScrollableScrollPhysics(),
                slivers: [
                  // Drag Handle & League Info
                  SliverToBoxAdapter(
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(
                        AppSpacing.lg,
                        AppSpacing.lg,
                        AppSpacing.lg,
                        AppSpacing.sm,
                      ),
                      child: Column(
                        children: [
                          if (scrollController != null)
                            Container(
                              width: 40,
                              height: 4,
                              margin: const EdgeInsets.only(
                                bottom: AppSpacing.md,
                              ),
                              decoration: BoxDecoration(
                                color: AppColors.grey500.withValues(alpha: 0.5),
                                borderRadius: BorderRadius.circular(2),
                              ),
                            ),
                          _buildLeaguePanelHeader(context),
                        ],
                      ),
                    ),
                  ),
                  // Ranking list items
                  SliverPadding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.lg,
                    ),
                    sliver: widget.entries.isEmpty
                        ? SliverToBoxAdapter(
                            child: Padding(
                              padding: const EdgeInsets.symmetric(
                                vertical: AppSpacing.lg,
                              ),
                              child: Text(
                                'leaderboard.noRankingsYet'.tr(),
                                textAlign: TextAlign.center,
                                style: TextStyle(
                                  color: isDark
                                      ? AppColorRoles.textSecondary(isDark)
                                      : AppColors.textMuted,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                          )
                        : SliverList(
                            delegate: SliverChildBuilderDelegate((
                              context,
                              index,
                            ) {
                              return _buildGlassRankingRow(
                                context,
                                entry: widget.entries[index],
                              );
                            }, childCount: widget.entries.length),
                          ),
                  ),
                  // Bottom spacing
                  const SliverToBoxAdapter(
                    child: SizedBox(height: AppSpacing.xl),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildLeaguePanelHeader(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Row(
      children: [
        RankAssetIcon(rank: widget.league, size: 34),
        const SizedBox(width: AppSpacing.sm),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'leaderboard.title'.tr(),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: isDark ? AppColors.textInverted : AppColors.textDark,
                ),
              ),
              widget.league == 'master'
                  ? ShaderMask(
                      shaderCallback: (bounds) => const LinearGradient(
                        colors: AppColors.masterGradient,
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                      ).createShader(bounds),
                      child: Text(
                        rankDisplayNameFor(widget.league),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.labelSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                          color: AppColors.surfaceLight,
                        ),
                      ),
                    )
                  : Text(
                      rankDisplayNameFor(widget.league),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: rankVisualDataFor(widget.league).color,
                      ),
                    ),
            ],
          ),
        ),
        Flexible(
          child: Text(
            'leaderboard.participants'.tr(
              namedArgs: {'count': widget.totalParticipants.toString()},
            ),
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w700,
              color: AppColorRoles.textMuted(isDark),
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
      ],
    );
  }

  Widget _buildGlassRankingRow(
    BuildContext context, {
    required LeaderboardEntryEntity entry,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryColor = AppColorRoles.primary(isDark);
    final rankColor = _getRankColor(entry.rank);
    final name = entry.displayName.isNotEmpty
        ? entry.displayName
        : entry.username;
    final isSelected = _selectedEntry?.userId == entry.userId;

    return GestureDetector(
      onTap: () => _onEntryTap(entry),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        margin: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: isSelected
              ? primaryColor.withValues(alpha: isDark ? 0.28 : 0.16)
              : entry.isCurrentUser
              ? primaryColor.withValues(alpha: isDark ? 0.22 : 0.13)
              : AppColors.surfaceLight.withValues(alpha: isDark ? 0.08 : 0.48),
          borderRadius: BorderRadius.circular(AppRadius.lg),
          border: Border.all(
            color: isSelected
                ? primaryColor.withValues(alpha: 0.7)
                : entry.isCurrentUser
                ? primaryColor.withValues(alpha: 0.52)
                : AppColors.surfaceLight.withValues(alpha: isDark ? 0.1 : 0.5),
            width: isSelected ? 1.5 : 1.0,
          ),
        ),
        child: Row(
          children: [
            Container(
              width: 32,
              height: 32,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: rankColor.withValues(alpha: 0.15),
                border: Border.all(color: rankColor.withValues(alpha: 0.5)),
              ),
              child: Text(
                '${entry.rank}',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: rankColor,
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Container(
              width: 42,
              height: 42,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: AppColors.surfaceLight.withValues(alpha: 0.72),
                border: Border.all(
                  color: entry.isCurrentUser
                      ? primaryColor
                      : AppColors.surfaceLight.withValues(alpha: 0.84),
                  width: entry.isCurrentUser ? 2 : 1,
                ),
              ),
              child: ClipOval(
                child: NetworkAvatarImage(
                  imageUrl: entry.avatarUrl,
                  cacheSize: 42,
                  fallback: _buildInitialAvatar(context, entry),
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
                          name,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                fontWeight: entry.isCurrentUser
                                    ? FontWeight.w800
                                    : FontWeight.w700,
                                color: entry.isCurrentUser
                                    ? primaryColor
                                    : (isDark
                                          ? AppColors.textInverted
                                          : AppColors.textDark),
                              ),
                        ),
                      ),
                      if (entry.isCurrentUser) ...[
                        const SizedBox(width: AppSpacing.sm),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 7,
                            vertical: 2,
                          ),
                          decoration: BoxDecoration(
                            color: primaryColor,
                            borderRadius: BorderRadius.circular(AppRadius.pill),
                          ),
                          child: Text(
                            'leaderboard.you'.tr(),
                            style: Theme.of(context).textTheme.labelSmall
                                ?.copyWith(
                                  fontWeight: FontWeight.w800,
                                  color: Theme.of(
                                    context,
                                  ).colorScheme.onPrimary,
                                ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  const SizedBox(height: 2),
                  Row(
                    children: [
                      RankAssetIcon(
                        rank: entry.userRank,
                        size: 18,
                        decorated: false,
                      ),
                      const SizedBox(width: AppSpacing.xs),
                      Flexible(
                        child: Text(
                          'gamification.rankLessons'.tr(
                            namedArgs: {
                              'rank': rankDisplayNameFor(entry.userRank),
                              'count': '${entry.lessonsCompleted}',
                            },
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.bodySmall
                              ?.copyWith(
                                color: AppColorRoles.textMuted(isDark),
                                fontWeight: FontWeight.w600,
                              ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Container(
              constraints: const BoxConstraints(minWidth: 64),
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: AppSpacing.sm,
              ),
              decoration: BoxDecoration(
                color: AppColors.gold.withValues(alpha: isDark ? 0.22 : 0.18),
                borderRadius: BorderRadius.circular(AppRadius.pill),
                border: Border.all(
                  color: AppColors.gold.withValues(alpha: 0.3),
                ),
              ),
              child: Text(
                '${entry.xpEarned} XP',
                textAlign: TextAlign.center,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: AppColors.goldDark,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Color _getRankColor(int rank) {
    switch (rank) {
      case 1:
        return AppColors.gold;
      case 2:
        return AppColors.textMuted;
      case 3:
        return AppColors.bronze;
      default:
        return AppColors.grey500;
    }
  }
}

/// Leaderboard Entry Row Widget
class LeaderboardEntryRow extends StatelessWidget {
  final LeaderboardEntryEntity entry;
  final VoidCallback? onTap;

  const LeaderboardEntryRow({super.key, required this.entry, this.onTap});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryColor = AppColorRoles.primary(isDark);

    return GestureDetector(
      onTap: onTap,
      child: Container(
        margin: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: AppSpacing.sm,
        ),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppRadius.md),
          color: entry.isCurrentUser
              ? primaryColor.withValues(alpha: 0.08)
              : (isDark ? AppColors.surfaceDark : AppColors.surfaceLight),
          border: Border.all(
            color: entry.isCurrentUser
                ? primaryColor.withValues(alpha: 0.5)
                : AppColors.grey500.withValues(alpha: 0.12),
          ),
        ),
        child: Row(
          children: [
            Container(
              width: 30,
              height: 30,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                border: Border.all(
                  color: _getRankColor(entry.rank).withValues(alpha: 0.45),
                ),
              ),
              child: Text(
                '${entry.rank}',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: _getRankColor(entry.rank),
                ),
              ),
            ),

            const SizedBox(width: AppSpacing.sm),

            Container(
              width: 48,
              height: 48,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: entry.isCurrentUser
                    ? primaryColor.withValues(alpha: 0.2)
                    : AppColors.grey200,
                border: entry.isCurrentUser
                    ? Border.all(color: primaryColor, width: 2)
                    : null,
              ),
              child: ClipOval(
                child: NetworkAvatarImage(
                  imageUrl: entry.avatarUrl,
                  fallback: _buildInitial(context),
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
                          entry.displayName,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                fontWeight: entry.isCurrentUser
                                    ? FontWeight.bold
                                    : FontWeight.w500,
                                color: entry.isCurrentUser
                                    ? primaryColor
                                    : (isDark
                                          ? AppColors.textInverted
                                          : AppColors.textDark),
                              ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      if (entry.isCurrentUser) ...[
                        const SizedBox(width: AppSpacing.sm),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.sm,
                            vertical: 2,
                          ),
                          decoration: BoxDecoration(
                            color: primaryColor,
                            borderRadius: BorderRadius.circular(AppRadius.sm),
                          ),
                          child: Text(
                            'leaderboard.you'.tr(),
                            style: Theme.of(context).textTheme.labelSmall
                                ?.copyWith(
                                  fontWeight: FontWeight.bold,
                                  color: Theme.of(
                                    context,
                                  ).colorScheme.onPrimary,
                                ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  Text(
                    'gamification.lessonsCompletedCount'.tr(
                      namedArgs: {'count': '${entry.lessonsCompleted}'},
                    ),
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
                  ),
                ],
              ),
            ),

            Container(
              constraints: const BoxConstraints(minWidth: 68),
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.md,
                vertical: AppSpacing.sm,
              ),
              decoration: BoxDecoration(
                color: AppColors.orange.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(AppRadius.pill),
              ),
              child: Text(
                '${entry.xpEarned}',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: AppColors.deepOrange,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildInitial(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final fallback = entry.displayName.isNotEmpty
        ? entry.displayName[0]
        : (entry.username.isNotEmpty ? entry.username[0] : '?');

    return Center(
      child: Text(
        fallback.toUpperCase(),
        style: Theme.of(context).textTheme.bodyLarge?.copyWith(
          fontWeight: FontWeight.bold,
          color: entry.isCurrentUser
              ? AppColorRoles.primary(isDark)
              : AppColors.grey600,
        ),
      ),
    );
  }

  Color _getRankColor(int rank) {
    switch (rank) {
      case 1:
        return AppColors.orange;
      case 2:
        return AppColors.textMuted;
      case 3:
        return AppColors.warning;
      default:
        return AppColors.grey500;
    }
  }
}
