const SHELL_CACHE = "cc-shell-v5";
const SHELL_FILES = [
  "./",
  "./static/app.js",
  "./static/styles.css",
  "./manifest.webmanifest",
  "./static/icons/icon-192.png",
  "./static/icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_FILES)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => /^cc-shell-v\d+$/.test(k) && k !== SHELL_CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || !SHELL_FILES.some(path =>
    new URL(path, self.registration.scope).href === url.href)) return;
  event.respondWith(caches.open(SHELL_CACHE).then(async cache =>
    (await cache.match(req)) || fetch(req)));
});

async function appWindows() {
  const windows = await self.clients.matchAll({type: "window", includeUncontrolled: true});
  return windows.filter(client => client.url.startsWith(self.registration.scope));
}

self.addEventListener("push", (event) => {
  let data = { title: "Command Center", body: "", url: "./#now", tag: "cc" };
  try {
    if (event.data) data = Object.assign(data, event.data.json());
  } catch (err) {
    if (event.data) data.body = event.data.text();
  }
  event.waitUntil(
    appWindows().then(windows => {
      const active = windows.find(client => client.focused && client.visibilityState === "visible");
      if (active) active.postMessage({type: "refresh-events"});
      return self.registration.showNotification(data.title || "Command Center", {
        body: data.body || "",
        icon: "./static/icons/icon-192.png",
        badge: "./static/icons/icon-192.png",
        tag: data.tag || "cc",
        silent: !!active,
        renotify: !active,
        data: { url: data.url || "./#now" },
      });
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "./#now";
  event.waitUntil(
    appWindows().then((list) => {
      for (const client of list) {
        if ("focus" in client) {
          if (client.postMessage) client.postMessage({ type: "navigate", url: target });
          return client.focus();
        }
      }
      return self.clients.openWindow(target);
    })
  );
});
