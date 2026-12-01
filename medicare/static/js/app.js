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
  var off = document.getElementById("push-off");
  if (off) off.addEventListener("click", async function () {
    try {
      var reg = await navigator.serviceWorker.getRegistration("/");
      var sub = reg && await reg.pushManager.getSubscription();
      if (!sub) { say("No active subscription on this device."); return; }
      var result = await fetch(off.dataset.url, {method:"POST", headers:{"Content-Type":"application/json","X-CSRFToken":btn.dataset.csrf}, body:JSON.stringify({endpoint:sub.endpoint})});
      if (!result.ok) throw Error("unsubscribe");
      await sub.unsubscribe(); say("Notifications turned off on this device.");
    } catch(e) { say("Could not turn off notifications. Please try again."); }
  });
  btn.addEventListener("click", async function () {
    try {
      if ((await Notification.requestPermission()) !== "granted") {
        say("Notifications are blocked. Allow them in your browser settings, then try again.");
        return;
      }
      var reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      var key = toKey(btn.dataset.key);
      var sub = await reg.pushManager.getSubscription();
      if (sub && sub.options.applicationServerKey && String(new Uint8Array(sub.options.applicationServerKey)) !== String(key)) {
        await sub.unsubscribe(); sub = null;
      }
      if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:key});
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
