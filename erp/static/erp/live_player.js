/* RedEye live player: asks the site for a viewing pass, plays the live stream (HLS, via hls.js; Safari plays it
   natively), reports in every 30 s so the pass stays valid, and stops when the stream ends or the night is over.
   Used by the client portal ("Watch live") and by the staff Live stream page ("Check the picture"). */
(function () {
  "use strict";

  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function post(url, data) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: {"X-CSRFToken": csrf(), "X-Requested-With": "fetch", "Accept": "application/json"},
      body: new URLSearchParams(data || {})
    }).then(function (r) {
      var type = r.headers.get("content-type") || "";
      if (type.indexOf("json") < 0) throw new Error(r.redirected ? "login" : "server");
      return r.json();
    });
  }

  function withPass(url, token) {
    if (/[?&]pass=/.test(url)) return url;
    return url + (url.indexOf("?") < 0 ? "?" : "&") + "pass=" + encodeURIComponent(token);
  }

  /* opts: {join, ping, onState(state, text)}; states: connecting, waiting, playing, ended, error */
  function LivePlayer(video, opts) {
    this.v = video; this.o = opts || {}; this.token = ""; this.url = ""; this.hls = null;
    this.pingTimer = null; this.retryTimer = null; this.retries = 0; this.active = false; this.rejoined = 0;
    var self = this;
    this.lastT = 0; this.stuckSince = 0;
    video.addEventListener("playing", function () { if (self.active) { self.retries = 0; self.state("playing", ""); } });
    video.addEventListener("waiting", function () { if (self.active) self.state("waiting", "Loading the picture…"); });
    /* watchdog: if the picture stops moving for 10 s (e.g. the broadcasting computer reconnected), reload it */
    setInterval(function () {
      if (!self.active || !self.url) return;
      var t = video.currentTime;
      if (t > self.lastT + 0.2) { self.lastT = t; self.stuckSince = 0; return; }
      if (!self.stuckSince) { self.stuckSince = Date.now(); return; }
      if (Date.now() - self.stuckSince > 10000) {
        self.stuckSince = 0; self.lastT = 0;
        self.state("waiting", "Reconnecting to the picture…");
        self.load();
      }
    }, 2000);
  }

  LivePlayer.prototype.state = function (s, text) {
    this.current = s;
    if (this.o.onState) this.o.onState(s, text || "");
  };

  LivePlayer.prototype.start = function () {
    var self = this;
    self.stop(true);
    self.active = true; self.retries = 0;
    self.state("connecting", "Connecting to the live stream…");
    return post(self.o.join).then(function (d) {
      if (!self.active) return;
      if (!d.ok) { self.active = false; self.state("ended", d.error || "The live stream is not available."); return; }
      self.token = d.token; self.url = d.url;
      self.load();
      clearInterval(self.pingTimer);
      self.pingTimer = setInterval(function () { self.ping(); }, (d.ping || 30) * 1000);
    }).catch(function (e) {
      self.active = false;
      self.state("error", e.message === "login" ? "Please log in again." :
        "Could not connect. Check your internet and press Watch live again.");
    });
  };

  LivePlayer.prototype.load = function () {
    var self = this, v = self.v;
    self.dropHls();
    self.lastT = 0; self.stuckSince = 0;
    if (window.Hls && window.Hls.isSupported()) {
      var Hls = window.Hls;
      var h = self.hls = new Hls({
        /* the pass travels in the address: CloudFront does not pass the Authorization header on GET requests */
        xhrSetup: function (xhr, url) { xhr.open("GET", withPass(url, self.token), true); },
        liveSyncDurationCount: 3, liveMaxLatencyDurationCount: 8, backBufferLength: 20,
        manifestLoadingMaxRetry: 1, levelLoadingMaxRetry: 2, fragLoadingMaxRetry: 2
      });
      h.on(Hls.Events.MANIFEST_PARSED, function () { self.play(); });
      h.on(Hls.Events.ERROR, function (_e, data) {
        if (!data.fatal || !self.active) return;
        var code = data.response && data.response.code;
        if (code === 401 || code === 403) return self.rejoin();
        if (data.type === Hls.ErrorTypes.MEDIA_ERROR) { h.recoverMediaError(); return; }
        self.retry();
      });
      h.loadSource(self.url);
      h.attachMedia(v);
    } else if (v.canPlayType("application/vnd.apple.mpegurl")) {
      v.src = withPass(self.url, self.token);
      v.onerror = function () { if (self.active) self.retry(); };
      self.play();
    } else {
      self.active = false;
      self.state("error", "This browser cannot play live video. Please use Chrome, Safari, Edge or Firefox.");
    }
  };

  LivePlayer.prototype.play = function () {
    var v = this.v;
    var p = v.play();
    if (p && p.catch) p.catch(function () { v.muted = true; v.play().catch(function () {}); });
  };

  LivePlayer.prototype.retry = function () {
    var self = this;
    clearTimeout(self.retryTimer);
    self.retries += 1;
    if (self.retries > 40) { self.stop(); self.state("error", "The picture is not coming through. Please try again later."); return; }
    self.state("waiting", self.retries < 3 ? "Starting the picture…" : "Waiting for the picture from our control room…");
    self.retryTimer = setTimeout(function () { if (self.active) self.load(); }, Math.min(3000 + self.retries * 500, 8000));
  };

  LivePlayer.prototype.rejoin = function () {
    /* the pass was refused (expired, or the stream changed): get a new one once, then give up */
    var self = this;
    if (self.rejoined >= 2) { self.stop(); self.state("ended", "The live stream has ended."); return; }
    self.rejoined += 1;
    self.dropHls();
    post(self.o.join, {token: self.token}).then(function (d) {
      if (!self.active) return;
      if (!d.ok) {
        self.stop();
        self.state("ended", /not on right now/.test(d.error || "") || !d.error ? "The live stream has ended." : d.error);
        return;
      }
      self.token = d.token; self.url = d.url; self.load();
    }).catch(function () { self.retry(); });
  };

  LivePlayer.prototype.ping = function () {
    var self = this;
    if (!self.active || !self.token) return;
    post(self.o.ping, {token: self.token}).then(function (d) {
      if (!d.live && self.active) { self.stop(); self.state("ended", d.error || "The live stream has ended."); }
    }).catch(function () { /* offline for a moment: the next report will try again */ });
  };

  LivePlayer.prototype.dropHls = function () {
    if (this.hls) { try { this.hls.destroy(); } catch (e) {} this.hls = null; }
  };

  LivePlayer.prototype.stop = function (quiet) {
    this.active = false;
    clearInterval(this.pingTimer); clearTimeout(this.retryTimer);
    this.dropHls();
    var v = this.v;
    try { v.pause(); } catch (e) {}
    if (v.getAttribute("src")) { v.removeAttribute("src"); v.load(); }
    this.token = "";
    if (!quiet) this.state("stopped", "");
  };

  function fullscreen(box, video) {
    var d = document;
    if (d.fullscreenElement || d.webkitFullscreenElement) {
      (d.exitFullscreen || d.webkitExitFullscreen).call(d);
    } else if (box.requestFullscreen) {
      box.requestFullscreen().catch(function () {});
    } else if (box.webkitRequestFullscreen) {
      box.webkitRequestFullscreen();
    } else if (video.webkitEnterFullscreen) {
      video.webkitEnterFullscreen(); /* iPhone */
    }
  }

  window.RedEyeLive = {Player: LivePlayer, post: post, fullscreen: fullscreen};
})();
