import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/relative_time.dart';

/// Whole hours (rounded up) until [endsAt]; null once it has passed.
int? hoursUntil(DateTime endsAt, DateTime now) {
  final remaining = endsAt.difference(now);
  if (remaining <= Duration.zero) return null;
  return (remaining.inMinutes + 59) ~/ 60;
}

/// "5 hours left" until the learner's day ends, as the server reported it.
///
/// The device clock's midnight is not the learner's day: the server's
/// `day_ends_at` follows the learner's own zone and any pending zone change.
class DayResetCountdown extends StatelessWidget {
  const DayResetCountdown({
    super.key,
    required this.endsAt,
    this.now,
    this.style,
  });

  final DateTime? endsAt;
  final DateTime Function()? now;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final end = endsAt;
    final hours = end == null ? null : hoursUntil(end, (now ?? DateTime.now)());
    if (hours == null) return const SizedBox.shrink();
    return Text(
      timeLeft(hours),
      style: style ?? Theme.of(context).textTheme.bodySmall,
    );
  }
}
