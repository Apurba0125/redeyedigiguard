/* Staff Live stream page: turn on the camera, send it to the streaming server (WebRTC "WHIP"), reconnect by
   itself, keep the screen awake, show who is watching, and stop for everyone. */
(function () {
  "use strict";
  var app = document.getElementById("live-app");
  if (!app || !window.RedEyeLive) return;
  var cfg = JSON.parse(document.getElementById("live-cfg").textContent);
  var L = window.RedEyeLive;
  function $(id) { return document.getElementById(id); }

  var video = $("live-video"), stage = $("live-stage"), overlay = $("live-overlay"), ovIcon = $("live-ov-icon"),
      ovText = $("live-ov-text"), badge = $("live-badge"), viewersBox = $("live-viewers"), viewersN = $("live-viewers-n"),
      stateBox = $("live-state"), stateText = $("live-state-text"), stateSub = $("live-state-sub"), facts = $("live-facts"),
      btnStart = $("live-start"), btnHere = $("live-here"), btnCheck = $("live-check"), stopForm = $("live-stop-form"),
      selCam = $("live-camera"), selQ = $("live-quality"), chkMic = $("live-mic"), note = $("live-note"),
      settings = $("live-settings");

  var stream = null, pc = null, whipAt = null, sending = false, wantSend = false, retryTimer = null, retryDelay = 2000,
      wake = null, player = null, last = null, busy = false;

  /* this browser was sending this stream: after a reload it carries on by itself */
  var KEY = "rdg-live-sending";
  function remember(on) {
    try { if (on) sessionStorage.setItem(KEY, String(cfg.session)); else sessionStorage.removeItem(KEY); } catch (e) {}
  }
  function wasSending() {
    try { return !!cfg.session && sessionStorage.getItem(KEY) === String(cfg.session); } catch (e) { return false; }
  }

  function show(icon, text) {
    overlay.hidden = !text;
    if (text) { ovIcon.textContent = icon; ovText.textContent = text; }
  }
  function say(text, bad) { note.textContent = text; note.classList.toggle("bad", !!bad); }

  /* ---------------- camera ---------------- */
  function constraints() {
    var hd = selQ.value === "hd";
    var v = {width: {ideal: hd ? 1280 : 854}, height: {ideal: hd ? 720 : 480}, frameRate: {ideal: 20, max: 25}};
    if (selCam.value) v.deviceId = {exact: selCam.value};
    return {video: v, audio: chkMic.checked ? {echoCancellation: true, noiseSuppression: true} : false};
  }
  function openCamera() {
    if (stream) return Promise.resolve(stream);
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return Promise.reject(new Error("This browser cannot use the camera on this page. Use Chrome or Edge (the site must open with https://)."));
    }
    return navigator.mediaDevices.getUserMedia(constraints()).then(function (s) {
      stream = s;
      if (player) { player.stop(true); }
      video.srcObject = s; video.muted = true;
      var p = video.play(); if (p && p.catch) p.catch(function () {});
      listCameras();
      return s;
    }, function (e) {
      var name = e && e.name;
      throw new Error(name === "NotAllowedError" ? "The camera is blocked. Allow the camera for this site (the camera icon in the address bar) and try again." :
        name === "NotFoundError" || name === "OverconstrainedError" ? "No camera found. Plug in a camera, or choose another one." :
        name === "NotReadableError" ? "The camera is busy in another app (Zoom, Teams, Camera…). Close it and try again." :
        "Could not turn on the camera (" + (name || e) + ").");
    });
  }
  function closeCamera() {
    if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
    if (video.srcObject) video.srcObject = null;
  }
  function listCameras() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    navigator.mediaDevices.enumerateDevices().then(function (list) {
      var cams = list.filter(function (d) { return d.kind === "videoinput"; });
      var keep = selCam.value || (stream && stream.getVideoTracks()[0] && stream.getVideoTracks()[0].getSettings().deviceId) || "";
      selCam.innerHTML = "";
      cams.forEach(function (c, i) {
        var o = document.createElement("option");
        o.value = c.deviceId; o.textContent = c.label || ("Camera " + (i + 1));
        if (c.deviceId === keep) o.selected = true;
        selCam.appendChild(o);
      });
      if (!cams.length) { var o = document.createElement("option"); o.value = ""; o.textContent = "No camera found"; selCam.appendChild(o); }
    }).catch(function () {});
  }

  /* ---------------- sending (WHIP) ---------------- */
  function waitIce(conn) {
    return new Promise(function (resolve) {
      if (conn.iceGatheringState === "complete") return resolve();
      var t = setTimeout(resolve, 2500);
      conn.addEventListener("icegatheringstatechange", function () {
        if (conn.iceGatheringState === "complete") { clearTimeout(t); resolve(); }
      });
    });
  }
  function preferH264(tr) {
    /* the web stream for clients needs H.264 */
    if (!tr.setCodecPreferences || !window.RTCRtpSender || !RTCRtpSender.getCapabilities) return;
    var caps = RTCRtpSender.getCapabilities("video");
    if (!caps) return;
    var h264 = caps.codecs.filter(function (c) { return /h264/i.test(c.mimeType); });
    var rest = caps.codecs.filter(function (c) { return !/h264/i.test(c.mimeType); });
    if (h264.length) { try { tr.setCodecPreferences(h264.concat(rest)); } catch (e) {} }
  }
  function capBitrate(conn) {
    conn.getSenders().forEach(function (s) {
      if (!s.track || s.track.kind !== "video") return;
      var p = s.getParameters();
      if (!p.encodings || !p.encodings.length) p.encodings = [{}];
      p.encodings[0].maxBitrate = selQ.value === "hd" ? 1500000 : 700000;
      p.encodings[0].maxFramerate = 20;
      s.setParameters(p).catch(function () {});
    });
  }
  function auth() { return "Basic " + btoa("pub:" + cfg.key); }
  function closePc() {
    if (pc) { pc.onconnectionstatechange = null; try { pc.close(); } catch (e) {} pc = null; }
  }

  function send() {
    wantSend = true; clearTimeout(retryTimer);
    show("sync", "Connecting to the streaming server…");
    return openCamera().then(function (s) {
      closePc();
      var conn = pc = new RTCPeerConnection({iceServers: cfg.ice || []});
      s.getTracks().forEach(function (t) {
        var tr = conn.addTransceiver(t, {direction: "sendonly", streams: [s]});
        if (t.kind === "video") preferH264(tr);
      });
      conn.onconnectionstatechange = function () {
        if (conn !== pc) return;
        var st = conn.connectionState;
        if (st === "connected") { sending = true; retryDelay = 2000; show("", ""); keepAwake(); remember(true); render(); }
        else if (st === "failed" || st === "disconnected") {
          sending = false; render();
          if (wantSend) { reconnect(); refresh(); }  // stopped by someone else? the status check ends it at once
        }
      };
      return conn.createOffer().then(function (o) { return conn.setLocalDescription(o); })
        .then(function () { return waitIce(conn); })
        .then(function () {
          return fetch(cfg.publish + "?pass=" + encodeURIComponent(cfg.key), {method: "POST",
            headers: {"Content-Type": "application/sdp", "Authorization": auth()},
            body: conn.localDescription.sdp});
        })
        .then(function (r) {
          if (r.status === 401 || r.status === 403) throw new Error("refused");
          if (r.status !== 201) throw new Error("server " + r.status);
          var loc = r.headers.get("Location");
          whipAt = loc ? new URL(loc, cfg.publish).href : null;
          return r.text();
        })
        .then(function (sdp) { return conn.setRemoteDescription({type: "answer", sdp: sdp}); })
        .then(function () { capBitrate(conn); say("Sending the picture. Keep this page open — the screen stays on by itself."); });
    }).catch(function (e) {
      if (!wantSend) return;
      var m = e && e.message || "";
      if (m === "refused") { stopSending(); show("block", "The streaming server refused the picture: this stream was stopped."); refresh(); return; }
      if (/camera|browser|blocked|busy/i.test(m)) { stopSending(); show("videocam_off", m); say(m, true); return; }
      say("Cannot reach the streaming server — trying again by itself…", true);
      reconnect();
    });
  }
  function reconnect() {
    clearTimeout(retryTimer);
    show("sync", "Connection lost — reconnecting…");
    retryTimer = setTimeout(function () { if (wantSend) send(); }, retryDelay);
    retryDelay = Math.min(retryDelay * 2, 30000);
  }
  function stopSending() {
    wantSend = false; sending = false; clearTimeout(retryTimer); remember(false);
    if (whipAt) {
      fetch(whipAt + (whipAt.indexOf("?") < 0 ? "?" : "&") + "pass=" + encodeURIComponent(cfg.key),
            {method: "DELETE", headers: {"Authorization": auth()}}).catch(function () {});
      whipAt = null;
    }
    closePc(); closeCamera(); letSleep();
  }

  /* keep the screen on while sending */
  function keepAwake() {
    if (!("wakeLock" in navigator) || wake) return;
    navigator.wakeLock.request("screen").then(function (w) { wake = w; w.addEventListener("release", function () { wake = null; }); }).catch(function () {});
  }
  function letSleep() { if (wake) { wake.release().catch(function () {}); wake = null; } }
  document.addEventListener("visibilitychange", function () { if (!document.hidden && sending) keepAwake(); });
  window.addEventListener("beforeunload", function (e) { if (wantSend) { e.preventDefault(); e.returnValue = ""; } });

  /* ---------------- status ---------------- */
  function render() {
    var s = last || {};
    var on = !!s.live;
    stateBox.className = "live-state " + (on ? (s.picture || sending ? "on" : "wait") : "off");
    stateText.textContent = on ? (s.picture || sending ? "On air" : "On — waiting for the picture") : "Off air";
    stateSub.textContent = on ? (s.window_open ? "Clients can watch now, until " + s.closes + "." : "Clients can watch from " + s.opens + ".")
      : "Clients can watch " + (s.hours || "at night") + ".";
    badge.hidden = !on; viewersBox.hidden = !on;
    viewersN.textContent = s.watching_now || 0;
    facts.hidden = !on;
    if (on) {
      $("lf-by").textContent = s.started_by; $("lf-since").textContent = s.since;
      $("lf-ends").textContent = s.ends_at; $("lf-total").textContent = s.clients_total;
    }
    btnStart.hidden = on;
    btnHere.hidden = !on || wantSend;
    btnCheck.hidden = !on || wantSend;
    btnCheck.innerHTML = player && player.active ? '<span class="mi">close</span>Close the picture' : '<span class="mi">visibility</span>Check the picture';
    stopForm.hidden = !on;
    settings.classList.toggle("locked", on && !wantSend);
  }
  function refresh() {
    return fetch(cfg.status, {credentials: "same-origin", headers: {"Accept": "application/json"}}).then(function (r) {
      if ((r.headers.get("content-type") || "").indexOf("json") < 0) throw new Error("login");
      return r.json();
    }).then(function (s) {
      var was = last && last.live;
      last = s;
      if (!s.live && (wantSend || (player && player.active))) {
        stopSending(); if (player) player.stop(true);
        show("stop_circle", "The stream was stopped. Clients can no longer watch.");
        say("The stream was stopped.");
      } else if (s.live && cfg.session && s.session !== cfg.session) {
        location.reload(); return;   // a new stream was started elsewhere
      } else if (s.live && !was && !wantSend && !(player && player.active) && !cfg.session) {
        location.reload(); return;   // someone else started it: get its key
      } else if (was && !s.live) {
        show("videocam_off", "The stream is off. Press Start live to turn on the camera.");
      }
      render();
    }).catch(function () {});
  }

  /* ---------------- buttons ---------------- */
  btnStart.addEventListener("click", function () {
    if (busy) return; busy = true; btnStart.disabled = true;
    say("Turning on the camera…");
    openCamera().then(function () {
      return L.post(cfg.start, {quality: selQ.value});
    }).then(function (d) {
      if (!d.ok) throw new Error(d.error || "Could not start the stream.");
      cfg.session = d.session; cfg.publish = d.publish; cfg.key = d.key;
      last = Object.assign({}, last || {}, {live: true, session: d.session});
      return send().then(refresh);
    }).catch(function (e) {
      var m = e && e.message || "";
      if (!wantSend) closeCamera();
      say(m === "login" ? "Nothing was started: check in first (My attendance), then press Start live." : m, true);
      show("videocam_off", m === "login" ? "Check in first to start the stream." : m);
    }).then(function () { busy = false; btnStart.disabled = !!cfg.viewOnly; });
  });

  btnHere.addEventListener("click", function () {
    if (player) player.stop(true);
    say("Turning on the camera on this computer…");
    send().then(render);
  });

  btnCheck.addEventListener("click", function () {
    if (player && player.active) { player.stop(true); show("live_tv", "The stream is on. Press “Check the picture” to see what clients see."); render(); return; }
    closeCamera();
    video.muted = true;
    player = player || new L.Player(video, {join: cfg.watch, ping: cfg.ping, onState: function (st, text) {
      if (st === "playing") show("", ""); else if (text) show(st === "ended" || st === "error" ? "info" : "sync", text);
      render();
    }});
    player.start();
    render();
  });

  stopForm.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!confirm("Stop the live stream for every client?")) return;
    stopSending(); if (player) player.stop(true);
    L.post(cfg.stop).then(function () { location.reload(); }, function () { stopForm.submit(); });
  });

  $("live-full").addEventListener("click", function () { L.fullscreen(stage, video); });
  [selQ, selCam, chkMic].forEach(function (el) {
    el.addEventListener("change", function () {
      if (!stream) return;
      closeCamera();
      if (wantSend) send(); else openCamera().catch(function (e) { say(e.message, true); });
    });
  });

  if (cfg.viewOnly) btnStart.disabled = true;
  listCameras();
  refresh();
  if (wasSending()) { say("Reconnecting the camera on this computer…"); send().then(render); }
  var ticks = 0;
  setInterval(function () {  // every 5 s while sending from here, else every 10 s
    ticks += 1;
    if (wantSend || (!document.hidden && ticks % 2 === 0)) refresh();
  }, 5000);
})();
