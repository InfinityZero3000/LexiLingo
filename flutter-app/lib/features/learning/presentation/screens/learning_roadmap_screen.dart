import 'package:lexilingo_app/core/navigation/deferred_screens.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import '../widgets/learning_motion.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/unit_milestone.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_section.dart';
import 'dart:math';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/l10n/locale_keys.g.dart';
import 'package:lexilingo_app/core/navigation/reload_on_return.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/features/learning/presentation/painters/roadmap_path_painter.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/roadmap_header_widget.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/utils/hex_color.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

// ─────────────────────────────────────────────────────────────
// Layout constants
// ─────────────────────────────────────────────────────────────
const double _kNodeDiameter = 84.0;
const double _kNodeRadius = _kNodeDiameter / 2;
const double _kRowH = 136.0; // vertical space per lesson node
const double _kBannerH = 92.0; // height of unit chapter banner
const double _kBannerTopMargin = 28.0; // gap above each banner
const double _kTopPad = 12.0;
const double _kBotPad = 120.0;
const double _kLabelW = 144.0;
const double _kEdgeMargin = 8.0;

/// The art is a 2:3 portrait and the zigzag swings across 72% of the width,
/// so past a phone-sized column the nodes drift off the art. 520 keeps a
/// ~375px phone unchanged and ~380px of swing on wider screens.
const double kRoadmapColumnMaxWidth = 520.0;

const String _kBgPortrait = 'assets/background-roadmap/background-roadmap.webp';
const String _kBgLandscape =
    'assets/background-roadmap/background-roadmap-2.webp';

/// Sine-wave x positions (normalized 0..1).
/// 8-step cycle gives a smooth winding road from edge to edge.
const List<double> _kXCycle = [0.14, 0.32, 0.50, 0.68, 0.86, 0.68, 0.50, 0.32];

// ─────────────────────────────────────────────────────────────
// Internal layout data holders
// ─────────────────────────────────────────────────────────────
class _NodeLayout {
  final Offset center;
  final LessonProgress lesson;
  final UnitRoadmap unit;
  final int globalIndex;

  _NodeLayout({
    required this.center,
    required this.lesson,
    required this.unit,
    required this.globalIndex,
  });

  Color get baseColor => _parseHex(unit.backgroundColor);

  Color get nodeColor {
    if (lesson.isLocked) return AppColors.grey400;
    if (lesson.isCompleted) return AppColors.greenSuccessBright;
    if (globalIndex <= 3) {
      return AppColors.roadmapEarlyStepDarkPalette[globalIndex - 1];
    }
    if (lesson.isCurrent) {
      return _ensureRoadmapContrast(_mixWithWhite(baseColor, 0.40));
    }
    return _ensureRoadmapContrast(
      _mixWithWhite(baseColor, 0.30),
    ).withValues(alpha: 0.92);
  }

  Color get pathColor {
    if (lesson.isCompleted) return AppColors.greenSuccessBright;
    return _ensureRoadmapContrast(baseColor);
  }

  /// Solid flat line for ground already covered, dashed for the road ahead.
  bool get pathSolid => lesson.isCompleted;
}

class _BannerLayout {
  final double top;
  final UnitRoadmap unit;
  final double? rewardTop;
  _BannerLayout({required this.top, required this.unit, this.rewardTop});
}

// ─────────────────────────────────────────────────────────────
// Main screen
// ─────────────────────────────────────────────────────────────

/// Zigzag (Duolingo-style) learning roadmap screen.
///
/// Lessons are positioned along a winding bezier path.
/// Each unit has a full-width chapter banner.
/// Tapping a node opens a bottom sheet with lesson details and a CTA.
class LearningRoadmapScreen extends StatefulWidget {
  final String courseId;
  final String courseTitle;

  const LearningRoadmapScreen({
    super.key,
    required this.courseId,
    required this.courseTitle,
  });

  @override
  State<LearningRoadmapScreen> createState() => _LearningRoadmapScreenState();
}

