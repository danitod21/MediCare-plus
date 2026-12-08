self.addEventListener('push', function(e) {
  var d={}; try { d=e.data.json(); } catch (_) {}
  e.waitUntil(self.registration.showNotification(d.title || 'MediCare+', {body:d.body || 'Open MediCare+ to review.', data:{url:d.url || '/notifications/'}}));
});
self.addEventListener('notificationclick', function(e) {
  e.notification.close();
  var target=new URL(e.notification.data.url || '/notifications/', self.location.origin);
  if(target.origin!==self.location.origin) target=new URL('/notifications/',self.location.origin);
  e.waitUntil(clients.openWindow(target.href));
});
