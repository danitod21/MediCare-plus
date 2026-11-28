(function () {
  "use strict";
  // Confirm destructive actions (forms carry data-confirm="message").
  document.addEventListener("submit", function (e) {
    var m = e.target.getAttribute("data-confirm");
    if (m && !window.confirm(m)) e.preventDefault();
  });

  // Close the More menu when tapping elsewhere.
  document.addEventListener("click", function (e) {
    var d = document.querySelector(".more[open]");
    if (d && !d.contains(e.target)) d.removeAttribute("open");
  });

  // Web Push opt-in (Reminders page only).
  var btn = document.getElementById("push-btn");
  if (!btn) return;
  var out = document.getElementById("push-status");
  function say(t) { out.textContent = t; }
  function toKey(s) {
    var pad = "=".repeat((4 - (s.length % 4)) % 4);
    var raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, function (c) { return c.charCodeAt(0); });
  }
  if (!("serviceWorker" in navigator && "PushManager" in window)) {
    btn.hidden = true;
    say("This browser cannot show notifications. Your doses still appear on the Home page.");
    return;
  }
  btn.addEventListener("click", async function () {
    try {
      if ((await Notification.requestPermission()) !== "granted") {
        say("Notifications are blocked. Allow them in your browser settings, then try again.");
        return;
      }
      var reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      var sub = (await reg.pushManager.getSubscription()) ||
        (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toKey(btn.dataset.key) }));
      var r = await fetch(btn.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": btn.dataset.csrf },
        body: JSON.stringify(sub)
      });
      say(r.ok ? "Notifications are on for this device." : "Could not save. Please try again.");
    } catch (err) {
      say("Could not turn on notifications on this device.");
    }
  });
})();
