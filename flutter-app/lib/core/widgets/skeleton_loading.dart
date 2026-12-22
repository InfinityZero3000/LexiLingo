import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:shimmer/shimmer.dart';

/// Base shimmer container with consistent styling
class ShimmerContainer extends StatelessWidget {
  final Widget child;
  final Color? baseColor;
  final Color? highlightColor;

  const ShimmerContainer({
    super.key,
    required this.child,
    this.baseColor,
    this.highlightColor,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Shimmer.fromColors(
      baseColor: baseColor ?? scheme.surfaceContainerHighest,
      highlightColor:
          highlightColor ??
          Color.alphaBlend(
            scheme.onSurface.withValues(alpha: 0.06),
            scheme.surfaceContainerHighest,
          ),
      child: child,
    );
  }
}

/// Skeleton box with rounded corners
class SkeletonBox extends StatelessWidget {
  final double? width;
  final double height;
  final double borderRadius;

  const SkeletonBox({
    super.key,
    this.width,
    required this.height,
    this.borderRadius = 8,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(borderRadius),
      ),
    );
  }
}

/// Skeleton for text lines
class SkeletonText extends StatelessWidget {
  final double? width;
  final double height;

  const SkeletonText({super.key, this.width, this.height = 16});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(4),
      ),
    );
  }
}

/// Skeleton for circular avatars
class SkeletonCircle extends StatelessWidget {
  final double size;

  const SkeletonCircle({super.key, required this.size});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        shape: BoxShape.circle,
      ),
    );
  }
}

/// Skeleton card loading for course/lesson items
class SkeletonCard extends StatelessWidget {
  final double? height;
  final EdgeInsets? margin;

  const SkeletonCard({super.key, this.height, this.margin});

  @override
  Widget build(BuildContext context) {
    return ShimmerContainer(
      child: Container(
        height: height ?? 120,
        margin:
            margin ??
            const EdgeInsets.symmetric(horizontal: AppSpacing.lg, vertical: 8),
        padding: EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surface,
          borderRadius: BorderRadius.circular(AppRadius.md),
        ),
        child: Row(
          children: [
            const SkeletonBox(width: 80, height: 80, borderRadius: 12),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  SkeletonText(width: double.infinity, height: 18),
                  const SizedBox(height: 8),
                  SkeletonText(
                    width: MediaQuery.of(context).size.width * 0.4,
                    height: 14,
                  ),
                  const SizedBox(height: 12),
                  SkeletonText(width: 100, height: 12),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Skeleton list for multiple items
class SkeletonList extends StatelessWidget {
  final int itemCount;
  final Widget Function(BuildContext, int)? itemBuilder;
  final ScrollPhysics? physics;
  final EdgeInsets? padding;

  const SkeletonList({
    super.key,
    this.itemCount = 5,
    this.itemBuilder,
    this.physics,
    this.padding,
  });

  @override
  Widget build(BuildContext context) {
    return ListView.builder(
      physics: physics ?? const NeverScrollableScrollPhysics(),
      shrinkWrap: true,
      padding: padding,
      itemCount: itemCount,
      itemBuilder: itemBuilder ?? (_, __) => const SkeletonCard(),
    );
  }
}

/// Skeleton for vocabulary card items
class SkeletonVocabCard extends StatelessWidget {
  const SkeletonVocabCard({super.key});

  @override
  Widget build(BuildContext context) {
    return ShimmerContainer(
      child: Container(
        margin: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: 6,
        ),
        padding: EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surface,
          borderRadius: BorderRadius.circular(AppRadius.md),
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SkeletonText(width: 150, height: 20),
                  const SizedBox(height: 8),
                  SkeletonText(
                    width: MediaQuery.of(context).size.width * 0.5,
                    height: 14,
                  ),
                ],
              ),
            ),
            const SkeletonCircle(size: 40),
          ],
        ),
      ),
    );
  }
}

/// Skeleton for home screen sections
class SkeletonHomeSection extends StatelessWidget {
  const SkeletonHomeSection({super.key});

