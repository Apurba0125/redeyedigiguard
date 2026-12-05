/* Staff Live stream page: start / stop the stream, send this device's camera as the picture of one room (WebRTC
   "WHIP", its own key per room), reconnect by itself, keep the screen awake, show every room (who sends it, is the
   picture arriving, how many clients watch it), stop one room, and check what clients see. */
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
      btnStart = $("live-start"), btnSend = $("live-send"), btnSendStop = $("live-send-stop"), btnCheck = $("live-check"),
      stopForm = $("live-stop-form"), selRoom = $("live-room"), selCam = $("live-camera"), selQ = $("live-quality"),
      chkMic = $("live-mic"), note = $("live-note"), settings = $("live-settings"), roomsBox = $("live-rooms"),
      roomsSum = $("live-rooms-sum"), roomLabel = $("live-room-label");

  var stream = null, pc = null, whipAt = null, sending = false, wantSend = false, retryTimer = null, retryDelay = 2000,
      wake = null, player = null, last = null, busy = false, mine = null;  // mine: {feed, room, name, publish, key}
  try { last = JSON.parse($("live-status0").textContent); } catch (e) { last = null; }

  /* this browser was sending a room of this stream: after a reload it carries on by itself */
  var KEY = "rdg-live-sending";
  function remember(on) {
    try {
      if (on && mine) sessionStorage.setItem(KEY, JSON.stringify({session: cfg.session, room: mine.room}));
      else sessionStorage.removeItem(KEY);
    } catch (e) {}
  }
  function wasSending() {
    try {
      var d = JSON.parse(sessionStorage.getItem(KEY) || "null");
      return d && cfg.session && d.session === cfg.session ? d.room : null;
    } catch (e) { return null; }
  }

  function show(icon, text) {
    overlay.hidden = !text;
    if (text) { ovIcon.textContent = icon; ovText.textContent = text; }
  }
  function say(text, bad) { note.textContent = text; note.classList.toggle("bad", !!bad); }
  function label(text) { roomLabel.hidden = !text; roomLabel.textContent = text || ""; }
  function roomName(id) {
    var o = selRoom && selRoom.querySelector('option[value="' + id + '"]');
    return o ? o.textContent : "this room";
  }

  /* ---------------- camera ----------------
     The cameras of this laptop / desktop / phone are found by themselves when the page opens (built-in camera, USB
     webcam, a phone's back and front camera; virtual and infrared cameras are marked) and the best one is used:
     "Automatic" — a phone: the back camera; a computer: a USB webcam, else the built-in one. A webcam plugged in
     later is found and used by itself; one unplugged is replaced by another. A camera picked by hand is kept (on
     this device) until "Automatic" is picked again. */
  var CAM_KEY = "rdg-live-camera", AUTO = "auto", testing = false, cams = [], camWait = false,
      noteAtStart = note.textContent, camHint = $("live-cam-hint"), btnTest = $("live-test");
  var KINDS = {
    back: ["back camera", 1], usb: ["USB / external webcam", 2], builtin: ["built-in camera", 3], front: ["front camera", 4],
    other: ["camera", 5], virtual: ["virtual camera — not a real camera", 8], ir: ["infrared (face login) — no picture", 9]
  };
  function kindOf(lbl) {
    var l = (lbl || "").toLowerCase();
    if (/\bir\b|infrared|depth/.test(l)) return "ir";
    if (/virtual|\bobs\b|manycam|snap camera|xsplit|droidcam|iriun|epoccam|broadcast|camo\b/.test(l)) return "virtual";
    if (/back|rear|environment/.test(l)) return "back";
    if (/front|facing user|selfie/.test(l)) return "front";
    if (/integrated|built-?in|internal|truevision|facetime|easycamera|hp hd camera|hp wide vision|lenovo|chicony|realtek|bison|sonix|azurewave|quanta|usb2\.0 (hd|vga) uvc webcam/.test(l)) return "builtin";
    if (/usb|logitech|lifecam|brio|c9\d\d|c[2-6]\d\d|razer|aukey|elgato|webcam|\([0-9a-f]{4}:[0-9a-f]{4}\)/.test(l)) return "usb";
    return "other";
  }
  function camName(c) {
    if (!c.label) return "Camera " + (cams.indexOf(c) + 1);
    return c.label.replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)\s*$/i, "").trim() + " — " + KINDS[kindOf(c.label)][0];
  }
  function manual() { try { return localStorage.getItem(CAM_KEY) || ""; } catch (e) { return ""; } }
  function there(id) { return !!id && cams.some(function (c) { return c.deviceId === id; }); }
  function ranked() {
    /* a phone: the back camera points at the room; a computer: a USB webcam, else the built-in one */
    if (!cams.length || !cams[0].deviceId) return [];   // names / ids hidden until the camera is allowed
    return cams.slice().sort(function (a, b) { return KINDS[kindOf(a.label)][1] - KINDS[kindOf(b.label)][1]; });
  }
  function best() { return ranked()[0] || null; }
  function chosen() {   // the camera to use: the one picked by hand, else the best one
    if (selCam.value && selCam.value !== AUTO && there(selCam.value)) return selCam.value;
    var b = best();
    return b ? b.deviceId : "";
  }
  function usingId() {
    var t = stream && stream.getVideoTracks()[0];
    return t && t.getSettings ? t.getSettings().deviceId || "" : "";
  }
  function listCameras() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return Promise.resolve([]);
    return navigator.mediaDevices.enumerateDevices().then(function (list) {
      cams = list.filter(function (d) { return d.kind === "videoinput"; });
      var hand = there(manual()) ? manual() : "", b = best();
      selCam.innerHTML = "";
      var a = document.createElement("option");
      a.value = AUTO;
      a.textContent = !cams.length ? "No camera found" : b ? "Automatic — " + camName(b) : "Automatic (best camera)";
      a.selected = !hand;
      selCam.appendChild(a);
      cams.forEach(function (c) {
        if (!c.deviceId) return;   // not allowed yet: only "Automatic"
        var o = document.createElement("option");
        o.value = c.deviceId; o.textContent = camName(c); o.selected = c.deviceId === hand;
        selCam.appendChild(o);
      });
      var named = cams.some(function (c) { return c.label; });
      var real = cams.filter(function (c) { var k = kindOf(c.label); return k !== "virtual" && k !== "ir"; }).length;
      var use = cams.filter(function (c) { return c.deviceId === (hand || (b && b.deviceId)); })[0];
      camHint.textContent = !cams.length ? "No camera found on this device. Plug in a webcam — it is found by itself." :
        !named ? "Allow the camera for this site when the browser asks — then the cameras are found by themselves." :
        !real ? "Only a virtual or infrared camera was found — plug in a real webcam." :
        (real === 1 ? "1 camera found" : real + " cameras found") + " on this device." +
        (use ? " Using: " + camName(use) + (hand ? " (picked by hand)." : " (chosen automatically).") : "");
      return cams;
    }).catch(function () { return []; });
  }

  function constraints(id) {
    var hd = selQ.value === "hd";
    var v = {width: {ideal: hd ? 1280 : 854}, height: {ideal: hd ? 720 : 480}, frameRate: {ideal: 20, max: 25}};
    if (id === undefined) id = chosen();
    if (id) v.deviceId = {exact: id};
    else v.facingMode = {ideal: "environment"};   // not allowed yet: a phone's back camera points at the room
    return {video: v, audio: chkMic.checked ? {echoCancellation: true, noiseSuppression: true} : false};
  }
  function openCamera() {
    if (stream) return Promise.resolve(stream);
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return Promise.reject(new Error("This browser cannot use the camera on this page. Use Chrome, Edge or Safari (the site must open with https://)."));
    }
    var first = chosen();
    return navigator.mediaDevices.getUserMedia(constraints(first)).catch(function (e) {
      /* the chosen camera is gone or busy in another app: try the next best ones, so sending never stops for it */
      var why = e && e.name;
      if (!first || ["NotFoundError", "OverconstrainedError", "NotReadableError", "AbortError"].indexOf(why) < 0) throw e;
      var rest = ranked().filter(function (c) { return c.deviceId !== first && kindOf(c.label) !== "ir"; });
      return rest.reduce(function (p, c) {
        return p.catch(function () { return navigator.mediaDevices.getUserMedia(constraints(c.deviceId)); });
      }, Promise.reject(e));
    }).then(function (s) {
      stream = s;
      if (player) { player.stop(true); }
      video.srcObject = s; video.muted = true;
      var p = video.play(); if (p && p.catch) p.catch(function () {});
      s.getVideoTracks().forEach(function (t) { t.onended = recheck; });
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
    testing = false;
    if (stream) {
      stream.getTracks().forEach(function (t) { t.onended = null; t.stop(); });
      stream = null;
    }
    if (video.srcObject) video.srcObject = null;
  }

  /* use another camera now (keeps sending / testing) */
  function switchCamera(text, bad) {
    var wasTesting = testing;
    closeCamera();
    say(text, bad);
    if (wantSend) send();
    else if (wasTesting) startTest();
  }
  /* a camera was plugged in or out, or the one in use stopped: apply the right camera by itself */
  function recheck() {
    return listCameras().then(function () {
      if (camWait && wantSend && !stream && cams.length) {
        camWait = false;
        say("A camera was plugged in — sending again.");
        send();
        return;
      }
      if (!stream) return;
      var t = stream.getVideoTracks()[0], now = usingId(), want = chosen();
      var gone = (t && t.readyState !== "live") || (now && !there(now));
      if (gone && !cams.length) {
        closeCamera();
        show("videocam_off", "The camera was unplugged and no other camera was found. Plug in a camera — it carries on by itself.");
        say("The camera was unplugged.", true);
        camWait = wantSend;
        return;
      }
      var name = function () { var c = cams.filter(function (x) { return x.deviceId === want; })[0]; return c ? camName(c) : "another camera"; };
      if (gone) switchCamera("The camera was unplugged — now using " + name() + ".", true);
      else if (want && now && want !== now) switchCamera("Camera found: " + name() + " — now using it.");
    });
  }
  if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
    navigator.mediaDevices.addEventListener("devicechange", recheck);
  }

  /* when the page opens: find the cameras by themselves. The browser shows their names only once the camera is
     allowed for the site, so a device that sends asks once and closes the camera again at once (nothing is sent). */
  function detectCameras() {
    return listCameras().then(function () {
      if (!cams.length || cams.some(function (c) { return c.label; })) return;
      if (cfg.viewOnly || !(cfg.myRooms || []).length || stream || !navigator.mediaDevices.getUserMedia) return;
      camHint.textContent = "Finding the cameras on this device — allow the camera when the browser asks…";
      return navigator.mediaDevices.getUserMedia({video: true, audio: false}).then(function (s) {
        s.getTracks().forEach(function (t) { t.stop(); });
        return listCameras();
      }, function (e) {
        camHint.textContent = e && e.name === "NotAllowedError"
          ? "The camera is blocked for this site, so the cameras cannot be found. Allow it (the camera icon in the address bar) and reload the page."
          : e && e.name === "NotReadableError" ? "The camera is busy in another app (Zoom, Teams, Camera…). Close it and reload the page."
          : "Could not find the cameras (" + (e && e.name || e) + ").";
      });
    });
  }

  /* look at the camera before sending (nothing is sent) */
  function startTest() {
    if (wantSend || busy) return;
    if (player && player.active) player.stop(true);
    say("Turning on the camera…");
    openCamera().then(function () {
      testing = true;
      label("Camera test — not sent");
      show("", "");
      say("Camera test: only you see this. Point the camera at the room, then press “Send from this device”.");
      render();
    }, function (e) { show("videocam_off", e.message); say(e.message, true); render(); });
  }
  function stopTest() {
    closeCamera();
    label("");
    show("videocam", "Camera test ended.");
    say(noteAtStart);
    render();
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
  function auth() { return "Basic " + btoa("pub:" + mine.key); }
  function closePc() {
    if (pc) { pc.onconnectionstatechange = null; try { pc.close(); } catch (e) {} pc = null; }
  }

  function send() {
    if (!mine) return Promise.resolve();
    var me = mine;
    wantSend = true; clearTimeout(retryTimer);
    show("sync", "Connecting " + me.name + " to the streaming server…");
    label("Sending: " + me.name);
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
          if (wantSend) { reconnect(); refresh(); }  // stopped or taken over? the status check ends it at once
        }
      };
      return conn.createOffer().then(function (o) { return conn.setLocalDescription(o); })
        .then(function () { return waitIce(conn); })
        .then(function () {
          return fetch(me.publish + "?pass=" + encodeURIComponent(me.key), {method: "POST",
            headers: {"Content-Type": "application/sdp", "Authorization": "Basic " + btoa("pub:" + me.key)},
            body: conn.localDescription.sdp});
        })
        .then(function (r) {
          if (r.status === 401 || r.status === 403) throw new Error("refused");
          if (r.status !== 201) throw new Error("server " + r.status);
          var loc = r.headers.get("Location");
          whipAt = loc ? new URL(loc, me.publish).href : null;
          return r.text();
        })
        .then(function (sdp) { return conn.setRemoteDescription({type: "answer", sdp: sdp}); })
        .then(function () { capBitrate(conn); say("Sending " + me.name + ". Keep this page open — the screen stays on by itself."); });
    }).catch(function (e) {
      if (!wantSend || mine !== me) return;
      var m = e && e.message || "";
      if (m === "refused") {
        stopSending();
        show("block", "This device no longer sends " + me.name + ": another device took it over, or the room or the stream was stopped.");
        refresh(); return;
      }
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
    wantSend = false; sending = false; camWait = false; clearTimeout(retryTimer); remember(false);
    if (whipAt && mine) {
      fetch(whipAt + (whipAt.indexOf("?") < 0 ? "?" : "&") + "pass=" + encodeURIComponent(mine.key),
            {method: "DELETE", headers: {"Authorization": auth()}}).catch(function () {});
    }
    whipAt = null;
    closePc(); closeCamera(); letSleep(); label("");
    mine = null;
    render();
  }

  /* ask the site for this room's key, then send */
  function sendRoom(roomId) {
    if (busy || !roomId) return Promise.resolve();
    busy = true; btnSend.disabled = true;
    testing = false;   // a camera test carries on as the real picture
    if (player) player.stop(true);
    say("Turning on the camera…");
    return openCamera().then(function () {
      return L.post(cfg.send, {room: roomId});
    }).then(function (d) {
      if (!d.ok) throw new Error(d.error || "Could not send this room.");
      cfg.session = d.session;
      mine = {feed: d.feed, room: d.room, name: d.name, publish: d.publish, key: d.key};
      return send();
    }).catch(function (e) {
      var m = e && e.message || "";
      if (!wantSend) closeCamera();
      m = m === "login" ? "Nothing was sent: check in first (My attendance), then press Send from this device." : m;
      say(m, true); show("videocam_off", m);
    }).then(function () { busy = false; btnSend.disabled = !!cfg.viewOnly; refresh(); });
  }

  /* keep the screen on while sending */
  function keepAwake() {
    if (!("wakeLock" in navigator) || wake) return;
    navigator.wakeLock.request("screen").then(function (w) { wake = w; w.addEventListener("release", function () { wake = null; }); }).catch(function () {});
  }
  function letSleep() { if (wake) { wake.release().catch(function () {}); wake = null; } }
  document.addEventListener("visibilitychange", function () { if (!document.hidden && sending) keepAwake(); });
  window.addEventListener("beforeunload", function (e) { if (wantSend) { e.preventDefault(); e.returnValue = ""; } });

  /* ---------------- rooms ---------------- */
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function roomButton(text, icon, cls, fn) {
    var b = el("button", "btn ghost sm " + (cls || ""));
    b.type = "button";
    b.appendChild(el("span", "mi", icon));
    b.appendChild(document.createTextNode(text));
    b.addEventListener("click", fn);
    return b;
  }
  function renderRooms() {
    var s = last || {};
    var rows = s.live ? (s.rooms || []) : (cfg.rooms || []).map(function (r) { return {name: r.name, off: true}; });
    if (!rows.length) return;
    roomsBox.innerHTML = "";
    var onAir = 0;
    rows.forEach(function (r) {
      var cls = r.off ? "off" : r.stopped ? "stopped" : r.picture ? "on" : r.sending ? "wait" : "idle";
      if (cls === "on") onAir += 1;
      var watching = player && player.active && player.room === r.id;
      var card = el("div", "live-room " + cls + (watching ? " watching" : ""));
      var top = el("div", "lr-top");
      top.appendChild(el("b", "", r.name));
      top.appendChild(el("span", "lr-chip", r.off ? "Off air" : r.stopped ? "Stopped" : r.picture ? "On air" :
        r.sending ? "Waiting for the picture" : "Not sending"));
      card.appendChild(top);
      card.appendChild(el("p", "lr-who", r.off ? "The stream is off." : r.stopped ? r.stopped_text :
        r.sending ? (r.mine ? "Sent from this account" : "Sent by " + r.sender) + " since " + r.since : "Nobody is sending this room."));
      if (!r.off && !r.stopped && cfg.runner) card.appendChild(el("p", "lr-who", (r.watching || 0) + " client" + (r.watching === 1 ? "" : "s") + " watching"));
      if (!r.off && cfg.runner) {
        var acts = el("div", "lr-acts");
        if (!r.stopped && r.picture) acts.appendChild(roomButton(watching ? "Watching" : "Watch", "visibility", "", function () { watchRoom(r.id); }));
        if (r.stopped) acts.appendChild(roomButton("Turn back on", "play_circle", "", function () { roomAction(cfg.roomOn, r, null); }));
        else acts.appendChild(roomButton("Stop this room", "stop_circle", "danger", function () {
          roomAction(cfg.roomStop, r, "Stop " + r.name + "? Clients no longer see it; the other rooms carry on.");
        }));
        card.appendChild(acts);
      }
      roomsBox.appendChild(card);
    });
    roomsSum.textContent = s.live ? onAir + " of " + rows.length + " room" + (rows.length === 1 ? "" : "s") + " on air" : "";
  }
  function roomAction(url, r, question) {
    if (question && !confirm(question)) return;
    L.post(url, {feed: r.id}).then(function (d) {
      say(d.ok ? d.text : d.error, !d.ok);
      refresh();
    }).catch(function () { say("Could not reach the site. Try again.", true); });
  }

  /* ---------------- watching (the people who run the stream) ---------------- */
  function getPlayer() {
    if (player) return player;
    player = new L.Player(video, {join: cfg.watch, ping: cfg.ping, onState: function (st, text) {
      if (st === "playing") show("", ""); else if (text) show(st === "ended" || st === "error" ? "info" : "sync", text);
      render();
    }, onRooms: function (rooms, cur) {
      var r = player && player.find(cur);
      if (player && player.active) label(r ? r.name : "");
      renderRooms();
    }});
    return player;
  }
  function watchRoom(id) {
    if (wantSend) { say("This device is sending a room. Use another device to watch, or stop sending first.", true); return; }
    closeCamera();
    video.muted = true;
    var p = getPlayer();
    if (p.active) p.pick(id); else p.start(id);
    render();
  }

  /* ---------------- status ---------------- */
  function render() {
    var s = last || {};
    var on = !!s.live;
    if (wantSend && mine) {   // this device sends a room: show its own state
      stateBox.className = "live-state " + (sending ? "on" : "wait");
      stateText.textContent = sending ? "Sending " + mine.name : "Connecting " + mine.name + "…";
    } else {
      stateBox.className = "live-state " + (on ? (s.picture ? "on" : "wait") : "off");
      stateText.textContent = on ? (s.picture ? "On air" : "On — waiting for a picture") : "Off air";
    }
    stateSub.textContent = on ? (s.window_open ? "Clients can watch now, until " + s.closes + "." : "Clients can watch from " + s.opens + ".")
      : "Clients can watch " + (s.hours || "at night") + ".";
    badge.hidden = !on; viewersBox.hidden = !on;
    viewersN.textContent = s.watching_now || 0;
    facts.hidden = !on;
    if (on) {
      $("lf-by").textContent = s.started_by; $("lf-since").textContent = s.since;
      $("lf-ends").textContent = s.ends_at; $("lf-total").textContent = s.clients_total;
    }
    if (btnStart) btnStart.hidden = on;
    btnSend.hidden = !on || wantSend || !(cfg.myRooms || []).length;
    btnSendStop.hidden = !wantSend;
    if (btnCheck) {
      btnCheck.hidden = !on || wantSend;
      btnCheck.innerHTML = player && player.active ? '<span class="mi">close</span>Close the picture' : '<span class="mi">visibility</span>Check the picture';
    }
    if (stopForm) stopForm.hidden = !on;
    settings.classList.toggle("locked", wantSend);
    btnTest.hidden = wantSend;
    btnTest.innerHTML = testing ? '<span class="mi">videocam_off</span>End the camera test'
      : '<span class="mi">videocam</span>Test the camera (only you see it)';
    if (!(player && player.active) && !wantSend && !testing) label("");
    renderRooms();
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
      } else if (s.live && !was) {
        cfg.session = s.session;     // started (here or elsewhere): rooms can send now
        show("live_tv", cfg.myRooms && cfg.myRooms.length ? "The stream is on. Press “Send from this device” to send your room." : "The stream is on.");
      } else if (was && !s.live) {
        show("videocam_off", cfg.runner ? "The stream is off. Press Start live to open every room." : "The stream is off.");
      }
      if (wantSend && mine) {
        var r = (s.rooms || []).filter(function (x) { return x.id === mine.feed; })[0];
        if (r && r.stopped) {
          var n1 = mine.name; stopSending();
          show("stop_circle", n1 + " was stopped. " + (r.stopped_text || "") + ".");
          say(n1 + " was stopped.");
        } else if (r && r.sending && !r.mine) {
          var n2 = mine.name; stopSending();
          show("swap_horiz", "Another device now sends " + n2 + " (" + r.sender + ").");
          say("Another device now sends " + n2 + ".");
        }
      }
      render();
    }).catch(function (e) {
      if (e && e.message === "login") {
        say("This browser is no longer signed in to the staff portal (someone signed in to another account in this " +
            "browser). Reload the page to log in again — or use a private window for the second login.", true);
      }
    });
  }

  /* ---------------- buttons ---------------- */
  if (btnStart) btnStart.addEventListener("click", function () {
    if (busy) return; busy = true; btnStart.disabled = true;
    say("Starting the stream…");
    L.post(cfg.start, {quality: selQ.value}).then(function (d) {
      if (!d.ok) throw new Error(d.error || "Could not start the stream.");
      cfg.session = d.session;
      last = Object.assign({}, last || {}, {live: true, session: d.session});
      say("The stream is on. The staff of each room have been told. To send this device's camera too, press Send from this device.");
      show("live_tv", "The stream is on. Each room's staff press “Send from this device”; the rooms appear below.");
      return refresh();
    }).catch(function (e) {
      var m = e && e.message || "";
      say(m === "login" ? "Nothing was started: check in first (My attendance), then press Start live." : m, true);
      show("videocam_off", m === "login" ? "Check in first to start the stream." : m);
    }).then(function () { busy = false; btnStart.disabled = !!cfg.viewOnly; });
  });

  btnSend.addEventListener("click", function () {
    var id = parseInt(selRoom.value, 10);
    if (!id) { say("Choose the room this device is in.", true); return; }
    var r = ((last && last.rooms) || []).filter(function (x) { return x.room === id; })[0];
    if (r && r.sending && !r.mine && r.picture &&
        !confirm(r.sender + " is sending " + r.name + " now. Send it from this device instead? The other device stops.")) return;
    sendRoom(id);
  });

  btnSendStop.addEventListener("click", function () {
    var feed = mine && mine.feed;
    stopSending();
    show("videocam_off", "This device is no longer sending.");
    say("Stopped sending.");
    if (feed) L.post(cfg.sendStop, {feed: feed}).then(refresh, refresh);
  });

  if (btnCheck) btnCheck.addEventListener("click", function () {
    if (player && player.active) { player.stop(true); label(""); show("live_tv", "The stream is on. Press “Check the picture” to see what clients see."); render(); return; }
    watchRoom(null);
  });

  if (stopForm) stopForm.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!confirm("Stop the live stream for every client (every room)?")) return;
    stopSending(); if (player) player.stop(true);
    L.post(cfg.stop).then(function () { location.reload(); }, function () { stopForm.submit(); });
  });

  $("live-full").addEventListener("click", function () { L.fullscreen(stage, video); });
  btnTest.addEventListener("click", function () { if (testing) stopTest(); else startTest(); });
  selCam.addEventListener("change", function () {
    try {   // a camera picked by hand is kept on this device; "Automatic" lets the page choose again
      if (selCam.value && selCam.value !== AUTO) localStorage.setItem(CAM_KEY, selCam.value);
      else localStorage.removeItem(CAM_KEY);
    } catch (e) {}
    listCameras();
  });
  [selQ, selCam, chkMic].forEach(function (x) {
    x.addEventListener("change", function () {
      if (!stream) return;
      var wasTesting = testing;
      closeCamera();
      if (wantSend) send();
      else if (wasTesting) startTest();
      else openCamera().catch(function (err) { say(err.message, true); });
    });
  });

  if (cfg.viewOnly) { if (btnStart) btnStart.disabled = true; btnSend.disabled = true; }
  render();
  refresh();
  var again = wasSending();
  if (!again) detectCameras();   // after a reload while sending, sending itself opens the camera
  if (again) {
    if (selRoom) selRoom.value = String(again);
    say("Reconnecting the camera of " + roomName(again) + "…");
    sendRoom(again);
  }
  var ticks = 0;
  setInterval(function () {  // every 5 s while sending or watching from here, else every 10 s
    ticks += 1;
    if (wantSend || (player && player.active) || (!document.hidden && ticks % 2 === 0)) refresh();
  }, 5000);
})();