class _LearningRoadmapScreenState extends State<LearningRoadmapScreen>
    with ReloadOnReturn {
  @override
  void reload() {
    context.read<LearningProvider>().loadRoadmap(
      widget.courseId,
      refresh: true,
    );
    context.read<CourseProvider>().loadCourseDetail(widget.courseId);
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        LearningCue.warm(context, [
          LearningCue.correct,
          LearningCue.unlock,
          LearningCue.unit,
        ]);
        context.read<LearningProvider>().loadRoadmap(widget.courseId);
      }
    });
  }

  // ── Layout computation ─────────────────────────────────────

  // ── Build ──────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      // The art fills the whole window (cover, never fitHeight: that leaves bars
      // on the side the picture does not span). Wide windows get the landscape
      // picture, phones and tall windows the portrait one; the road stays a
      // phone-width column on top of it.
      body: LayoutBuilder(
        builder: (context, box) => DecoratedBox(
          decoration: BoxDecoration(
            image: DecorationImage(
              image: AssetImage(
                box.maxWidth > box.maxHeight ? _kBgLandscape : _kBgPortrait,
              ),
              fit: BoxFit.cover,
              alignment: Alignment.center,
            ),
          ),
          child: Center(
            child: ConstrainedBox(
              key: const Key('roadmapColumn'),
              constraints: const BoxConstraints(
                maxWidth: kRoadmapColumnMaxWidth,
              ),
              child: Consumer<LearningProvider>(
                builder: (context, provider, _) {
                  if (provider.isLoadingRoadmap) {
                    return LoadingScreen(
                      message: 'learning.loadingRoadmap'.tr(),
                    );
                  }
                  if (provider.roadmapError != null) {
                    return _ErrorView(
                      error: provider.roadmapError!,
                      onRetry: () => provider.loadRoadmap(widget.courseId),
                    );
                  }
                  final roadmap = provider.courseRoadmap;
                  if (roadmap == null ||
                      roadmap.courseId != widget.courseId ||
                      roadmap.units.isEmpty) {
                    return const _EmptyView();
                  }
                  return _ZigzagRoadmap(
                    key: ValueKey((widget.courseId, provider.resetEpoch)),
                    roadmap: roadmap,
                    courseId: widget.courseId,
                  );
                },
              ),
            ),
          ),
        ),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────
// Zigzag roadmap body
// ─────────────────────────────────────────────────────────────

class _ZigzagRoadmap extends StatefulWidget {
  final CourseRoadmap roadmap;
  final String courseId;

  const _ZigzagRoadmap({
    super.key,
    required this.roadmap,
    required this.courseId,
  });

  @override
  State<_ZigzagRoadmap> createState() => _ZigzagRoadmapState();
}

class _ZigzagRoadmapState extends State<_ZigzagRoadmap> {
  CourseRoadmap get roadmap => widget.roadmap;
  String get courseId => widget.courseId;
  ({int from, int to})? _change;
  String? _unit;
  Object? _event;
  Size? _window;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final size = MediaQuery.sizeOf(context);
    if (_window != size ||
        FxPolicy.reduced(context) ||
        ModalRoute.isCurrentOf(context) == false) {
      _change = null;
      _unit = null;
    }
    _window = size;
  }

  @override
  void didUpdateWidget(_ZigzagRoadmap oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (identical(oldWidget.roadmap, roadmap)) return;
    _change = null;
    _unit = null;
    if (FxPolicy.reduced(context) ||
        FxPolicy.isLite ||
        ModalRoute.isCurrentOf(context) == false) {
      return;
    }
    _event = Object();
    _change = roadmapChange(oldWidget.roadmap, roadmap);
    final fresh = roadmap.units
        .where(
          (u) =>
              u.completedLessons == u.totalLessons &&
              oldWidget.roadmap.units.any(
                (v) =>
                    v.unitId == u.unitId && v.completedLessons < v.totalLessons,
              ),
        )
        .toList();
    if (fresh.length == 1 &&
        roadmap.completedLessons == oldWidget.roadmap.completedLessons + 1) {
      final previous = oldWidget.roadmap.units.firstWhere(
        (v) => v.unitId == fresh.single.unitId,
      );
      final last = previous.lessons.where((l) => !l.isCompleted).firstOrNull;
      if (last != null &&
          newlyFinishedUnit(
            oldWidget.roadmap,
            roadmap,
            courseId,
            last.lessonId,
          )) {
        _unit = previous.unitId;
        _change = null;
      }
    }
  }

  ({List<_NodeLayout> nodes, List<_BannerLayout> banners, double height})
  _buildLayouts(double width, double milestoneHeight) {
    final nodes = <_NodeLayout>[];
    final banners = <_BannerLayout>[];
    double y = _kTopPad;
    int gi = 0;

    for (final unit in roadmap.units) {
      // Banner
      y += _kBannerTopMargin;
      final top = y;
      y += _kBannerH + 48.0;

      // Nodes
      for (final lesson in unit.lessons) {
        final xNorm = _kXCycle[gi % _kXCycle.length];
        final cx = (xNorm * width).clamp(
          _kNodeRadius + _kEdgeMargin,
          width - _kNodeRadius - _kEdgeMargin,
        );
        final cy = y + _kNodeRadius;
        nodes.add(
          _NodeLayout(
            center: Offset(cx, cy),
            lesson: lesson,
            unit: unit,
            globalIndex: gi + 1,
          ),
        );
        y += _kRowH;
        gi++;
      }
      final hasReward = (unit.rewardGems ?? 0) > 0;
      banners.add(
        _BannerLayout(top: top, unit: unit, rewardTop: hasReward ? y : null),
      );
      if (hasReward) y += milestoneHeight;
    }

    return (nodes: nodes, banners: banners, height: y + _kBotPad);
  }

  @override
  Widget build(BuildContext context) {
    return CustomScrollView(
      slivers: [
        SliverToBoxAdapter(
          child: RoadmapHeaderWidget(
            roadmap: roadmap,
            onBack: () => Navigator.pop(context),
          ),
        ),
        SliverToBoxAdapter(
          child: RecommendationSection(RecSurface.path, courseId: courseId),
        ),
        SliverToBoxAdapter(
          child: LayoutBuilder(
            builder: (context, constraints) {
              final width = constraints.maxWidth;
              final milestoneHeight = UnitMilestone.extent(context);
              final layouts = _buildLayouts(width, milestoneHeight);

              return SizedBox(
                key: const Key('roadmapZigzag'),
                height: layouts.height,
                child: Stack(
                  clipBehavior: Clip.none,
                  children: [
                    // ── Winding path ──────────────────────────
                    Positioned.fill(
                      child: CustomPaint(
                        painter: RoadmapPathPainter(
                          nodeCenters: layouts.nodes
                              .map((n) => n.center)
                              .toList(),
                          segmentColors: List.generate(
                            layouts.nodes.length,
                            (i) => layouts.nodes[i].pathColor,
                          ),
                          segmentSolid: List.generate(
                            layouts.nodes.length,
                            (i) => layouts.nodes[i].pathSolid,
                          ),
                          nodeRadius: _kNodeRadius,
                        ),
                      ),
                    ),
                    // ── Unit banners ─────────────────────────
                    for (final entry in layouts.banners.asMap().entries)
                      Positioned(
                        top: entry.value.top,
                        left: 0,
                        right: 0,
                        height: _kBannerH,
                        child: _EntranceFade(
                          index: entry.key,
                          child: _UnitBanner(
                            unit: entry.value.unit,
                            reward: _unit == entry.value.unit.unitId
                                ? _event
                                : null,
                          ),
                        ),
                      ),
                    for (final banner in layouts.banners)
                      if (banner.rewardTop != null)
                        Positioned(
                          top: banner.rewardTop,
                          left: AppSpacing.lg,
                          right: AppSpacing.lg,
                          height: milestoneHeight,
                          child: UnitMilestone(
                            unit: banner.unit,
                            level: roadmap.level,
                          ),
                        ),
                    // ── Lesson nodes ─────────────────────────
                    for (final n in layouts.nodes)
                      Positioned(
                        left: n.center.dx - _kNodeRadius,
                        top: n.center.dy - _kNodeRadius,
                        width: _kNodeDiameter,
                        height: _kNodeDiameter,
                        key: ValueKey('roadmapNode-${n.globalIndex}'),
                        child: _EntranceFade(
                          index: n.globalIndex,
                          child: _LessonNode(
                            layout: n,
                            onTap: n.lesson.isLocked
                                ? () => AppNotifier.info(
                                    LocaleKeys.course_lockedHint.tr(),
                                  )
                                : () => Navigator.push(
                                    context,
                                    MaterialPageRoute(
                                      builder: (_) =>
                                          DeferredScreens.learningSession(
                                            lessonId: n.lesson.lessonId,
                                            courseId: courseId,
                                          ),
                                    ),
                                  ),
                          ),
                        ),
                      ),
                    if (_change case final change?)
                      Positioned.fromRect(
                        rect: Rect.fromPoints(
                          layouts.nodes[change.from].center,
                          layouts.nodes[change.to].center,
                        ).inflate(_kNodeRadius),
                        child: _RoadUnlock(
                          key: ObjectKey(_event),
                          start: layouts.nodes[change.from].center,
                          end: layouts.nodes[change.to].center,
                        ),
                      ),
                    // ── Current lesson label bubble ───────────
                    for (final n in layouts.nodes.where(
                      (n) => n.lesson.isCurrent,
                    ))
                      Positioned(
                        key: const Key('roadmapCurrentLabel'),
                        left: (n.center.dx - _kLabelW / 2).clamp(
                          _kEdgeMargin,
                          width - _kLabelW - _kEdgeMargin,
                        ),
                        top: max(0.0, n.center.dy - _kNodeRadius - 48),
                        width: _kLabelW,
                        child: _CurrentLessonLabel(
                          lesson: n.lesson,
                          color: n.baseColor,
                        ),
                      ),
                  ],
                ),
              );
            },
          ),
        ),
      ],
    );
  }
}

