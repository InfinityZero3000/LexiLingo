import 'dart:async';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/horizontal_shelf.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/content_kit.dart';
import 'package:lexilingo_app/core/widgets/empty_state_widget.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/theme/app_theme.dart';
import '../../domain/entities/youtube_entities.dart';
import '../providers/youtube_provider.dart';
import '../widgets/youtube_video_tiles.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// YouTube explore screen: a hero of recommended videos, topic chips, channel
/// avatars and a shelf, plus tabs for recommended / saved / history.
class YouTubeExploreScreen extends StatefulWidget {
  const YouTubeExploreScreen({super.key});

  @override
  State<YouTubeExploreScreen> createState() => _YouTubeExploreScreenState();
}

class _YouTubeExploreScreenState extends State<YouTubeExploreScreen>
    with SingleTickerProviderStateMixin {
  static const _maxHero = 4;
  static const _savedTabIndex = 2;

  final _searchController = TextEditingController();
  final _scrollController = ScrollController();
  Timer? _debounce;
  late final YouTubeProvider _youtubeProvider;
  late final TabController _tabController;
  int _categoryIndex = 0;

  @override
  void initState() {
    super.initState();
    _youtubeProvider = context.read<YouTubeProvider>();
    _tabController = TabController(length: 4, vsync: this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _youtubeProvider.clearSearch();
      final args = ModalRoute.of(context)?.settings.arguments;
      if (args is Map && args['channelId'] is String) {
        final name = args['channelName']?.toString() ?? '';
        _searchController.text = name;
        _youtubeProvider.loadChannelVideos(
          args['channelId'],
          channelName: name,
        );
      }
      _youtubeProvider.loadChannels();
      _refreshFeed();
    });
    _scrollController.addListener(_onScroll);
  }

  @override
  void dispose() {
    _tabController.dispose();
    _youtubeProvider.clearAll();
    _searchController.dispose();
    _scrollController.dispose();
    _debounce?.cancel();
    super.dispose();
  }

  void _onBackPressed() {
    _debounce?.cancel();
    if (_youtubeProvider.searchQuery.isNotEmpty) {
      _searchController.clear();
      _youtubeProvider.clearSearch();
    } else {
      Navigator.pop(context);
    }
  }

  void _onScroll() {
    if (_youtubeProvider.searchQuery.isNotEmpty &&
        _youtubeProvider.error == null &&
        _scrollController.position.pixels >=
            _scrollController.position.maxScrollExtent - 200) {
      _youtubeProvider.loadMoreResults();
    }
  }

  void _onSearchChanged(String query) {
    query = query.trim();
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 500), () {
      if (query.length >= 2) {
        context.read<YouTubeProvider>().searchVideos(query);
      } else {
        context.read<YouTubeProvider>().clearSearch();
      }
    });
  }

  Future<void> _reloadDiscovery() async {
    _youtubeProvider.invalidateDiscovery();
    await Future.wait<void>([
      _youtubeProvider.loadChannels(category: _categories[_categoryIndex].key),
      _refreshFeed(),
    ]);
  }

  Future<void> _refreshFeed() {
    final words = context.read<VocabProvider?>()?.words;
    final courses = context.read<CourseProvider?>()?.enrolledCourses;
    return _youtubeProvider.loadRecommendations(
      level: context.read<AuthProvider?>()?.user?.cefrLevel ?? '',
      studyTerms: [
        if (courses != null)
          for (final course in courses.take(8)) ...[
            course.title,
            ...course.tags,
          ],
        if (words != null)
          for (final word in words.where((w) => !w.isLearned).take(40))
            word.word,
      ],
    );
  }

  Future<void> _openVideo(
    YouTubeVideo video, {
    bool recommended = false,
  }) async {
    if (recommended) {
      trackProductEvent('youtube_feed_opened', source: 'youtube_explore');
    }
    trackContentInteraction(
      itemType: 'video',
      itemId: video.videoId,
      action: 'open',
      source: 'youtube_explore',
    );
    final epoch = _youtubeProvider.resetEpoch;
    await Navigator.pushNamed(context, '/youtube/player', arguments: video);
    if (!mounted || _youtubeProvider.isStale(epoch)) return;
    if (recommended &&
        _youtubeProvider.watchHistory.any((v) => v.videoId == video.videoId)) {
      trackProductEvent('youtube_feed_watched', source: 'youtube_explore');
    }
    if (mounted) await _refreshFeed();
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _onBackPressed();
      },
      child: Scaffold(
        body: ContentWidth(
          child: SafeArea(
            child: Column(
              children: [
                _buildHeader(context),
                _buildSearchField(context),
                Expanded(
                  child: Consumer<YouTubeProvider>(
                    builder: (context, provider, _) {
                      if (provider.searchQuery.isNotEmpty) {
                        return _buildSearchResults(provider);
                      }
                      return Column(
                        children: [
                          _buildTabBar(context),
                          Expanded(
                            child: TabBarView(
                              controller: _tabController,
                              children: [
                                RefreshIndicator(
                                  onRefresh: _reloadDiscovery,
                                  child: _buildHome(provider),
                                ),
                                _buildRecommendationsTab(provider),
                                _buildSavedTab(provider),
                                _buildHistoryTab(provider),
                              ],
                            ),
                          ),
                        ],
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  // ──────────────────────────────────────
  //  Header, search, tabs
  // ──────────────────────────────────────

  Widget _buildHeader(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.sm,
        AppSpacing.sm,
        AppSpacing.sm,
        0,
      ),
      child: Row(
        children: [
          AppBackButton(onPressed: _onBackPressed),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'youtube.exploreTitle'.tr(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: contentDisplay(context),
                ),
                Text(
                  'youtube.learnThroughVideo'.tr(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(
                    context,
                  ).textTheme.bodySmall?.copyWith(color: contentMuted(context)),
                ),
              ],
            ),
          ),
          IconButton(
            onPressed: _showGuideDialog,
            tooltip: 'youtube.guideTitle'.tr(),
            style: IconButton.styleFrom(minimumSize: const Size.square(48)),
            icon: const Icon(PhosphorIconsBold.question),
          ),
          Consumer<YouTubeProvider>(
            builder: (context, provider, _) {
              final count = provider.savedVideos.length;
              return IconButton(
                onPressed: () {
                  if (_youtubeProvider.searchQuery.isNotEmpty) {
                    _debounce?.cancel();
                    _searchController.clear();
                    _youtubeProvider.clearSearch();
                  }
                  _tabController.animateTo(_savedTabIndex);
                },
                tooltip: 'youtube.tabSaved'.tr(),
                style: IconButton.styleFrom(minimumSize: const Size.square(48)),
                icon: Badge(
                  isLabelVisible: count > 0,
                  label: Text(count > 9 ? '9+' : '$count'),
                  child: Icon(
                    count > 0
                        ? PhosphorIconsFill.bookmarkSimple
                        : PhosphorIconsBold.bookmarkSimple,
                  ),
                ),
              );
            },
          ),
        ],
      ),
    );
  }

  Widget _buildSearchField(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final muted = contentMuted(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, AppSpacing.md, 20, AppSpacing.md),
      child: TextField(
        controller: _searchController,
        textInputAction: TextInputAction.search,
        onChanged: (q) {
          _onSearchChanged(q);
          setState(() {});
        },
        decoration: InputDecoration(
          hintText: 'youtube.searchHint'.tr(),
          hintStyle: Theme.of(
            context,
          ).textTheme.bodyMedium?.copyWith(color: muted),
          prefixIcon: Icon(PhosphorIconsBold.magnifyingGlass, color: muted),
          suffixIcon: _searchController.text.isEmpty
              ? null
              : IconButton(
                  icon: const Icon(PhosphorIconsBold.x, size: 18),
                  onPressed: () {
                    _debounce?.cancel();
                    _searchController.clear();
                    context.read<YouTubeProvider>().clearSearch();
                    setState(() {});
                  },
                ),
          filled: true,
          fillColor: scheme.surface,
          contentPadding: const EdgeInsets.symmetric(horizontal: 20),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(AppRadius.xl),
            borderSide: BorderSide(color: scheme.outlineVariant),
          ),
          focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(AppRadius.xl),
            borderSide: BorderSide(color: scheme.primary, width: 2),
          ),
        ),
      ),
    );
  }

  Widget _buildTabBar(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return TabBar(
      controller: _tabController,
      // Scrollable so each tab is as wide as its label: four equal quarters
      // clip a bold "Khám phá" (and longer words in other languages).
      isScrollable: true,
      tabAlignment: TabAlignment.start,
      dividerColor: scheme.outlineVariant,
      indicatorColor: scheme.primary,
      indicatorWeight: 3,
      labelColor: scheme.primary,
      unselectedLabelColor: contentMuted(context),
      labelStyle: Theme.of(
        context,
      ).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
      unselectedLabelStyle: Theme.of(
        context,
      ).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w500),
      tabs: [
        Tab(text: 'youtube.tabExplore'.tr()),
        Tab(text: 'youtube.tabRecommended'.tr()),
        Tab(text: 'youtube.tabSaved'.tr()),
        Tab(text: 'youtube.tabHistory'.tr()),
      ],
    );
  }

  // ──────────────────────────────────────
  //  Home tab
  // ──────────────────────────────────────

  // Getter, not a const list: labels must be resolved after a locale switch.
  List<({String label, String? key})> get _categories => [
    (label: 'youtube.filterAll'.tr(), key: null),
    (label: 'youtube.catGeneral'.tr(), key: 'general'),
    (label: 'youtube.catPronunciation'.tr(), key: 'pronunciation'),
    (label: 'youtube.catAcademic'.tr(), key: 'academic'),
    (label: 'youtube.catNews'.tr(), key: 'news'),
  ];

  Widget _buildHome(YouTubeProvider provider) {
    if (provider.isLoadingChannels && provider.channels.isEmpty) {
      return const Center(child: LottieLoadingWidget.medium());
    }

    final recommended = provider.recommendedVideos;
    final hero = recommended.take(_maxHero).toList();
    final shelf = recommended.skip(_maxHero).toList();
    final categories = _categories;

    return CustomScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      controller: _scrollController,
      slivers: [
        if (hero.isNotEmpty)
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: ContentCarousel(
                count: hero.length,
                height: ContentHero.heightOf(context),
                itemBuilder: (context, i) => ContentHero(
                  imageUrl: youTubeThumbnailUrl(hero[i]),
                  fallbackImageUrl: youTubeFallbackThumbnailUrl(hero[i]),
                  fallbackIcon: PhosphorIconsBold.playCircle,
                  eyebrow: hero[i].channelTitle,
                  title: hero[i].title,
                  cta: ContentCta(
                    label: 'youtube.watchNow'.tr(),
                    icon: PhosphorIconsFill.play,
                  ),
                  onTap: () => _openVideo(hero[i], recommended: true),
                ),
              ),
            ),
          ),
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.only(top: AppSpacing.xl),
            child: ContentChipBar(
              labels: [for (final c in categories) c.label],
              selected: _categoryIndex,
              onSelected: (i) {
                setState(() => _categoryIndex = i);
                provider.loadChannels(category: categories[i].key);
              },
            ),
          ),
        ),
        if (provider.channels.isNotEmpty) ...[
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(
                top: AppSpacing.xl,
                bottom: AppSpacing.md,
              ),
              child: ContentSectionHeader(title: 'youtube.channelsTitle'.tr()),
            ),
          ),
          SliverToBoxAdapter(
            child: SizedBox(
              height: YouTubeChannelAvatar.rowHeight(context),
              child: HorizontalShelf(
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 20),
                  itemCount: provider.channels.length,
                  separatorBuilder: (_, _) =>
                      const SizedBox(width: AppSpacing.md),
                  itemBuilder: (context, i) {
                    final channel = provider.channels[i];
                    return YouTubeChannelAvatar(
                      channel: channel,
                      onTap: () {
                        _debounce?.cancel();
                        provider.loadChannelVideos(
                          channel.id,
                          channelName: channel.name,
                        );
                      },
                    );
                  },
                ),
              ),
            ),
          ),
        ],
        if (recommended.isEmpty && provider.isLoadingRecommendations)
          const SliverToBoxAdapter(
            child: Padding(
              padding: EdgeInsets.all(AppSpacing.lg),
              child: Center(child: LottieLoadingWidget.medium()),
            ),
          ),
        if (recommended.isEmpty &&
            !provider.isLoadingRecommendations &&
            provider.fallbackVideos.isEmpty)
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xl),
              child: EmptyStateWidget(
                icon:
                    provider.recommendationError != null ||
                        provider.channelsError != null
                    ? PhosphorIconsBold.warningCircle
                    : PhosphorIconsBold.sparkle,
                iconSize: 40,
                title:
                    provider.recommendationError != null ||
                        provider.channelsError != null
                    ? _localizedApiError(
                        (provider.recommendationError ??
                            provider.channelsError)!,
                      )
                    : 'youtube.noRecommendations'.tr(),
                actionLabel: 'common.retry'.tr(),
                onAction: _reloadDiscovery,
              ),
            ),
          ),
        // The legacy cache is browse-only. Never advertise these unverified
        // uploads as personalized/validated recommendations.
        if (recommended.isEmpty && provider.fallbackVideos.isNotEmpty) ...[
          if (provider.recommendationError != null)
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 20,
                  vertical: AppSpacing.sm,
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        _localizedApiError(provider.recommendationError!),
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                    ),
                    TextButton(
                      onPressed: _reloadDiscovery,
                      child: Text('common.retry'.tr()),
                    ),
                  ],
                ),
              ),
            ),
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: 20,
                vertical: AppSpacing.md,
              ),
              child: Text(
                'youtube.cachedVideos'.tr(),
                style: Theme.of(context).textTheme.titleMedium,
              ),
            ),
          ),
          SliverToBoxAdapter(
            child: SizedBox(
              height: YouTubeShelfCard.rowHeight(context),
              child: HorizontalShelf(
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 20),
                  itemCount: provider.fallbackVideos.length,
                  separatorBuilder: (_, _) =>
                      const SizedBox(width: AppSpacing.lg),
                  itemBuilder: (context, i) {
                    final video = provider.fallbackVideos[i];
                    return YouTubeShelfCard(
                      video: video,
                      onTap: () => _openVideo(video),
                    );
                  },
                ),
              ),
            ),
          ),
        ],
        if (shelf.isNotEmpty) ...[
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.only(
                top: AppSpacing.xl,
                bottom: AppSpacing.md,
              ),
              child: ContentSectionHeader(
                title: 'youtube.tabRecommended'.tr(),
                actionLabel: 'common.seeAll'.tr(),
                onAction: () => _tabController.animateTo(1),
              ),
            ),
          ),
          SliverToBoxAdapter(
            child: SizedBox(
              height: YouTubeShelfCard.rowHeight(context),
              child: HorizontalShelf(
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 20),
                  itemCount: shelf.length,
                  separatorBuilder: (_, _) =>
                      const SizedBox(width: AppSpacing.lg),
                  itemBuilder: (context, i) => YouTubeShelfCard(
                    video: shelf[i],
                    onTap: () => _openVideo(shelf[i], recommended: true),
                  ),
                ),
              ),
            ),
          ),
        ],
        const SliverToBoxAdapter(child: SizedBox(height: 40)),
      ],
    );
  }

  // ──────────────────────────────────────
  //  Video rows (search, recommended, saved, history)
  // ──────────────────────────────────────

  Widget _videoTile(
    YouTubeProvider provider,
    YouTubeVideo video, {
    bool recommended = false,
  }) {
    final saved = provider.isVideoSaved(video.videoId);
    return YouTubeVideoTile(
      video: video,
      isSaved: saved,
      saveLabel: saved
          ? 'youtube.removedFromSaved'.tr()
          : 'youtube.saveVideo'.tr(),
      openLabel: 'youtube.openOnYoutube'.tr(),
      onTap: () => _openVideo(video, recommended: recommended),
      onToggleSave: () => saved
          ? provider.unsaveVideo(video.videoId)
          : provider.saveVideo(video),
      onOpenExternal: () => _shareVideo(video),
    );
  }

  Widget _videoList(YouTubeProvider provider, List<YouTubeVideo> videos) {
    return ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(20, AppSpacing.lg, 20, AppSpacing.xxl),
      itemCount: videos.length,
      separatorBuilder: (_, _) => const SizedBox(height: AppSpacing.md),
      itemBuilder: (context, i) => _videoTile(
        provider,
        videos[i],
        recommended: identical(videos, provider.recommendedVideos),
      ),
    );
  }

  Widget _buildSearchResults(YouTubeProvider provider) {
    if (provider.isLoading ||
        (provider.isSearching && provider.searchResults.isEmpty)) {
      return const Center(child: LottieLoadingWidget.medium());
    }

    if (provider.searchResults.isEmpty) {
      return EmptyStateWidget(
        icon: PhosphorIconsBold.magnifyingGlass,
        iconSize: 48,
        title: provider.error != null
            ? _localizedApiError(provider.error!)
            : 'youtube.noVideos'.tr(),
        actionLabel: 'common.retry'.tr(),
        onAction: provider.retryResults,
      );
    }

    return CustomScrollView(
      controller: _scrollController,
      slivers: [
        if (provider.activeChannelName.isNotEmpty)
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(
                20,
                AppSpacing.xs,
                AppSpacing.sm,
                0,
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      provider.activeChannelName,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.sectionTitle?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  TextButton.icon(
                    onPressed: () {
                      _searchController.clear();
                      context.read<YouTubeProvider>().clearSearch();
                      setState(() {});
                    },
                    icon: const Icon(PhosphorIconsBold.arrowLeft, size: 16),
                    label: Text('common.back'.tr()),
                    style: TextButton.styleFrom(
                      minimumSize: const Size(44, 44),
                    ),
                  ),
                ],
              ),
            ),
          ),
        if (provider.isCachedBrowse)
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(20, AppSpacing.sm, 20, 0),
              child: Text(
                'youtube.cachedVideos'.tr(),
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          ),
        SliverPadding(
          padding: const EdgeInsets.fromLTRB(
            20,
            AppSpacing.md,
            20,
            AppSpacing.lg,
          ),
          sliver: SliverList.separated(
            itemCount: provider.searchResults.length + 1,
            separatorBuilder: (_, _) => const SizedBox(height: AppSpacing.md),
            itemBuilder: (context, i) {
              if (i >= provider.searchResults.length) {
                return provider.isSearching
                    ? const Padding(
                        padding: EdgeInsets.all(AppSpacing.lg),
                        child: Center(child: LottieLoadingWidget.medium()),
                      )
                    : provider.error != null
                    ? TextButton(
                        onPressed: () => provider.error!.contains('409')
                            ? provider.retryResults()
                            : provider.loadMoreResults(),
                        child: Text('common.retry'.tr()),
                      )
                    : const SizedBox.shrink();
              }
              return _videoTile(provider, provider.searchResults[i]);
            },
          ),
        ),
      ],
    );
  }

  Widget _buildRecommendationsTab(YouTubeProvider provider) {
    if (provider.isLoadingRecommendations &&
        provider.recommendedVideos.isEmpty) {
      return const Center(child: LottieLoadingWidget.medium());
    }
    final videos = provider.recommendedVideos;
    return RefreshIndicator(
      onRefresh: _reloadDiscovery,
      child: videos.isEmpty
          ? _scrollableEmpty(
              EmptyStateWidget(
                icon: PhosphorIconsBold.sparkle,
                iconSize: 48,
                title: provider.recommendationError == null
                    ? 'youtube.noRecommendations'.tr()
                    : _localizedApiError(provider.recommendationError!),
                description: provider.recommendationError == null
                    ? 'youtube.noRecommendationsDesc'.tr()
                    : null,
                actionLabel: 'home.reload'.tr(),
                onAction: _reloadDiscovery,
              ),
            )
          : _videoList(provider, videos),
    );
  }

  Widget _buildSavedTab(YouTubeProvider provider) {
    final saved = provider.savedVideos;
    if (saved.isEmpty) {
      return EmptyStateWidget(
        icon: PhosphorIconsBold.bookmarkSimple,
        iconSize: 48,
        title: 'youtube.noSavedVideos'.tr(),
        description: 'youtube.noSavedVideosDesc'.tr(),
      );
    }
    return _videoList(provider, [
      for (final s in saved)
        YouTubeVideo(
          videoId: s.videoId,
          title: s.title,
          description: '',
          channelTitle: s.channelTitle,
          channelId: '',
          publishedAt: '',
          thumbnailUrl: s.thumbnailUrl,
          cefrLevel: s.cefrLevel,
        ),
    ]);
  }

  Widget _buildHistoryTab(YouTubeProvider provider) {
    final history = provider.watchHistory;
    if (history.isEmpty) {
      return EmptyStateWidget(
        icon: PhosphorIconsBold.clockCounterClockwise,
        iconSize: 48,
        title: 'youtube.emptyHistory'.tr(),
        description: 'youtube.emptyHistoryDesc'.tr(),
      );
    }
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(
            20,
            AppSpacing.xs,
            AppSpacing.md,
            0,
          ),
          child: Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              onPressed: () => _showClearHistoryDialog(provider),
              icon: const Icon(PhosphorIconsBold.trash, size: 18),
              label: Text('chat.clearHistory'.tr()),
              style: TextButton.styleFrom(minimumSize: const Size(44, 44)),
            ),
          ),
        ),
        Expanded(child: _videoList(provider, history)),
      ],
    );
  }

  /// Keeps pull-to-refresh working when the tab has nothing to scroll.
  Widget _scrollableEmpty(Widget child) => LayoutBuilder(
    builder: (context, constraints) => SingleChildScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      child: SizedBox(height: constraints.maxHeight, child: child),
    ),
  );

  // ──────────────────────────────────────
  //  Helpers
  // ──────────────────────────────────────

  Future<void> _shareVideo(YouTubeVideo video) async {
    final url = Uri.parse('https://www.youtube.com/watch?v=${video.videoId}');
    if (await canLaunchUrl(url)) {
      await launchUrl(url, mode: LaunchMode.externalApplication);
    }
  }

  String _localizedApiError(String error) {
    if (error.contains('503') || error.contains('unavailable')) {
      return 'youtube.errServiceUnavailable'.tr();
    }
    if (error.contains('429') ||
        error.contains('quota') ||
        error.contains('exhausted')) {
      return 'youtube.errQuotaExceeded'.tr();
    }
    if (error.contains('504') || error.contains('timeout')) {
      return 'youtube.errTimeout'.tr();
    }
    if (error.contains('401') || error.contains('403')) {
      return 'youtube.errForbidden'.tr();
    }
    return 'youtube.errLoadFailed'.tr();
  }

  void _showClearHistoryDialog(YouTubeProvider provider) {
    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('youtube.clearHistoryTitle'.tr()),
        content: Text('youtube.clearHistoryConfirm'.tr()),
        actions: [
          TextButton(
            style: TextButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
            ),
            onPressed: () => Navigator.pop(context),
            child: Text('common.cancel'.tr()),
          ),
          TextButton(
            onPressed: () {
              provider.clearWatchHistory();
              Navigator.pop(context);
            },
            style: TextButton.styleFrom(
              foregroundColor: Theme.of(context).colorScheme.primary,
            ),
            child: Text('common.delete'.tr()),
          ),
        ],
      ),
    );
  }

  void _showGuideDialog() {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    showDialog(
      context: context,
      builder: (context) => Dialog(
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppRadius.xl),
        ),
        backgroundColor: isDark ? AppColors.surfaceDark : AppColors.onGradient,
        child: SingleChildScrollView(
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.xl),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(AppSpacing.sm),
                      decoration: BoxDecoration(
                        color: Theme.of(
                          context,
                        ).colorScheme.primary.withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                      child: Icon(
                        Icons.auto_awesome_rounded,
                        color: Theme.of(context).colorScheme.primary,
                        size: 24,
                      ),
                    ),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Text(
                        'youtube.guideTitle'.tr(),
                        style: Theme.of(context).textTheme.sectionTitle
                            ?.copyWith(
                              fontWeight: FontWeight.w800,
                              color: isDark
                                  ? AppColors.onGradient
                                  : Theme.of(context).colorScheme.onSurface,
                            ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 20),
                Text(
                  'youtube.guideIntro'.tr(),
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: isDark
                        ? Colors.white70
                        : Theme.of(context).colorScheme.onSurfaceVariant,
                    height: 1.5,
                  ),
                ),
                const SizedBox(height: AppSpacing.lg),
                _buildGuideItem(
                  icon: Icons.subtitles_rounded,
                  color: Theme.of(context).colorScheme.primary,
                  title: 'youtube.guideTip1'.tr(),
                  desc: 'youtube.guideTip1Desc'.tr(),
                  isDark: isDark,
                ),
                _buildGuideItem(
                  icon: Icons.bookmark_add_rounded,
                  color: context.status.success,
                  title: 'youtube.guideTip2'.tr(),
                  desc: 'youtube.guideTip2Desc'.tr(),
                  isDark: isDark,
                ),
                _buildGuideItem(
                  icon: Icons.repeat_rounded,
                  color: Colors.purple,
                  title: 'youtube.guideTip3'.tr(),
                  desc: 'youtube.guideTip3Desc'.tr(),
                  isDark: isDark,
                ),
                _buildGuideItem(
                  icon: Icons.history_edu_rounded,
                  color: context.status.warning,
                  title: 'youtube.guideTip4'.tr(),
                  desc: 'youtube.guideTip4Desc'.tr(),
                  isDark: isDark,
                ),
                const SizedBox(height: 20),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: () => Navigator.pop(context),
                    style: FilledButton.styleFrom(
                      backgroundColor: Theme.of(context).colorScheme.primary,
                      foregroundColor: Theme.of(context).colorScheme.onPrimary,
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                      elevation: 0,
                    ),
                    child: Text(
                      'youtube.guideCta'.tr(),
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildGuideItem({
    required IconData icon,
    required Color color,
    required String title,
    required String desc,
    required bool isDark,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.lg),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.all(AppSpacing.sm),
            decoration: BoxDecoration(
              color: color.withValues(alpha: isDark ? 0.15 : 0.08),
              shape: BoxShape.circle,
            ),
            child: Icon(icon, color: color, size: 18),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: isDark
                        ? AppColors.onGradient
                        : Theme.of(context).colorScheme.onSurface,
                  ),
                ),
                const SizedBox(height: 3),
                Text(
                  desc,
                  style: Theme.of(context).textTheme.labelSmall?.copyWith(
                    color: isDark
                        ? Colors.white54
                        : Theme.of(context).colorScheme.onSurfaceVariant,
                    height: 1.4,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
