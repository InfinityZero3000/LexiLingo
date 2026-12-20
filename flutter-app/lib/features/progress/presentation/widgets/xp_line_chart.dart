import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/progress/domain/entities/weekly_progress_entity.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

String _weekday(BuildContext context, DailyProgressEntity day) {
  final language = Localizations.localeOf(context).languageCode;
  if (language == 'vi') {
    return day.date.weekday == DateTime.sunday
        ? 'CN'
        : 'T${day.date.weekday + 1}';
  }
  return DateFormat.E(language == 'en' ? 'en_US' : language).format(day.date);
}

/// 7-day XP trend line chart using fl_chart.
class XpLineChart extends StatelessWidget {
  final WeeklyProgressEntity weeklyProgress;

  const XpLineChart({super.key, required this.weeklyProgress});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final days = weeklyProgress.weekProgress;

    if (days.isEmpty || weeklyProgress.totalXP == 0) {
      return _EmptyChart(isDark: isDark);
    }

    final primary = AppColorRoles.primary(isDark);
    final maxXP = weeklyProgress.maxDailyXP.toDouble();

    final spots = days.asMap().entries.map((e) {
      return FlSpot(e.key.toDouble(), e.value.xpEarned.toDouble());
    }).toList();

    final maxY = (maxXP * 1.2).ceilToDouble();

    return SizedBox(
      height: 180,
      child: LineChart(
        LineChartData(
          // Zero-XP days would sit on the bottom edge and have their dot and
          // stroke clipped, so the axis starts a little below zero. No axis
          // labels are drawn, so the negative range is never shown.
          minY: -maxY * 0.06,
          maxY: maxY,
          // Half a day of room each side keeps the first and last label and
          // dot inside the plot.
          minX: -0.5,
          maxX: days.length - 0.5,
          clipData: const FlClipData.all(),
          gridData: FlGridData(
            show: true,
            drawVerticalLine: false,
            horizontalInterval: (maxXP / 4).ceilToDouble().clamp(
              1,
              double.infinity,
            ),
            getDrawingHorizontalLine: (_) => FlLine(
              color: isDark
                  ? AppColors.onGradient.withValues(alpha: 0.07)
                  : Theme.of(
                      context,
                    ).colorScheme.shadow.withValues(alpha: 0.06),

              strokeWidth: 1,
            ),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            leftTitles: const AxisTitles(
              sideTitles: SideTitles(showTitles: false),
            ),
            rightTitles: const AxisTitles(
              sideTitles: SideTitles(showTitles: false),
            ),
            topTitles: const AxisTitles(
              sideTitles: SideTitles(showTitles: false),
            ),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                interval: 1,
                getTitlesWidget: (value, meta) {
                  final i = value.toInt();
                  if (value != i.toDouble() || i < 0 || i >= days.length) {
                    return const SizedBox.shrink();
                  }
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: SizedBox(
                      width: 34,
                      height: 18,
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          _weekday(context, days[i]),
                          style: Theme.of(context).textTheme.labelSmall
                              ?.copyWith(
                                color: days[i].isToday
                                    ? primary
                                    : AppColorRoles.textMuted(isDark),
                                fontWeight: days[i].isToday
                                    ? FontWeight.w700
                                    : FontWeight.normal,
                              ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
          ),
          lineTouchData: LineTouchData(
            touchTooltipData: LineTouchTooltipData(
              getTooltipColor: (_) => Theme.of(context).colorScheme.surface,
              getTooltipItems: (spots) => spots.map((s) {
                return LineTooltipItem(
                  '${s.y.toInt()} XP',
                  TextStyle(
                    color: primary,
                    fontWeight: FontWeight.w700,
                    fontSize: 12,
                  ),
                );
              }).toList(),
            ),
          ),
          lineBarsData: [
            LineChartBarData(
              spots: spots,
              isCurved: true,
              curveSmoothness: 0.35,
              preventCurveOverShooting: true,
              color: primary,
              barWidth: 2.5,
              dotData: FlDotData(
                show: true,
                getDotPainter: (spot, percent, bar, index) {
                  final isToday = days[index].isToday;
                  return FlDotCirclePainter(
                    radius: isToday ? 5 : 3,
                    color: isToday ? primary : AppColors.surfaceLight,
                    strokeWidth: 2,
                    strokeColor: primary,
                  );
                },
              ),
              belowBarData: BarAreaData(
                show: true,
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    primary.withValues(alpha: 0.22),
                    primary.withValues(alpha: 0.0),
                  ],
                ),
              ),
            ),
          ],
        ),
        duration: const Duration(milliseconds: 400),
      ),
    );
  }
}

/// 7-day lessons completed bar chart.
class LessonsBarChart extends StatelessWidget {
  final WeeklyProgressEntity weeklyProgress;

  const LessonsBarChart({super.key, required this.weeklyProgress});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final days = weeklyProgress.weekProgress;

    if (days.isEmpty || weeklyProgress.totalLessons == 0) {
      return _EmptyChart(isDark: isDark);
    }

    final primary = AppColorRoles.primary(isDark);
    final maxLessons = days
        .map((d) => d.lessonsCompleted)
        .reduce((a, b) => a > b ? a : b);

