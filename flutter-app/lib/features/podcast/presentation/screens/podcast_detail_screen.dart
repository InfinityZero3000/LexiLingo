import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';
import 'package:shimmer/shimmer.dart';

import '../../../../core/widgets/cefr_badge.dart';
import '../../../../core/widgets/content_kit.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/lottie_loading_widget.dart';
import '../../domain/entities/podcast_entities.dart';
import '../providers/podcast_provider.dart';
import '../widgets/episode_tile.dart';
import 'podcast_player_screen.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// Podcast detail screen: artwork over a blurred copy of itself, the actions
/// that matter (play the latest episode, follow) and the episode list.
///
/// Loads episodes on init via [PodcastProvider.loadEpisodes].
/// Supports follow/unfollow with SnackBar confirmation.
///
/// Phase 4: Podcast.
class PodcastDetailScreen extends StatefulWidget {
  final Podcast podcast;

  const PodcastDetailScreen({super.key, required this.podcast});

  @override
  State<PodcastDetailScreen> createState() => _PodcastDetailScreenState();
}

class _PodcastDetailScreenState extends State<PodcastDetailScreen> {
  /// Scroll depth at which the bar turns from clear-over-artwork to solid.
  static const _collapseAt = 220.0;

  final _scrollController = ScrollController();
  final _feedKey = GlobalKey();
  final _filter = TextEditingController();
  bool _descriptionExpanded = false;
  bool _followLoading = false;
  final _collapsed = ValueNotifier(false);

