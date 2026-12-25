/// Keeps the server's learner zone (`users.timezone`) in step with the device.
///
/// The learner's day (streak, daily quests, daily reward) follows that zone on
/// the server. Sent with `PUT /users/me` on sign-in and on app resume when the
/// device zone differs; the server places the change so no day runs backwards
/// and refuses a second one within 72 h (`timezone_change_available_at`), so a
/// refused zone is not sent again before then.
class LearnerTimezoneSync {
  LearnerTimezoneSync({
    required Future<String?> Function() deviceZone,
    required Future<void> Function(String zone) send,
    DateTime Function()? clock,
  }) : _deviceZone = deviceZone,
       _send = send,
       _clock = clock ?? DateTime.now;

  final Future<String?> Function() _deviceZone;
  final Future<void> Function(String zone) _send;
  final DateTime Function() _clock;

  String? _sentFor;

  /// Sends the device zone if it differs from [serverZone]; true when sent.
  Future<bool> sync({
    required String userId,
    required String? serverZone,
    DateTime? changeAvailableAt,
  }) async {
    if (changeAvailableAt != null && _clock().isBefore(changeAvailableAt)) {
      return false;
    }
    final String? zone;
    try {
      zone = await _deviceZone();
    } catch (_) {
      return false;
    }
    if (zone == null || zone.isEmpty || zone == serverZone) return false;
    final key = '$userId:$zone';
    // One attempt per account and zone per app run; a failure is retried on the next run.
    if (_sentFor == key) return false;
    _sentFor = key;
    try {
      await _send(zone);
      return true;
    } catch (_) {
      return false;
    }
  }

  void reset() => _sentFor = null;
}
