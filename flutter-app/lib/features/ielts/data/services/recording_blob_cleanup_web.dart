import 'package:web/web.dart' as web;

void releaseRecordedBlob(String url) {
  if (url.startsWith('blob:')) web.URL.revokeObjectURL(url);
}