    return SizedBox(
      height: 180,
      child: BarChart(
        BarChartData(
          alignment: BarChartAlignment.spaceAround,
          minY: 0,
          maxY: (maxLessons + 2).toDouble(),
          gridData: FlGridData(
            show: true,
            drawVerticalLine: false,
            horizontalInterval: 1,
            getDrawingHorizontalLine: (_) => FlLine(
              color: isDark
                  ? AppColors.onGradient.withValues(alpha: 0.07)
                  : Theme.of(
                      context,
                    ).colorScheme.shadow.withValues(alpha: 0.06),

              strokeWidth: 1,
            ),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            leftTitles: const AxisTitles(
              sideTitles: SideTitles(showTitles: false),
            ),
            rightTitles: const AxisTitles(
              sideTitles: SideTitles(showTitles: false),
            ),
            topTitles: const AxisTitles(
              sideTitles: SideTitles(showTitles: false),
            ),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                interval: 1,
                getTitlesWidget: (value, meta) {
                  final i = value.toInt();
                  if (value != i.toDouble() || i < 0 || i >= days.length) {
                    return const SizedBox.shrink();
                  }
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: SizedBox(
                      width: 34,
                      height: 18,
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          _weekday(context, days[i]),
                          style: Theme.of(context).textTheme.labelSmall
                              ?.copyWith(
                                color: days[i].isToday
                                    ? primary
                                    : AppColorRoles.textMuted(isDark),
                                fontWeight: days[i].isToday
                                    ? FontWeight.w700
                                    : FontWeight.normal,
                              ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
          ),
          barTouchData: BarTouchData(
            touchTooltipData: BarTouchTooltipData(
              getTooltipColor: (_) => Theme.of(context).colorScheme.surface,
              getTooltipItem: (group, groupIndex, rod, rodIndex) {
                final count = rod.toY.toInt();
                return BarTooltipItem(
                  'progress.lessonsCount'.tr(namedArgs: {'count': '$count'}),
                  TextStyle(
                    color: primary,
                    fontWeight: FontWeight.w700,
                    fontSize: 12,
                  ),
                );
              },
            ),
          ),
          barGroups: days.asMap().entries.map((e) {
            final isToday = e.value.isToday;
            final count = e.value.lessonsCompleted.toDouble();
            return BarChartGroupData(
              x: e.key,
              barRods: [
                BarChartRodData(
                  toY: count,
                  width: 18,
                  borderRadius: const BorderRadius.vertical(
                    top: Radius.circular(6),
                  ),
                  gradient: LinearGradient(
                    begin: Alignment.bottomCenter,
                    end: Alignment.topCenter,
                    colors: isToday
                        ? AppColorRoles.primaryGradient(isDark)
                        : [
                            primary.withValues(alpha: 0.35),
                            primary.withValues(alpha: 0.55),
                          ],
                  ),
                ),
              ],
            );
          }).toList(),
        ),
        duration: const Duration(milliseconds: 400),
      ),
    );
  }
}

/// 7-day activity heatmap row.
class WeekActivityHeatmap extends StatelessWidget {
  final WeeklyProgressEntity weeklyProgress;

  const WeekActivityHeatmap({super.key, required this.weeklyProgress});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final days = weeklyProgress.weekProgress;
    final primary = AppColorRoles.primary(isDark);

    final peak = weeklyProgress.maxDailyXP;
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: days.map((day) {
        final intensity = peak > 0 ? day.xpEarned / peak : 0.0;
        // The weekly endpoint counts active days by positive XP.
        final hasActivity = day.xpEarned > 0;

        return Expanded(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 3),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    '${day.xpEarned}',
                    style: Theme.of(context).textTheme.labelLarge,
                  ),
                ),
                const SizedBox(height: 6),
                Tooltip(
                  message:
                      '${MaterialLocalizations.of(context).formatShortDate(day.date)} · ${day.xpEarned} XP',
                  child: AnimatedContainer(
                    width: double.infinity,
                    duration: MediaQuery.disableAnimationsOf(context)
                        ? Duration.zero
                        : const Duration(milliseconds: 220),
                    height: 54,
                    decoration: BoxDecoration(
                      color: hasActivity
                          ? primary.withValues(
                              alpha: (0.2 + intensity * 0.7).clamp(0.2, 0.9),
                            )
                          : (isDark
                                ? AppColors.onGradient.withValues(alpha: 0.07)
                                : Theme.of(
                                    context,
                                  ).colorScheme.shadow.withValues(alpha: 0.05)),

                      borderRadius: BorderRadius.circular(AppRadius.sm),
                      border: day.isToday
                          ? Border.all(color: primary, width: 2)
                          : null,
                    ),
                    child: day.goalMet
                        ? Icon(
                            Icons.check_rounded,
                            size: 18,
                            color: intensity > .65
                                ? Theme.of(context).colorScheme.onPrimary
                                : Theme.of(context).colorScheme.onSurface,
                          )
                        : null,
                  ),
                ),
                const SizedBox(height: AppSpacing.xs),
                FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    _weekday(context, day),
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(
                      fontWeight: day.isToday
                          ? FontWeight.w700
                          : FontWeight.normal,
                      color: day.isToday
                          ? primary
                          : AppColorRoles.textMuted(isDark),
                    ),
                  ),
                ),
              ],
            ),
          ),
        );
      }).toList(),
    );
  }
}

class _EmptyChart extends StatelessWidget {
  final bool isDark;
  const _EmptyChart({required this.isDark});

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: 120,
      child: Center(
        child: Text(
          'progress.emptyChart'.tr(),
          style: Theme.of(context).textTheme.bodySmall?.copyWith(
            color: AppColorRoles.textMuted(isDark),
          ),
        ),
      ),
    );
  }
}
