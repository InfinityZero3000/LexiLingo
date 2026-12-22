/// Backend-generated exercise and game audio is fetched with the learner's
/// session because the text is the answer and never reaches the app.
bool isServerAudioPath(String url) =>
    url.startsWith('/learning/') || url.startsWith('/games/');