  @override
  void initState() {
    super.initState();
    _scrollController.addListener(_onScroll);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      context.read<PodcastProvider>()
        ..loadEpisodes(widget.podcast)
        ..loadFollowedPodcasts();
    });
  }

  @override
  void dispose() {
    _scrollController.dispose();
    _collapsed.dispose();
    _filter.dispose();
    super.dispose();
  }

  void _onScroll() {
    _collapsed.value = _scrollController.offset > _collapseAt;
  }

  Future<void> _toggleFollow() async {
    if (_followLoading) return;
    setState(() => _followLoading = true);
    try {
      final provider = context.read<PodcastProvider>();
      final wasFollowed = provider.followedPodcasts.any(
        (f) => f.feedUrl == widget.podcast.feedUrl,
      );
      await provider.toggleFollow(widget.podcast);
      if (!mounted) return;
      final isNowFollowed = context
          .read<PodcastProvider>()
          .followedPodcasts
          .any((f) => f.feedUrl == widget.podcast.feedUrl);
      if (isNowFollowed == wasFollowed) {
        AppNotifier.error('common.error'.tr());
        return;
      }
      AppNotifier.info(
        isNowFollowed
            ? 'podcast.followingSnack'.tr(
                namedArgs: {'title': widget.podcast.title},
              )
            : 'podcast.unfollowedSnack'.tr(
                namedArgs: {'title': widget.podcast.title},
              ),
        duration: const Duration(seconds: 2),
      );
    } catch (_) {
      if (mounted) AppNotifier.error('common.error'.tr());
    } finally {
      if (mounted) setState(() => _followLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ContentWidth(
        child: Consumer<PodcastProvider>(
          builder: (context, provider, _) {
            final isFollowed = provider.followedPodcasts.any(
              (f) => f.feedUrl == widget.podcast.feedUrl,
            );
            final active =
                provider.currentPodcast?.feedUrl == widget.podcast.feedUrl;
            final episodes = active
                ? provider.currentEpisodes
                : const <PodcastEpisode>[];
            final query = _filter.text.trim().toLowerCase();
            final visible = query.isEmpty
                ? episodes
                : episodes
                      .where((e) => e.title.toLowerCase().contains(query))
                      .toList();
            return LayoutBuilder(
              builder: (context, bounds) {
                final wide =
                    bounds.maxWidth >= 900 &&
                    MediaQuery.textScalerOf(context).scale(1) <= 1.35;
                final header = _Header(
                  desktop: wide,
                  podcast: widget.podcast,
                  isFollowed: isFollowed,
                  followLoading: _followLoading,
                  expanded: _descriptionExpanded,
                  onToggleExpanded: () => setState(
                    () => _descriptionExpanded = !_descriptionExpanded,
                  ),
                  onToggleFollow: _toggleFollow,
                  onPlayLatest: episodes.isEmpty
                      ? null
                      : () => _openPlayer(episodes.first),
                );
                final bar = ValueListenableBuilder<bool>(
                  valueListenable: _collapsed,
                  builder: (_, collapsed, _) => ContentTopBar(
                    title: wide
                        ? 'podcast.pageTitle'.tr()
                        : widget.podcast.title,
                    collapsed: wide || collapsed,
                    onArtwork: widget.podcast.artworkUrl.trim().isNotEmpty,
                  ),
                );
                final feed = CustomScrollView(
                  key: _feedKey,
                  controller: _scrollController,
                  slivers: [
                    if (!wide) SliverToBoxAdapter(child: header),
                    _episodeHeader(
                      wide: wide,
                      showFilter: episodes.length >= 6,
                      count:
                          !active ||
                              provider.isLoading ||
                              provider.error != null
                          ? widget.podcast.episodeCount
                          : visible.length,
                    ),
                    if (visible.isEmpty && episodes.isNotEmpty)
                      SliverToBoxAdapter(
                        child: EmptyStateWidget(
                          icon: PhosphorIconsBold.magnifyingGlass,
                          iconSize: 44,
                          title: 'emptyState.noResults'.tr(),
                          actionLabel: 'common.clear'.tr(),
                          onAction: () => setState(_filter.clear),
                        ),
                      )
                    else
                      ..._buildEpisodes(provider, visible, active),
                  ],
                );
                if (!wide) return Stack(children: [feed, bar]);
                return SafeArea(
                  top: false,
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Expanded(
                        flex: 4,
                        child: Stack(
                          fit: StackFit.expand,
                          children: [
                            SingleChildScrollView(
                              primary: false,
                              child: header,
                            ),
                            bar,
                          ],
                        ),
                      ),
                      Expanded(
                        flex: 6,
                        child: SafeArea(bottom: false, child: feed),
                      ),
                    ],
                  ),
                );
              },
            );
          },
        ),
      ),
    );
  }

  Widget _episodeHeader({
    required bool wide,
    required bool showFilter,
    required int count,
  }) {
    return SliverToBoxAdapter(
      key: const ValueKey('episode-search'),
      child: Padding(
        padding: EdgeInsets.only(top: wide ? 32 : 20, bottom: 14),
        child: Column(
          children: [
            ContentSectionHeader(
              title: 'podcast.episodeCount'.tr(namedArgs: {'count': '$count'}),
            ),
            if (showFilter || _filter.text.isNotEmpty)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 10, 20, 2),
                child: TextField(
                  controller: _filter,
                  textInputAction: TextInputAction.search,
                  onChanged: (_) => setState(() {}),
                  decoration: InputDecoration(
                    hintText: 'common.search'.tr(),
                    prefixIcon: const Icon(
                      PhosphorIconsBold.magnifyingGlass,
                      size: 20,
                    ),
                    suffixIcon: _filter.text.isEmpty
                        ? null
                        : IconButton(
                            tooltip: 'common.clear'.tr(),
                            icon: const Icon(Icons.close_rounded),
                            onPressed: () => setState(_filter.clear),
                          ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  List<Widget> _buildEpisodes(
    PodcastProvider provider,
    List<PodcastEpisode> episodes,
    bool active,
  ) {
    if (!active || provider.isLoading) {
      return [
        SliverPadding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 40),
          sliver: SliverList.separated(
            itemCount: 5,
            separatorBuilder: (_, _) => const SizedBox(height: AppSpacing.md),
            itemBuilder: (_, _) => const _EpisodeSkeleton(),
          ),
        ),
      ];
    }

    if (provider.error != null && episodes.isEmpty) {
      return [
        SliverToBoxAdapter(
          child: EmptyStateWidget(
            icon: PhosphorIconsBold.wifiSlash,
            iconSize: 48,
            title: 'podcast.failedToLoadEpisodes'.tr(),
            actionLabel: 'podcast.retry'.tr(),
            onAction: () => provider.loadEpisodes(widget.podcast),
          ),
        ),
      ];
    }

    if (episodes.isEmpty) {
      return [
        SliverToBoxAdapter(
          child: EmptyStateWidget(
            icon: PhosphorIconsBold.headphones,
            iconSize: 48,
            title: 'podcast.noEpisodes'.tr(),
          ),
        ),
      ];
    }

    return [
      SliverPadding(
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 40),
        sliver: SliverList.separated(
          itemCount: episodes.length,
          separatorBuilder: (_, _) => const SizedBox(height: AppSpacing.md),
          itemBuilder: (context, index) {
            final ep = episodes[index];
            return EpisodeTile(
              episode: ep,
              onTap: () => _openPlayer(ep),
              onDownload: ep.downloadState == DownloadState.notDownloaded
                  ? () => provider.downloadEpisode(ep)
                  : null,
            );
          },
        ),
      ),
    ];
  }

  void _openPlayer(PodcastEpisode episode) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => PodcastPlayerScreen(
          episode: episode,
          artworkUrl: episode.imageUrl ?? widget.podcast.artworkUrl,
          podcastTitle: widget.podcast.title,
        ),
      ),
    );
  }
}

