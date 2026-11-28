self.addEventListener("push", function (e) {
  var d = {};
  try { d = e.data.json(); } catch (_) {}
  e.waitUntil(self.registration.showNotification(d.title || "MediCare+", {
    body: d.body || "", data: { url: d.url || "/dashboard/" }, requireInteraction: true
  }));
});
self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  e.waitUntil(clients.openWindow(e.notification.data.url));
});
