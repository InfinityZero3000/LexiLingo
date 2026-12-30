// Registered before Firebase so it runs first: Firebase's own handler opens nothing for a push
// without a link, and never tells the app what was tapped.
self.addEventListener("notificationclick", (event) => {
  const push = event.notification.data?.FCM_MSG;
  if (!push) return;
  event.stopImmediatePropagation();
  event.notification.close();
  event.waitUntil(openPush(push.data ?? {}));
});

async function openPush(data) {
  const tabs = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const app = tabs.find((tab) => !new URL(tab.url).pathname.endsWith(".html"));
  if (app) {
    const focused = await app.focus();
    focused.postMessage({ type: "lexilingo-notification-tap", data });
    return;
  }
  await self.clients.openWindow(`/#${pushRoute(data)}`);
}

function pushRoute({ route, vocabulary_id: word }) {
  if (typeof route !== "string" || !route.startsWith("/")) return "/";
  return route === "/vocabulary/word-of-day" && word
    ? `${route}?vocabulary_id=${encodeURIComponent(word)}`
    : route;
}

importScripts("https://www.gstatic.com/firebasejs/13.1.0/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/13.1.0/firebase-messaging-compat.js");

firebase.initializeApp({
  apiKey: "AIzaSyDxb89kPDmWalE3fx8Jlo45pNYMfpe-Q5I",
  authDomain: "lexilingo-88492.firebaseapp.com",
  projectId: "lexilingo-88492",
  storageBucket: "lexilingo-88492.firebasestorage.app",
  messagingSenderId: "432329288238",
  appId: "1:432329288238:web:f34e2fdf685d5b8a718dbf",
});

// Shows every push that carries a `notification` block, which all of ours do. Showing one here
// as well would display it twice.
firebase.messaging();
