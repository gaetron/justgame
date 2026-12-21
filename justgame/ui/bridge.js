/* just game - script iniettato in ogni pagina di gioco.
   - F10 apre il menu di just game sopra al gioco (Continua, Schermo intero, Torna alla libreria)
   - manda al terminale errori e avvisi della pagina
   - tiene "viva" l'app finche' il gioco e' aperto */
(function () {
  if (window.__jgBridge) return;
  window.__jgBridge = true;

  var LAUNCHER = '__LAUNCHER__';
  var isTop = window.top === window;

  /* ---------------------------------------------------------- log verso il terminale */
  var sent = 0;
  function tlog(kind, text) {
    if (sent++ > 300) return;
    var body = kind + ': ' + String(text).slice(0, 500);
    try {
      if (!(navigator.sendBeacon && navigator.sendBeacon('/__jg/log', body))) {
        var x = new XMLHttpRequest();
        x.open('POST', '/__jg/log');
        x.send(body);
      }
    } catch (e) { /* ignora */ }
  }
  ['error', 'warn'].forEach(function (lvl) {
    var orig = console[lvl];
    console[lvl] = function () {
      try { tlog('console.' + lvl, Array.prototype.map.call(arguments, String).join(' ')); } catch (e) { /* ignora */ }
      return orig && orig.apply(console, arguments);
    };
  });
  window.addEventListener('error', function (e) {
    var t = e.target;
    if (t && t !== window && (t.src || t.href)) tlog('risorsa non caricata', t.src || t.href);
    else tlog('errore JS', (e.message || '') + ' @ ' + (e.filename || '') + ':' + (e.lineno || 0));
  }, true);
  window.addEventListener('unhandledrejection', function (e) {
    var r = e.reason;
    tlog('promise rifiutata', r && r.stack ? r.stack : r);
  });
  if (isTop) {
    tlog('info', 'pagina avviata ' + location.pathname +
      ' (crossOriginIsolated=' + (window.crossOriginIsolated ? 'si' : 'no') +
      ', SharedArrayBuffer=' + (typeof SharedArrayBuffer !== 'undefined' ? 'si' : 'no') + ')');
    setInterval(function () { try { navigator.sendBeacon('/__jg/ping', '1'); } catch (e) { /* ignora */ } }, 5000);
  }

  /* ---------------------------------------------------------- frame interni: inoltrano solo F10 */
  function isF10(e) { return e.key === 'F10' || e.keyCode === 121; }
  if (!isTop) {
    window.addEventListener('keydown', function (e) {
      if (isF10(e)) { e.preventDefault(); e.stopPropagation(); try { window.top.postMessage({ jg: 'f10' }, '*'); } catch (x) { /* ignora */ } }
    }, true);
    return;
  }

  /* ---------------------------------------------------------- menu sopra al gioco */
  var host = null, root = null, isOpen = false, fsBtn = null;

  function build() {
    host = document.createElement('div');
    host.style.cssText = 'all:initial;position:fixed;inset:0;z-index:2147483647;pointer-events:none;';
    root = host.attachShadow({ mode: 'closed' });
    root.innerHTML =
      '<style>' +
      '*{box-sizing:border-box;margin:0;padding:0;font-family:"Bahnschrift","Segoe UI",Ubuntu,Roboto,system-ui,sans-serif}' +
      '.bd{position:fixed;inset:0;background:rgba(0,0,0,.55);display:none;pointer-events:auto}' +
      'aside{position:fixed;top:0;right:0;bottom:0;width:min(330px,88vw);background:#0c0c0c;border-left:2px solid #9b51ff;' +
      'color:#f0f0f0;display:none;flex-direction:column;pointer-events:auto}' +
      '.open .bd{display:block}.open aside{display:flex}' +
      'h2{font-size:20px;font-weight:800;padding:18px 20px 12px}' +
      'nav{display:flex;flex-direction:column;gap:6px;padding:6px 12px}' +
      'button{font:inherit;color:inherit;text-align:left;padding:14px;font-size:16px;font-weight:600;background:#141414;' +
      'border:1px solid #2a2a2a;border-radius:6px;cursor:pointer}' +
      'button:hover{border-color:#9b51ff}.pri{background:#7c3aed;border-color:#7c3aed;color:#fff}.pri:hover{background:#9a62f5}' +
      'p{margin-top:auto;padding:16px 20px;color:#8f8f8f;font-size:13px}' +
      '.fab{position:fixed;top:8px;left:8px;width:40px;height:40px;border-radius:50%;padding:0;text-align:center;line-height:38px;' +
      'background:rgba(0,0,0,.55);border:1px solid rgba(155,81,255,.8);opacity:.5;display:none;pointer-events:auto;font-size:20px}' +
      '@media (pointer:coarse){.fab{display:block}}' +
      '</style>' +
      '<div class="bd"></div>' +
      '<aside><h2>just game</h2><nav>' +
      '<button class="pri" data-a="resume">Continua a giocare</button>' +
      '<button data-a="full">Schermo intero</button>' +
      '<button data-a="lib">Chiudi il gioco</button>' +
      '</nav><p>F10 apre e chiude questo menu</p></aside>' +
      '<button class="fab" data-a="toggle" aria-label="Menu">&#9776;</button>';
    (document.body || document.documentElement).appendChild(host);
    fsBtn = root.querySelector('[data-a="full"]');
    root.addEventListener('click', function (e) {
      var t = e.target;
      var a = t && t.getAttribute && t.getAttribute('data-a');
      if (t && t.className === 'bd') a = 'resume';
      if (a === 'toggle') toggle();
      else if (a === 'resume') toggle(false);
      else if (a === 'full') {
        if (document.fullscreenElement) document.exitFullscreen();
        else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(function () {});
        toggle(false);
      } else if (a === 'lib') {
        try { window.close(); } catch (x) { /* ignora */ }
        setTimeout(function () { location.href = LAUNCHER; }, 400);
      }
    });
  }

  function toggle(force) {
    if (!host) build();
    if (!host.isConnected) (document.body || document.documentElement).appendChild(host);
    isOpen = typeof force === 'boolean' ? force : !isOpen;
    host.firstChild; // eslint-disable-line no-unused-expressions
    root.host.classList.toggle('open', isOpen);
    root.querySelector('.bd').style.display = isOpen ? 'block' : 'none';
    root.querySelector('aside').style.display = isOpen ? 'flex' : 'none';
    if (fsBtn) fsBtn.textContent = document.fullscreenElement ? 'Esci dallo schermo intero' : 'Schermo intero';
    if (isOpen && document.exitPointerLock) { try { document.exitPointerLock(); } catch (e) { /* ignora */ } }
  }

  function onKey(e) {
    if (isF10(e)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (e.type === 'keydown' && !e.repeat) toggle();
      return;
    }
    if (isOpen) {
      e.stopImmediatePropagation();
      if (e.type === 'keydown' && e.key === 'Escape') toggle(false);
    }
  }
  ['keydown', 'keyup', 'keypress'].forEach(function (t) { window.addEventListener(t, onKey, true); });

  window.addEventListener('message', function (e) {
    if (e.data && e.data.jg === 'f10' && e.origin === location.origin) toggle();
  });

  /* il pulsante per il tocco deve esserci subito, senza aspettare F10 */
  function early() { if (window.matchMedia && matchMedia('(pointer:coarse)').matches && !host) build(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', early); else early();
})();