  @override
  Widget build(BuildContext context) {
    return ShimmerContainer(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Section title
          Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.lg,
              vertical: 12,
            ),
            child: SkeletonText(width: 150, height: 22),
          ),
          // Horizontal cards
          SizedBox(
            height: 160,
            child: ListView.builder(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 12),
              itemCount: 3,
              itemBuilder: (_, __) => Container(
                width: 200,
                margin: EdgeInsets.symmetric(horizontal: 4),
                decoration: BoxDecoration(
                  color: Theme.of(context).colorScheme.surface,
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Skeleton for roadmap/progress items
class SkeletonRoadmapNode extends StatelessWidget {
  const SkeletonRoadmapNode({super.key});

  @override
  Widget build(BuildContext context) {
    return ShimmerContainer(
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.xl,
          vertical: 8,
        ),
        child: Row(
          children: [
            const SkeletonCircle(size: 60),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SkeletonText(width: 180, height: 18),
                  const SizedBox(height: 8),
                  SkeletonText(
                    width: MediaQuery.of(context).size.width * 0.4,
                    height: 14,
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Skeleton for progress stats
class SkeletonProgressStats extends StatelessWidget {
  const SkeletonProgressStats({super.key});

  @override
  Widget build(BuildContext context) {
    return ShimmerContainer(
      child: Container(
        margin: const EdgeInsets.all(16),
        padding: EdgeInsets.all(20),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surface,
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: Column(
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: List.generate(
                3,
                (_) => Column(
                  children: [
                    SkeletonText(width: 60, height: 28),
                    SizedBox(height: 8),
                    SkeletonText(width: 50, height: 14),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            const SkeletonBox(
              width: double.infinity,
              height: 8,
              borderRadius: 4,
            ),
          ],
        ),
      ),
    );
  }
}

/// Placeholder for a [StatCard] while its numbers load.
class StatCardSkeleton extends StatelessWidget {
  const StatCardSkeleton({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return ShimmerContainer(
      child: Container(
        padding: const EdgeInsets.all(AppSpacing.lg),
        decoration: BoxDecoration(
          color: scheme.surface,
          borderRadius: AppRadius.lgAll,
        ),
        child: const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                SkeletonBox(width: 36, height: 36, borderRadius: 10),
                Spacer(),
                SkeletonBox(width: 48, height: 22, borderRadius: 6),
              ],
            ),
            SizedBox(height: AppSpacing.md),
            SkeletonBox(width: 80, height: 10, borderRadius: 4),
            SizedBox(height: AppSpacing.sm),
            SkeletonBox(width: 60, height: 28, borderRadius: 4),
          ],
        ),
      ),
    );
  }
}

/// Placeholder for a titled card holding a chart or list.
class SectionCardSkeleton extends StatelessWidget {
  const SectionCardSkeleton({super.key, this.contentHeight = 120});

  final double contentHeight;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return ShimmerContainer(
      child: Container(
        padding: const EdgeInsets.all(AppSpacing.xl),
        decoration: BoxDecoration(
          color: scheme.surface,
          borderRadius: AppRadius.lgAll,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                SkeletonBox(width: 120, height: 16, borderRadius: 4),
                SkeletonBox(width: 60, height: 24, borderRadius: 12),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            const SkeletonBox(width: 160, height: 12, borderRadius: 4),
            const SizedBox(height: AppSpacing.lg),
            SkeletonBox(height: contentHeight, borderRadius: 8),
          ],
        ),
      ),
    );
  }
}

/// Placeholder for a list row with an avatar, two lines and a trailing pill.
class ListRowSkeleton extends StatelessWidget {
  const ListRowSkeleton({super.key});

  @override
  Widget build(BuildContext context) {
    return const ShimmerContainer(
      child: Padding(
        padding: EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: AppSpacing.md,
        ),
        child: Row(
          children: [
            SkeletonBox(width: 36, height: 36, borderRadius: 18),
            SizedBox(width: AppSpacing.md),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SkeletonBox(width: 120, height: 12, borderRadius: 4),
                  SizedBox(height: 6),
                  SkeletonBox(width: 160, height: 10, borderRadius: 4),
                ],
              ),
            ),
            SizedBox(width: AppSpacing.md),
            SkeletonBox(width: 56, height: 22, borderRadius: 11),
          ],
        ),
      ),
    );
  }
}

/// A shimmering bar as tall as one line of [style], so the text that replaces
/// it does not move anything.
class SkeletonLine extends StatelessWidget {
  const SkeletonLine({super.key, this.width, this.style});

  final double? width;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final style = this.style ?? Theme.of(context).textTheme.bodyMedium;
    final size = MediaQuery.textScalerOf(context).scale(style?.fontSize ?? 14);
    return SizedBox(
      height: size * (style?.height ?? 1.4),
      child: Align(
        alignment: AlignmentDirectional.centerStart,
        widthFactor: 1,
        child: ShimmerContainer(
          child: SkeletonBox(width: width, height: size * 0.8, borderRadius: 6),
        ),
      ),
    );
  }
}

/// The outline of a card that is still loading, around its own placeholders.
class SkeletonPanel extends StatelessWidget {
  const SkeletonPanel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(AppSpacing.lg),
    this.radius = AppRadius.lg,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Material(
      color: scheme.surface,
      shape: RoundedRectangleBorder(
        side: BorderSide(color: scheme.outlineVariant),
        borderRadius: BorderRadius.circular(radius),
      ),
      child: Padding(padding: padding, child: child),
    );
  }
}

/// A leading tile, two lines of text and an optional trailing pill.
class SkeletonRow extends StatelessWidget {
  const SkeletonRow({
    super.key,
    this.leading = 48,
    this.round = false,
    this.lines = 2,
    this.trailing = 0,
  });

  final double leading;
  final bool round;
  final int lines;
  final double trailing;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Row(
      children: [
        ShimmerContainer(
          child: SkeletonBox(
            width: leading,
            height: leading,
            borderRadius: round ? leading / 2 : AppRadius.md,
          ),
        ),
        const SizedBox(width: AppSpacing.md),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              FractionallySizedBox(
                widthFactor: 0.7,
                child: SkeletonLine(style: text.titleSmall),
              ),
              for (var i = 1; i < lines; i++)
                FractionallySizedBox(
                  widthFactor: 0.45,
                  child: SkeletonLine(style: text.bodySmall),
                ),
            ],
          ),
        ),
        if (trailing > 0) ...[
          const SizedBox(width: AppSpacing.md),
          SkeletonLine(width: trailing),
        ],
      ],
    );
  }
}

/// A page of [SkeletonRow] cards, clipped to the space it is given.
class SkeletonRowList extends StatelessWidget {
  const SkeletonRowList({
    super.key,
    this.count = 6,
    this.leading = 48,
    this.lines = 2,
    this.padding = const EdgeInsets.all(AppSpacing.lg),
  });

  final int count;
  final double leading;
  final int lines;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) => ListView.separated(
    physics: const NeverScrollableScrollPhysics(),
    padding: padding,
    itemCount: count,
    separatorBuilder: (_, _) => const SizedBox(height: AppSpacing.md),
    itemBuilder: (_, _) => SkeletonPanel(
      child: SkeletonRow(leading: leading, lines: lines),
    ),
  );
}