// ──────────────────────────────────────
//  Header
// ──────────────────────────────────────

class _Header extends StatelessWidget {
  final bool desktop;
  final Podcast podcast;
  final bool isFollowed;
  final bool followLoading;
  final bool expanded;
  final VoidCallback onToggleExpanded;
  final VoidCallback onToggleFollow;
  final VoidCallback? onPlayLatest;

  const _Header({
    required this.desktop,
    required this.podcast,
    required this.isFollowed,
    required this.followLoading,
    required this.expanded,
    required this.onToggleExpanded,
    required this.onToggleFollow,
    required this.onPlayLatest,
  });

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final hasArtwork = podcast.artworkUrl.trim().isNotEmpty;
    final foreground = hasArtwork ? AppColors.onGradient : colors.onSurface;
    final muted = hasArtwork
        ? const Color(0xE6FFFFFF)
        : colors.onSurfaceVariant;
    final top = MediaQuery.paddingOf(context).top + 56;
    final artwork = desktop ? 216.0 : 124.0;
    return ClipRRect(
      borderRadius: const BorderRadius.vertical(bottom: Radius.circular(28)),
      child: Stack(
        children: [
          Positioned.fill(
            child: !hasArtwork
                ? ColoredBox(color: colors.surface)
                : ContentBackdrop(url: podcast.artworkUrl),
          ),
          Padding(
            padding: EdgeInsets.fromLTRB(20, top + (desktop ? 32 : 4), 20, 24),
            child: SizedBox(
              width: double.infinity,
              child: Column(
                children: [
                  DecoratedBox(
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(AppRadius.xl),
                      boxShadow: !hasArtwork
                          ? null
                          : const [
                              BoxShadow(
                                color: Color(0x44000000),
                                blurRadius: 20,
                                offset: Offset(0, 8),
                              ),
                            ],
                    ),
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(AppRadius.xl),
                      child: SizedBox.square(
                        dimension: artwork,
                        child: !hasArtwork
                            ? ColoredBox(
                                color: colors.primaryContainer,
                                child: Icon(
                                  Icons.podcasts_rounded,
                                  color: colors.onPrimaryContainer,
                                  size: artwork * .5,
                                ),
                              )
                            : ContentImage(url: podcast.artworkUrl),
                      ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Text(
                    podcast.title,
                    textAlign: TextAlign.center,
                    style: contentDisplay(
                      context,
                      size: desktop ? 28 : 22,
                      color: foreground,
                    ),
                  ),
                  const SizedBox(height: 10),
                  Wrap(
                    alignment: WrapAlignment.center,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: 10,
                    runSpacing: 8,
                    children: [
                      CefrBadge(
                        level: podcast.cefrLevel,
                        size: CefrBadgeSize.medium,
                        onColored: true,
                      ),
                      if (podcast.author.isNotEmpty)
                        Text(
                          podcast.author,
                          textAlign: TextAlign.center,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(
                            context,
                          ).textTheme.bodyMedium?.copyWith(color: muted),
                        ),
                    ],
                  ),
                  const SizedBox(height: 18),
                  _Actions(
                    onArtwork: hasArtwork,
                    isFollowed: isFollowed,
                    followLoading: followLoading,
                    onToggleFollow: onToggleFollow,
                    onPlayLatest: onPlayLatest,
                  ),
                  if (podcast.description.isNotEmpty) ...[
                    const SizedBox(height: 20),
                    _Description(
                      foreground: foreground,
                      muted: muted,
                      text: podcast.description,
                      expanded: expanded,
                      onToggle: onToggleExpanded,
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _Actions extends StatelessWidget {
  final bool onArtwork;
  final bool isFollowed;
  final bool followLoading;
  final VoidCallback onToggleFollow;
  final VoidCallback? onPlayLatest;

  const _Actions({
    required this.onArtwork,
    required this.isFollowed,
    required this.followLoading,
    required this.onToggleFollow,
    required this.onPlayLatest,
  });

  @override
  Widget build(BuildContext context) {
    return Wrap(
      alignment: WrapAlignment.center,
      spacing: 12,
      runSpacing: 12,
      children: [
        if (onPlayLatest != null)
          Stack(
            children: [
              ContentCta(
                label: 'podcast.playLatest'.tr(),
                icon: PhosphorIconsFill.play,
              ),
              Positioned.fill(
                child: Material(
                  type: MaterialType.transparency,
                  child: InkWell(
                    onTap: onPlayLatest,
                    borderRadius: BorderRadius.circular(AppRadius.xl),
                  ),
                ),
              ),
            ],
          ),
        OutlinedButton.icon(
          onPressed: followLoading ? null : onToggleFollow,
          icon: followLoading
              ? const SizedBox.square(
                  dimension: 18,
                  child: LottieLoadingWidget.tiny(),
                )
              : Icon(
                  isFollowed ? PhosphorIconsBold.check : PhosphorIconsBold.plus,
                  size: 18,
                ),
          label: Text(
            isFollowed ? 'podcast.following'.tr() : 'podcast.follow'.tr(),
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          style: OutlinedButton.styleFrom(
            foregroundColor: onArtwork ? AppColors.onGradient : null,
            disabledForegroundColor: onArtwork ? const Color(0x99FFFFFF) : null,
            side: onArtwork ? const BorderSide(color: Color(0x99FFFFFF)) : null,
            minimumSize: const Size(44, 44),
            padding: const EdgeInsets.symmetric(horizontal: 20),
            shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
          ),
        ),
      ],
    );
  }
}

class _Description extends StatelessWidget {
  final Color foreground;
  final Color muted;
  final String text;
  final bool expanded;
  final VoidCallback onToggle;

  const _Description({
    required this.foreground,
    required this.muted,
    required this.text,
    required this.expanded,
    required this.onToggle,
  });

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(
      context,
    ).textTheme.bodyMedium?.copyWith(color: muted, height: 1.5);
    return LayoutBuilder(
      builder: (context, bounds) {
        final measure = TextPainter(
          text: TextSpan(text: text, style: style),
          textDirection: Directionality.of(context),
          textScaler: MediaQuery.textScalerOf(context),
          maxLines: 3,
        )..layout(maxWidth: bounds.maxWidth);
        final truncated = measure.didExceedMaxLines;
        measure.dispose();
        return Column(
          children: [
            Text(
              text,
              textAlign: TextAlign.center,
              maxLines: expanded ? null : 3,
              overflow: expanded ? TextOverflow.visible : TextOverflow.ellipsis,
              style: style,
            ),
            if (truncated)
              TextButton(
                onPressed: onToggle,
                style: TextButton.styleFrom(
                  foregroundColor: foreground,
                  minimumSize: const Size(44, 44),
                ),
                child: Text(
                  expanded ? 'podcast.showLess'.tr() : 'podcast.showMore'.tr(),
                  // The theme's bodySmall carries its own dark colour, which beat
                  // the button's foregroundColor and left this 1.1:1 on the header.
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: foreground,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
          ],
        );
      },
    );
  }
}

// ──────────────────────────────────────
//  Skeleton
// ──────────────────────────────────────

class _EpisodeSkeleton extends StatelessWidget {
  const _EpisodeSkeleton();

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Shimmer.fromColors(
      baseColor: scheme.onSurface.withValues(alpha: 0.08),
      highlightColor: scheme.onSurface.withValues(alpha: 0.16),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: scheme.surface,
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: const SizedBox(height: 80, width: double.infinity),
      ),
    );
  }
}
