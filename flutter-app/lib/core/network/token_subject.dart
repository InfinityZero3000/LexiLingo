import 'dart:convert';

/// The account an access token belongs to, or null if it cannot be read.
String? tokenSubject(String accessToken) {
  try {
    final payload = jsonDecode(
      utf8.decode(
        base64Url.decode(base64Url.normalize(accessToken.split('.')[1])),
      ),
    );
    return (payload as Map)['sub']?.toString();
  } catch (_) {
    return null;
  }
}
