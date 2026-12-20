/* just game - bridge iniettato in ogni pagina di gioco.
   - inoltra F10 alla finestra principale
   - manda al terminale errori e avvisi della pagina (console, errori JS, risorse mancanti)
   - (per i futuri tool) esegue codice inviato dalla finestra principale */
(function () {
  if (window.__jgBridge) return;
  window.__jgBridge = true;

  function send(msg) {
    try { window.top.postMessage(msg, '*'); } catch (e) { /* ignora */ }
  }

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
  tlog('info', 'pagina avviata ' + location.pathname +
    ' (crossOriginIsolated=' + (window.crossOriginIsolated ? 'si' : 'no') +
    ', SharedArrayBuffer=' + (typeof SharedArrayBuffer !== 'undefined' ? 'si' : 'no') + ')');

  window.addEventListener('keydown', function (e) {
    if (e.key === 'F10' || e.keyCode === 121) {
      e.preventDefault();
      e.stopPropagation();
      send({ jg: 'f10' });
    }
  }, true);

  window.addEventListener('message', function (e) {
    var d = e.data;
    if (!d || d.jg !== 'eval' || e.source !== window.parent) return;
    try {
      var r = (0, eval)(d.code);
      send({ jg: 'result', id: d.id, ok: true, value: String(r) });
    } catch (err) {
      send({ jg: 'result', id: d.id, ok: false, value: String(err) });
    }
  });
})();
