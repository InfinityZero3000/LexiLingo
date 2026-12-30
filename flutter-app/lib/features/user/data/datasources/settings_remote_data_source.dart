import 'package:lexilingo_app/core/network/api_client.dart';
import '../models/settings_model.dart';
import '../../domain/entities/settings.dart';

class SettingsRemoteDataSource {
  final ApiClient apiClient;

  SettingsRemoteDataSource({required this.apiClient});

  Future<SettingsModel> getReminderPreferences(String userId) async {
    final response = await apiClient.get('/users/me/reminder-preferences');
    return SettingsModel.fromJson({...response, 'userId': userId});
  }

  /// Sends only what differs from [previous]. This device's copy of the rest
  /// may be older than the server's: an email unsubscribe link, for one, is
  /// used outside the app.
  Future<void> updateReminderPreferences(
    Settings previous,
    Settings settings,
  ) async {
    final before = _reminderFields(previous);
    final changed = _reminderFields(settings)
      ..removeWhere((field, value) => before[field] == value);
    if (changed.isEmpty) return;
    await apiClient.putEnvelope<Map<String, dynamic>>(
      '/users/me/reminder-preferences',
      body: changed,
      fromJson: (json) => json as Map<String, dynamic>,
    );
  }

  static Map<String, dynamic> _reminderFields(Settings settings) => {
    'enabled': settings.notificationEnabled,
    'push_enabled': settings.pushReminderEnabled,
    'email_enabled': settings.emailReminderEnabled,
    'reminder_time_local': settings.notificationTime,
    'min_due_count': settings.reminderMinDueCount,
    'email_cadence_days': settings.emailCadenceDays,
    'nurture_emails_enabled': settings.nurtureEmailsEnabled,
  };
}
