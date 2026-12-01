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

  /* ---------------- camera ---------------- */
  function constraints() {
    var hd = selQ.value === "hd";
    var v = {width: {ideal: hd ? 1280 : 854}, height: {ideal: hd ? 720 : 480}, frameRate: {ideal: 20, max: 25}};
    if (selCam.value) v.deviceId = {exact: selCam.value};
    else v.facingMode = {ideal: "environment"};   // a phone: the back camera points at the room
    return {video: v, audio: chkMic.checked ? {echoCancellation: true, noiseSuppression: true} : false};
  }
  function openCamera() {
    if (stream) return Promise.resolve(stream);
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return Promise.reject(new Error("This browser cannot use the camera on this page. Use Chrome, Edge or Safari (the site must open with https://)."));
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
    wantSend = false; sending = false; clearTimeout(retryTimer); remember(false);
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
    if (!(player && player.active) && !wantSend) label("");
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
  [selQ, selCam, chkMic].forEach(function (x) {
    x.addEventListener("change", function () {
      if (!stream) return;
      closeCamera();
      if (wantSend) send(); else openCamera().catch(function (err) { say(err.message, true); });
    });
  });

  if (cfg.viewOnly) { if (btnStart) btnStart.disabled = true; btnSend.disabled = true; }
  listCameras();
  render();
  refresh();
  var again = wasSending();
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
