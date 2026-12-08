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

  // Web Push is enabled by an explicit user action on this device.
  var btn = document.getElementById("push-btn");
  if (!btn) return;
  var off = document.getElementById("push-off");
  var out = document.getElementById("push-status");

  function say(message) { out.textContent = message; }

  function toKey(encoded) {
    var pad = "=".repeat((4 - encoded.length % 4) % 4);
    var raw = atob((encoded + pad).replace(/-/g, "+").replace(/_/g, "/"));
    var bytes = Uint8Array.from(raw, function (character) { return character.charCodeAt(0); });
    if (bytes.length !== 65 || bytes[0] !== 4) throw new Error("Invalid application server key");
    return bytes;
  }

  if (!window.isSecureContext || !("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) {
    btn.hidden = true;
    off.hidden = true;
    say("Web Push is unavailable here. Use a supported browser over HTTPS. On iPhone or iPad, open MediCare+ from your Home Screen.");
    return;
  }

  function post(url, data) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": btn.dataset.csrf },
      body: JSON.stringify(data)
    });
  }

  async function waitForWorker() {
    await navigator.serviceWorker.register(btn.dataset.worker);
    // The ready promise stays pending if an installing worker fails to activate.
    var timeout;
    try {
      return await Promise.race([
        navigator.serviceWorker.ready,
        new Promise(function (_, reject) {
          timeout = setTimeout(function () { reject(new Error("Worker activation timed out")); }, 8000);
        })
      ]);
    } finally {
      clearTimeout(timeout);
    }
  }

  async function run(button, action) {
    btn.disabled = off.disabled = true;
    button.setAttribute("aria-busy", "true");
    try {
      await action();
    } finally {
      btn.disabled = off.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  off.addEventListener("click", function () {
    run(off, async function () {
      try {
        var reg = await navigator.serviceWorker.getRegistration();
        var sub = reg && await reg.pushManager.getSubscription();
        if (!sub) { say("No active subscription on this device."); return; }
        var response = await post(off.dataset.url, {endpoint: sub.endpoint});
        if (!response.ok || response.redirected) throw new Error("Unsubscribe failed");
        await sub.unsubscribe();
        say("Notifications turned off on this device.");
      } catch (_) {
        say("Could not turn off notifications. Reload the page and try again.");
      }
    });
  });

  btn.addEventListener("click", function () {
    run(btn, async function () {
      var key;
      var failure = "The browser did not grant notification permission. Check its notification settings.";
      try {
        try {
          key = toKey(btn.dataset.key);
        } catch (_) {
          say("The server's Web Push public key is invalid. Check VAPID_PUBLIC_KEY in the deployment settings.");
          return;
        }

        if ((await Notification.requestPermission()) !== "granted") {
          say(failure);
          return;
        }

        failure = "The notification service worker could not start. Reload the app from its HTTPS address and try again.";
        var reg = await waitForWorker();
        failure = "The browser could not create a push subscription. On iPhone or iPad, open the Home Screen app and try again.";
        var sub = await reg.pushManager.getSubscription();
        var existingKey = sub && sub.options.applicationServerKey;
        if (existingKey) {
          var previous = new Uint8Array(existingKey);
          if (previous.length !== key.length || !previous.every(function (value, index) { return value === key[index]; })) {
            await sub.unsubscribe();
            sub = null;
          }
        }
        if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key});

        failure = "The server could not save this subscription. Reload the page and try again.";
        var response = await post(btn.dataset.url, sub.toJSON());
        if (response.redirected || response.status === 403) {
          say("Your session could not be verified. Reload the page, sign in again, and retry.");
        } else if (response.status === 400) {
          say("The server rejected this browser's push subscription.");
        } else if (!response.ok || !(await response.json()).ok) {
          say(failure);
        } else {
          say("Notifications are on for this device. Select Send a test to check delivery.");
        }
      } catch (_) {
        say(failure);
      }
    });
  });
})();
