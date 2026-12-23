(function () {
  // 1.2.103: Instagram sends the browser here after "Allow" (Meta wants one fixed https address).
  // This page only forwards the one-time sign-in code to the SharkyClips app on this computer; the
  // app's port rides in the OAuth state ("<port>.<random>"). Nothing is stored or sent anywhere else.
  var q = new URLSearchParams(window.location.search);
  var state = q.get("state") || "";
  var m = /^(\d{4,5})\.[A-Za-z0-9_-]{8,}$/.exec(state);
  var port = m ? parseInt(m[1], 10) : 0;
  var msg = document.getElementById("msg");
  if (!m || port < 1024 || port > 65535) {
    msg.textContent = "This sign-in link is not complete. Go back to SharkyClips and press Connect again.";
    return;
  }
  var out = new URLSearchParams();
  ["code", "state", "error", "error_reason", "error_description"].forEach(function (k) {
    var v = q.get(k);
    if (v !== null) out.set(k, v.split("#")[0]);
  });
  window.location.replace("http://127.0.0.1:" + port + "/api/platforms/reels/callback?" + out.toString());
})();