// ─────────────────────────────────────────────────────────────
/// Only the changed segment repaints, and only when both nodes are visible.
class _RoadUnlock extends StatefulWidget {
  const _RoadUnlock({super.key, required this.start, required this.end});
  final Offset start, end;
  @override
  State<_RoadUnlock> createState() => _RoadUnlockState();
}

// Trail 200-550 ms, unlock art 550-1150 ms, ring 1150-1400 ms.
const _kUnlockMs = 1400;

class _RoadUnlockState extends State<_RoadUnlock>
    with SingleTickerProviderStateMixin {
  late final _clock = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: _kUnlockMs),
  );
  bool _running = false;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || ModalRoute.isCurrentOf(context) == false) return;
      final box = context.findRenderObject();
      final scroll = Scrollable.maybeOf(context);
      if (box is! RenderBox ||
          !box.hasSize ||
          scroll == null ||
          scroll.position.isScrollingNotifier.value) {
        return;
      }
      final top = box.localToGlobal(Offset.zero).dy;
      final screen = MediaQuery.of(context);
      if (top < screen.padding.top ||
          top + box.size.height > screen.size.height - screen.padding.bottom) {
        return;
      }
      setState(() => _running = true);
      _clock.forward().then((_) {
        if (mounted) setState(() => _running = false);
      });
    });
  }

  @override
  void dispose() {
    _clock.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!_running) return const SizedBox.shrink();
    final origin = Rect.fromPoints(
      widget.start,
      widget.end,
    ).inflate(_kNodeRadius).topLeft;
    final a = widget.start - origin, b = widget.end - origin;
    return IgnorePointer(
      child: RepaintBoundary(
        child: Stack(
          children: [
            Positioned.fill(child: CustomPaint(painter: _Trail(_clock, a, b))),
            Positioned(
              left: a.dx - 30,
              top: a.dy - 30,
              child: CueArt(
                LearningCue.correct,
                _clock.drive(
                  CurveTween(curve: const Interval(0, 450 / _kUnlockMs)),
                ),
                size: 60,
              ),
            ),
            Positioned(
              left: b.dx - 35,
              top: b.dy - 35,
              child: CueArt(
                LearningCue.unlock,
                _clock.drive(
                  CurveTween(
                    curve: const Interval(550 / _kUnlockMs, 1150 / _kUnlockMs),
                  ),
                ),
                size: 70,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Trail extends CustomPainter {
  _Trail(this.clock, this.a, this.b) : super(repaint: clock);
  final Animation<double> clock;
  final Offset a, b;
  @override
  void paint(Canvas canvas, Size size) {
    final ms = clock.value * _kUnlockMs;
    if (ms < 200) return;
    final paint = Paint()
      ..color = AppColors.greenSuccessBright
      ..strokeCap = StrokeCap.round
      ..style = PaintingStyle.stroke
      ..strokeWidth = 6;
    if (ms < 550) {
      final start = a.dy + _kNodeRadius * .85, end = b.dy - _kNodeRadius * .85;
      final d = (end - start) * .45;
      final path = Path()
        ..moveTo(a.dx, start)
        ..cubicTo(a.dx, start + d, b.dx, end - d, b.dx, end);
      final metric = path.computeMetrics().first;
      canvas.drawPath(
        metric.extractPath(0, metric.length * (ms - 200) / 350),
        paint,
      );
    } else if (ms >= 1150) {
      final t = (ms - 1150) / 250;
      canvas.drawCircle(
        b,
        _kNodeRadius - 5 + 5 * sin(pi * t),
        paint..color = paint.color.withValues(alpha: 1 - t),
      );
    }
  }

  @override
  bool shouldRepaint(_Trail old) =>
      old.a != a || old.b != b || old.clock != clock;
}

class _EntranceFade extends StatefulWidget {
  final int index;
  final Widget child;
  const _EntranceFade({required this.index, required this.child});

  @override
  State<_EntranceFade> createState() => _EntranceFadeState();
}

class _EntranceFadeState extends State<_EntranceFade>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  late final Animation<double> _fade;
  late final Animation<Offset> _slide;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 420),
    );
    _fade = CurvedAnimation(parent: _controller, curve: Curves.easeOut);
    _slide = Tween<Offset>(
      begin: const Offset(0, 0.12),
      end: Offset.zero,
    ).animate(CurvedAnimation(parent: _controller, curve: Curves.easeOutCubic));
    final delay = Duration(milliseconds: 35 * widget.index.clamp(0, 12));
    Future.delayed(delay, () {
      if (mounted && !_controller.isCompleted) _controller.forward();
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (FxPolicy.reduced(context) || FxPolicy.isLite) _controller.value = 1;
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return FadeTransition(
      opacity: _fade,
      child: SlideTransition(position: _slide, child: widget.child),
    );
  }
}

// ─────────────────────────────────────────────────────────────
// Lesson node button
// ─────────────────────────────────────────────────────────────

class _LessonNode extends StatefulWidget {
  final _NodeLayout layout;
  final VoidCallback? onTap;
  const _LessonNode({required this.layout, this.onTap});

  @override
  State<_LessonNode> createState() => _LessonNodeState();
}

/// The ping draws the eye to the current lesson a few times, then rests: an
/// endless one repainted the whole roadmap for as long as it stayed open.
const int _kPingCycles = 3;

class _LessonNodeState extends State<_LessonNode>
    with SingleTickerProviderStateMixin {
  // Single forward-looping controller drives both the flat "radar ping"
  // ring and a subtle breathing scale — no blurred glow, flat-minimal only.
  late final AnimationController _pulse;

  @override
  void initState() {
    super.initState();
    _pulse = AnimationController(
      duration: const Duration(milliseconds: 1600),
      vsync: this,
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncPulse();
  }

  @override
  void didUpdateWidget(_LessonNode oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.layout.lesson.isCurrent != widget.layout.lesson.isCurrent) {
      _syncPulse();
    }
  }

  void _syncPulse() {
    if (!widget.layout.lesson.isCurrent ||
        FxPolicy.isLite ||
        MediaQuery.disableAnimationsOf(context)) {
      _pulse.reset();
    } else if (_pulse.value == 0 && !_pulse.isAnimating) {
      _pulse.repeat(count: _kPingCycles);
    }
  }

  @override
  void dispose() {
    _pulse.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final lesson = widget.layout.lesson;
    final color = widget.layout.nodeColor;

    return GestureDetector(
      onTap: widget.onTap,
      child: AnimatedBuilder(
        animation: _pulse,
        builder: (_, __) {
          final t = _pulse.value; // 0..1 loop
          final breathe = lesson.isCurrent ? 1.0 + 0.05 * sin(t * pi) : 1.0;
          return Stack(
            alignment: Alignment.center,
            clipBehavior: Clip.none,
            children: [
              // Flat "radar ping" ring — current lesson only.
              if (lesson.isCurrent)
                Opacity(
                  opacity: (1.0 - t) * 0.5,
                  child: Transform.scale(
                    scale: 1.0 + t * 0.55,
                    child: Container(
                      width: _kNodeDiameter,
                      height: _kNodeDiameter,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: color,
                          width: AppBorderWidth.regular,
                        ),
                      ),
                    ),
                  ),
                ),
              Transform.scale(
                scale: breathe,
                child: Container(
                  width: _kNodeDiameter,
                  height: _kNodeDiameter,
                  decoration: BoxDecoration(
                    gradient: lesson.isLocked
                        ? null
                        : LinearGradient(
                            begin: Alignment.topLeft,
                            end: Alignment.bottomRight,
                            colors: [_mixWithWhite(color, 0.16), color],
                          ),
                    color: lesson.isLocked ? color : null,
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: lesson.isLocked
                          ? AppColors.grey300
                          : Colors.white.withValues(alpha: 0.88),
                      width: 3.5,
                    ),
                    boxShadow: lesson.isLocked
                        ? null
                        : [
                            BoxShadow(
                              color: color.withValues(alpha: 0.35),
                              blurRadius: 10,
                              offset: const Offset(0, 4),
                            ),
                            BoxShadow(
                              color: Colors.black.withValues(alpha: 0.18),
                              blurRadius: 6,
                              offset: const Offset(0, 3),
                            ),
                          ],
                  ),
                  child: Stack(
                    alignment: Alignment.center,
                    children: [
                      // Main icon
                      _nodeIcon(lesson),
                      // Stars badge (top-right)
                      if (lesson.isCompleted && lesson.starsEarned > 0)
                        Positioned(
                          top: 3,
                          right: 3,
                          child: _StarsBadge(stars: lesson.starsEarned),
                        ),
                      // Lesson number badge (bottom-right)
                      Positioned(
                        bottom: 2,
                        right: 2,
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 5,
                            vertical: 1.5,
                          ),
                          decoration: BoxDecoration(
                            color: AppColors.surfaceLight.withValues(
                              alpha: 0.96,
                            ),
                            borderRadius: BorderRadius.circular(AppRadius.sm),
                            border: Border.all(
                              color: Colors.black.withValues(alpha: 0.08),
                            ),
                          ),
                          child: Text(
                            '${lesson.lessonNumber}',
                            style: const TextStyle(
                              color: AppColors.textDark,
                              fontSize: 9.5,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }

  Widget _nodeIcon(LessonProgress lesson) {
    if (lesson.isLocked) {
      return Icon(Icons.lock_rounded, size: 26, color: AppColors.grey500);
    }
    if (lesson.isCompleted) {
      return Icon(Icons.check_rounded, size: 34, color: AppColors.surfaceLight);
    }
    if (lesson.isCurrent) {
      return Icon(
        Icons.play_arrow_rounded,
        size: 36,
        color: AppColors.surfaceLight,
      );
    }
    return Icon(
      _lessonTypeIcon(lesson.title),
      size: 28,
      color: AppColors.surfaceLight,
    );
  }

  IconData _lessonTypeIcon(String title) {
    final t = title.toLowerCase();
    if (t.contains('quiz') || t.contains('test') || t.contains('mock')) {
      return Icons.emoji_events_rounded;
    }
    if (t.contains('listen') || t.contains('audio')) {
      return Icons.headphones_rounded;
    }
    if (t.contains('speak') || t.contains('pronun')) return Icons.mic_rounded;
    if (t.contains('read') || t.contains('passage')) {
      return Icons.menu_book_rounded;
    }
    if (t.contains('writ') || t.contains('essay') || t.contains('task')) {
      return Icons.edit_note_rounded;
    }
    if (t.contains('grammar') || t.contains('tense') || t.contains('verb')) {
      return Icons.auto_stories_rounded;
    }
    if (t.contains('vocab') || t.contains('word')) {
      return Icons.translate_rounded;
    }
    return Icons.school_rounded;
  }
}

// ─────────────────────────────────────────────────────────────
// Stars badge
// ─────────────────────────────────────────────────────────────

class _StarsBadge extends StatelessWidget {
  final int stars;
  const _StarsBadge({required this.stars});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xs,
        vertical: 2,
      ),
      decoration: BoxDecoration(
        color: context.status.warning,
        borderRadius: BorderRadius.circular(AppRadius.sm),
        boxShadow: [
          BoxShadow(color: Colors.black26, blurRadius: 8, offset: Offset(0, 1)),
        ],
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.star_rounded, size: 9, color: context.status.onWarning),
          Text(
            '$stars',
            style: TextStyle(
              fontSize: 9,
              color: context.status.onWarning,
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────
// Current lesson label (speech bubble above active node)
// ─────────────────────────────────────────────────────────────

class _CurrentLessonLabel extends StatelessWidget {
  final LessonProgress lesson;
  final Color color;
  const _CurrentLessonLabel({required this.lesson, required this.color});

  @override
  Widget build(BuildContext context) {
    final onBubble =
        ThemeData.estimateBrightnessForColor(color) == Brightness.light
        ? AppColors.textDark
        : AppColors.surfaceLight;
    return TweenAnimationBuilder<double>(
      duration: FxPolicy.reduced(context)
          ? Duration.zero
          : const Duration(milliseconds: 600),
      tween: Tween(begin: 0.0, end: 1.0),
      curve: Curves.elasticOut,
      builder: (_, v, child) => Transform.scale(scale: v, child: child),
      child: Column(
        children: [
          Container(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: AppSpacing.sm,
            ),
            decoration: BoxDecoration(
              color: color,
              borderRadius: BorderRadius.circular(AppRadius.md),
              border: Border.all(
                color: Colors.white.withValues(alpha: 0.85),
                width: 1.5,
              ),
              boxShadow: [
                BoxShadow(
                  color: color.withValues(alpha: 0.35),
                  blurRadius: 10,
                  offset: const Offset(0, 4),
                ),
              ],
            ),
            child: Text(
              lesson.title,
              textAlign: TextAlign.center,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodySmall!.copyWith(
                color: onBubble,
                fontWeight: FontWeight.w700,
                height: 1.2,
              ),
            ),
          ),
          // Triangle pointer
          ClipPath(
            clipper: _TriangleClipper(),
            child: Container(width: 14, height: 8, color: color),
          ),
        ],
      ),
    );
  }
}

class _TriangleClipper extends CustomClipper<Path> {
  @override
  Path getClip(Size size) => Path()
    ..lineTo(size.width / 2, size.height)
    ..lineTo(size.width, 0)
    ..close();

  @override
  bool shouldReclip(_) => false;
}

// ─────────────────────────────────────────────────────────────
// Unit chapter banner
// ─────────────────────────────────────────────────────────────

class _UnitBanner extends StatelessWidget {
  final UnitRoadmap unit;
  final Object? reward;
  const _UnitBanner({required this.unit, this.reward});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final color = _mixWithWhite(
      _parseHex(unit.backgroundColor),
      isDark ? 0.30 : 0.14,
    );

    return Container(
      margin: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [
            color,
            isDark ? color.withValues(alpha: 0.85) : _mixWithWhite(color, 0.14),
          ],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: AppColors.surfaceLight.withValues(alpha: 0.24),
        ),
        boxShadow: [
          BoxShadow(
            color: color.withValues(alpha: 0.32),
            blurRadius: 14,
            offset: const Offset(0, 6),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppRadius.lg - 1),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
          child: Row(
            children: [
              // Unit number chip
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  color: AppColors.surfaceLight.withValues(alpha: 0.92),
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  boxShadow: [
                    BoxShadow(
                      color: Colors.black.withValues(alpha: 0.12),
                      blurRadius: 4,
                      offset: const Offset(0, 2),
                    ),
                  ],
                ),
                child: Stack(
                  alignment: Alignment.center,
                  children: [
                    FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        '${unit.unitNumber}',
                        style: Theme.of(context).textTheme.titleLarge!.copyWith(
                          fontWeight: FontWeight.w800,
                          color: AppColors.textDark,
                        ),
                      ),
                    ),
                    if (reward != null)
                      InlineCue(
                        LearningCue.unit,
                        key: ObjectKey(reward),
                        size: 44,
                      ),
                  ],
                ),
              ),
              const SizedBox(width: 14),
              // Title & description
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      unit.title,
                      style: Theme.of(context).textTheme.titleSmall!.copyWith(
                        fontWeight: FontWeight.w800,
                        color: AppColors.surfaceLight,
                        height: 1.2,
                      ),
                      maxLines: MediaQuery.textScalerOf(context).scale(14) > 22
                          ? 1
                          : 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                    if (unit.description != null &&
                        MediaQuery.textScalerOf(context).scale(14) <= 16) ...[
                      const SizedBox(height: 2),
                      Text(
                        unit.description!,
                        style: Theme.of(context).textTheme.labelSmall!.copyWith(
                          color: AppColors.surfaceLight.withValues(alpha: 0.85),
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(width: 10),
              // Progress ring
              _UnitProgressRing(unit: unit),
            ],
          ),
        ),
      ),
    );
  }
}

class _UnitProgressRing extends StatelessWidget {
  final UnitRoadmap unit;
  const _UnitProgressRing({required this.unit});

  @override
  Widget build(BuildContext context) {
    final pct = unit.completionPercentage / 100;
    return SizedBox(
      width: 48,
      height: 48,
      child: Stack(
        alignment: Alignment.center,
        children: [
          TweenAnimationBuilder<double>(
            duration: FxPolicy.reduced(context)
                ? Duration.zero
                : const Duration(milliseconds: 900),
            tween: Tween(begin: 0, end: pct),
            curve: Curves.easeOutCubic,
            builder: (_, v, __) => CircularProgressIndicator(
              value: v,
              strokeWidth: 5,
              backgroundColor: AppColors.surfaceLight.withValues(alpha: 0.28),
              valueColor: const AlwaysStoppedAnimation(AppColors.surfaceLight),
              strokeCap: StrokeCap.round,
            ),
          ),
          Text(
            '${unit.completedLessons}/${unit.totalLessons}',
            style: Theme.of(context).textTheme.labelSmall!.copyWith(
              color: AppColors.surfaceLight,
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────
// Error / empty states
// ─────────────────────────────────────────────────────────────

class _ErrorView extends StatelessWidget {
  final String error;
  final VoidCallback onRetry;
  const _ErrorView({required this.error, required this.onRetry});

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const Icon(
              Icons.error_outline_rounded,
              size: 64,
              color: Colors.redAccent,
            ),
            const SizedBox(height: 16),
            Text(
              'learning.failedToLoadRoadmap'.tr(),
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 8),
            Text(
              error,
              textAlign: TextAlign.center,
              style: TextStyle(color: AppColors.grey600),
            ),
            const SizedBox(height: 24),
            ElevatedButton(
              onPressed: onRetry,
              child: Text('common.retry'.tr()),
            ),
            const SizedBox(height: 8),
            // Without the roadmap header there is no other way out of here.
            TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: Text('common.back'.tr()),
            ),
          ],
        ),
      ),
    );
  }
}

class _EmptyView extends StatelessWidget {
  const _EmptyView();

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(Icons.school_outlined, size: 72, color: AppColors.grey400),
          const SizedBox(height: 20),
          Text(
            'learning.noLessons'.tr(),
            style: Theme.of(context).textTheme.titleLarge,
          ),
          const SizedBox(height: 8),
          Text(
            'learning.checkBackLater'.tr(),
            style: TextStyle(color: AppColors.grey500),
          ),
          const SizedBox(height: 24),
          // Without the roadmap header there is no other way out of here.
          FilledButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text('common.back'.tr()),
          ),
        ],
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────

Color _parseHex(String hex) => colorFromHex(hex) ?? AppColors.primary;

Color _mixWithWhite(Color color, double amount) {
  final t = amount.clamp(0.0, 1.0);
  return Color.lerp(color, AppColors.surfaceLight, t) ?? color;
}

Color _ensureRoadmapContrast(Color color) {
  final luminance = color.computeLuminance();
  if (luminance >= 0.34) {
    return color;
  }
  final boosted = Color.lerp(color, AppColors.roadmapNodeFallbackDark, 0.42);
  return boosted ?? color;
}
