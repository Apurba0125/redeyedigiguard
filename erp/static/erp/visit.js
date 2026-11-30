/* New visit form: camera photo (shrunk before upload), automatic location, live clock, one submit only. */
(function () {
  "use strict";
  var form = document.getElementById("visit-form");
  if (!form) return;
  var photo = document.getElementById("photo");
  var preview = document.getElementById("photo-preview");
  var btn = document.getElementById("submit-btn");
  var help = document.getElementById("submit-help");
  var locBox = document.getElementById("loc-box");
  var retry = document.getElementById("loc-retry");
  var lat = form.querySelector("[name=latitude]");
  var lon = form.querySelector("[name=longitude]");
  var acc = form.querySelector("[name=accuracy]");
  var addr = form.querySelector("[name=address]");
  var clock = document.getElementById("clock");
  var photoReady = false, sending = false;

  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function update() {
    var ok = photoReady && lat.value && lon.value;
    btn.disabled = !ok || sending;
    help.textContent = ok ? "Ready to save." :
      (!photoReady ? "Take the photo first." : "Waiting for the location…");
  }

  // ---- live clock (display only; the server records the real time) ----
  var offset = 0;
  try { offset = new Date(clock.getAttribute("data-start")).getTime() - Date.now(); } catch (e) { offset = 0; }
  function tick() {
    var d = new Date(Date.now() + (isNaN(offset) ? 0 : offset));
    clock.firstChild.nodeValue = d.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: true, timeZone: "Asia/Kolkata" });
  }
  tick(); setInterval(tick, 1000);

  // ---- photo: preview + shrink to max 1600 px JPEG so uploads are fast on mobile data ----
  photo.addEventListener("change", function () {
    photoReady = false; update();
    var file = photo.files && photo.files[0];
    if (!file) { preview.style.display = "none"; return; }
    if (!/^image\//.test(file.type)) { alert("Please take a photo (image)."); photo.value = ""; return; }
    var url = URL.createObjectURL(file);
    var img = new Image();
    img.onload = function () {
      preview.src = url; preview.style.display = "block";
      var max = 1600, w = img.naturalWidth, h = img.naturalHeight, s = Math.min(1, max / Math.max(w, h));
      if (s >= 1 || typeof DataTransfer === "undefined" || !HTMLCanvasElement.prototype.toBlob) {
        photoReady = true; update(); return;
      }
      var c = document.createElement("canvas");
      c.width = Math.round(w * s); c.height = Math.round(h * s);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      c.toBlob(function (blob) {
        try {
          if (blob) {
            var dt = new DataTransfer();
            dt.items.add(new File([blob], "visit.jpg", { type: "image/jpeg" }));
            photo.files = dt.files;
          }
        } catch (e) { /* keep the original photo; the server shrinks it */ }
        photoReady = true; update();
      }, "image/jpeg", 0.82);
    };
    img.onerror = function () { photoReady = true; update(); };
    img.src = url;
  });

  // ---- location ----
  function showLoc(html) { locBox.innerHTML = html; }
  function reverse(la, lo) {
    if (!window.fetch || !window.AbortController) return;
    var ctl = new AbortController(); setTimeout(function () { ctl.abort(); }, 7000);
    fetch("https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&accept-language=en&lat=" + la + "&lon=" + lo,
      { signal: ctl.signal, headers: { "Accept": "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !j.display_name || lat.value !== String(la)) return;
        addr.value = j.display_name.slice(0, 300);
        showLoc(esc(addr.value) + "<small>" + la + ", " + lo + " · accuracy about " + acc.value + " m</small>");
      }).catch(function () {});
  }
  function locate() {
    lat.value = lon.value = acc.value = addr.value = ""; update();
    if (!navigator.geolocation) {
      showLoc("This phone or browser cannot share its location.<small>Use Chrome or Safari on your phone.</small>");
      return;
    }
    showLoc("Finding your location…<small>Allow location access when the phone asks.</small>");
    navigator.geolocation.getCurrentPosition(function (p) {
      var la = p.coords.latitude.toFixed(6), lo = p.coords.longitude.toFixed(6);
      lat.value = la; lon.value = lo; acc.value = Math.round(p.coords.accuracy || 0);
      var warn = p.coords.accuracy > 200 ? " — weak signal, try Refresh location outdoors" : "";
      showLoc(la + ", " + lo + "<small>Accuracy about " + acc.value + " m" + warn +
        " · <a target='_blank' rel='noopener' href='https://www.google.com/maps?q=" + la + "," + lo + "'>Open map</a></small>");
      update(); reverse(la, lo);
    }, function (err) {
      var why = err.code === 1 ? "Location permission was refused. Allow location for this site in the browser settings, then tap Refresh location."
        : "The location could not be found. Go outdoors or turn on GPS, then tap Refresh location.";
      showLoc(esc(why)); update();
    }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 });
  }
  retry.addEventListener("click", locate);
  locate();

  // ---- one submit only ----
  form.addEventListener("submit", function (e) {
    if (sending || btn.disabled) { e.preventDefault(); return; }
    sending = true; btn.disabled = true; btn.textContent = "Saving…";
  });
  update();
})();
