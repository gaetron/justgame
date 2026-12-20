(function () {
  'use strict';

  const $ = (s, r) => (r || document).querySelector(s);
  function el(tag, cls, txt) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  async function api(path, opt) {
    const o = Object.assign({}, opt || {});
    o.headers = Object.assign({ 'X-JG': '1' }, o.headers || {});
    const r = await fetch('/__jg/api/' + path, o);
    let j = {};
    try { j = await r.json(); } catch (e) { /* risposta vuota */ }
    if (!r.ok) throw new Error(j.error || ('Errore ' + r.status));
    return j;
  }
  const post = (p, b) => api(p, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {})
  });

  const shelf = $('#shelf');
  const frame = $('#frame');
  let games = [];
  let playing = null;
  let poll = null;

  function fmtSize(b) {
    if (b > 1073741824) return (b / 1073741824).toFixed(1) + ' GB';
    if (b > 1048576) return (b / 1048576).toFixed(1) + ' MB';
    return Math.max(1, Math.round(b / 1024)) + ' KB';
  }
  function hash(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0; return h; }

  /* ------------------------------------------------------------ libreria */
  async function loadLibrary() {
    const d = await api('library');
    games = d.games;
    $('#sbVer').textContent = 'v' + d.version;
    render();
  }

  function placeholder(g) { return el('div', 'noc', g.name); }

  function book(g) {
    const b = el('div', 'book');
    b.tabIndex = 0;
    b.setAttribute('role', 'button');
    b.setAttribute('aria-label', 'Gioca a ' + g.name);
    b.style.setProperty('--h', (238 + hash(g.id) % 34) + 'px');
    const c = el('div', 'cover');
    if (g.cover) {
      const img = new Image();
      img.alt = '';
      img.draggable = false;
      img.src = '/__jg/cover/' + encodeURIComponent(g.id) + '?v=' + g.cover_v;
      img.onerror = () => { img.remove(); c.prepend(placeholder(g)); };
      c.append(img);
    } else {
      c.append(placeholder(g));
    }
    c.append(el('div', 'ttl', g.name));
    const k = el('button', 'kebab', '⋮');
    k.type = 'button';
    k.setAttribute('aria-label', 'Opzioni di ' + g.name);
    k.onclick = (ev) => { ev.stopPropagation(); bookMenu(g, k); };
    b.append(c, k);
    b.onclick = () => play(g);
    b.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); play(g); } };
    return b;
  }

  function render() {
    const q = ($('#search').value || '').trim().toLowerCase();
    shelf.innerHTML = '';
    games.filter((g) => !q || g.name.toLowerCase().includes(q)).forEach((g) => shelf.append(book(g)));
    $('#empty').hidden = games.length > 0;
    shelf.hidden = games.length === 0;
  }

  /* ------------------------------------------------------------ menu del libro */
  function closeBookMenu() { const m = $('.bmenu'); if (m) m.remove(); }
  function bookMenu(g, anchor) {
    closeBookMenu();
    const m = el('div', 'bmenu');
    const item = (label, fn) => {
      const b = el('button', null, label);
      b.type = 'button';
      b.onclick = () => { closeBookMenu(); fn(); };
      m.append(b);
    };
    item('Cambia copertina', () => askCover(g.id, g.name, true));
    item('Rinomina', () => renameGame(g));
    item('Elimina', () => deleteGame(g));
    document.body.append(m);
    const r = anchor.getBoundingClientRect();
    const mw = m.offsetWidth, mh = m.offsetHeight;
    m.style.left = Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw)) + 'px';
    m.style.top = Math.max(8, Math.min(innerHeight - mh - 8, r.bottom + 6)) + 'px';
  }
  document.addEventListener('click', (e) => { if (!e.target.closest('.bmenu')) closeBookMenu(); });

  /* ------------------------------------------------------------ modale */
  const modal = $('#modal');
  const box = $('#modalBox');
  function openModal(title, build) {
    stopPoll();
    box.innerHTML = '';
    box.append(el('h2', null, title));
    const body = el('div');
    box.append(body);
    build(body);
    modal.hidden = false;
    document.body.classList.add('modal-open');
  }
  function closeModal() {
    stopPoll();
    modal.hidden = true;
    box.innerHTML = '';
    document.body.classList.remove('modal-open');
  }
  function stopPoll() { if (poll) { clearInterval(poll); poll = null; } }
  modal.addEventListener('mousedown', (e) => { if (e.target === modal && !$('.prog:not([hidden])', box)) closeModal(); });

  function btn(label, cls, fn) {
    const b = el('button', 'btn' + (cls ? ' ' + cls : ''), label);
    b.type = 'button';
    if (fn) b.onclick = fn;
    return b;
  }

  /* ------------------------------------------------------------ aggiungi gioco */
  function openAdd() {
    closeSidebar();
    openModal('Aggiungi gioco', (body) => {
      body.append(el('p', 'hint', 'Incolla l’URL della pagina del gioco: scarico tutti i file per giocarci offline.'));
      const inp = el('input', 'field');
      inp.type = 'url';
      inp.placeholder = 'https://…';
      inp.autocomplete = 'off';
      inp.spellcheck = false;
      const prog = el('div', 'prog');
      prog.hidden = true;
      const stat = el('div', 'pstat', 'Avvio…');
      const bar = el('div', 'bar');
      bar.append(el('i'));
      const log = el('div', 'plog');
      prog.append(stat, bar, log);
      const err = el('p', 'err');
      err.hidden = true;
      const row = el('div', 'row');
      const cancel = btn('Annulla', '', closeModal);
      const go = btn('Scarica', 'red');
      row.append(cancel, go);
      body.append(inp, err, prog, row);
      setTimeout(() => inp.focus(), 50);
      inp.onkeydown = (e) => { if (e.key === 'Enter') go.click(); };

      go.onclick = async () => {
        const url = inp.value.trim();
        if (!url) { inp.focus(); return; }
        err.hidden = true;
        let job;
        try { job = (await post('add', { url })).job; } catch (e) { err.textContent = e.message; err.hidden = false; return; }
        inp.hidden = true;
        go.hidden = true;
        prog.hidden = false;
        cancel.textContent = 'Interrompi';
        cancel.onclick = () => { post('cancel', { job }).catch(() => {}); };
        poll = setInterval(async () => {
          let j;
          try { j = await api('job?id=' + encodeURIComponent(job)); } catch (e) { return; }
          const mb = (j.bytes / 1048576).toFixed(1);
          stat.textContent = j.phase + ' · ' + j.files + ' file · ' + mb + ' MB';
          log.textContent = j.logs.join('\n');
          if (j.state === 'running') return;
          stopPoll();
          if (j.state === 'done') {
            await loadLibrary();
            closeModal();
            if (j.needs_cover) askCover(j.game_id, j.name, false);
          } else if (j.state === 'cancelled') {
            closeModal();
          } else {
            bar.hidden = true;
            stat.textContent = 'Download non riuscito';
            err.textContent = j.error || 'Errore sconosciuto.';
            err.hidden = false;
            cancel.textContent = 'Chiudi';
            cancel.onclick = closeModal;
            go.hidden = false;
            go.textContent = 'Riprova';
            go.onclick = () => { closeModal(); openAdd(); };
          }
        }, 700);
      };
    });
  }

  /* ------------------------------------------------------------ copertina */
  function askCover(id, name, manual) {
    openModal('Copertina', (body) => {
      body.append(el('p', 'hint', manual
        ? 'Scegli l’immagine di copertina per «' + name + '».'
        : 'Non ho trovato una copertina per «' + name + '». Vuoi sceglierne una?'));
      const file = el('input');
      file.type = 'file';
      file.accept = 'image/*';
      file.hidden = true;
      const url = el('input', 'field');
      url.type = 'url';
      url.placeholder = 'Oppure incolla l’URL di un’immagine';
      url.autocomplete = 'off';
      const err = el('p', 'err');
      err.hidden = true;
      const fail = (e) => { err.textContent = e.message; err.hidden = false; };
      const done = async () => { await loadLibrary(); closeModal(); };
      file.onchange = async () => {
        const f = file.files[0];
        if (!f) return;
        try {
          const r = await fetch('/__jg/api/cover?id=' + encodeURIComponent(id), {
            method: 'POST', headers: { 'X-JG': '1', 'Content-Type': f.type || 'application/octet-stream' }, body: f
          });
          const j = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(j.error || 'Caricamento non riuscito.');
          await done();
        } catch (e) { fail(e); }
      };
      const pick = btn('Scegli un file', 'red', () => file.click());
      const useUrl = btn('Usa l’URL', '', async () => {
        if (!url.value.trim()) { url.focus(); return; }
        try { await post('cover_url', { id, url: url.value.trim() }); await done(); } catch (e) { fail(e); }
      });
      const skip = btn(manual ? 'Annulla' : 'No, grazie', '', closeModal);
      const row = el('div', 'row');
      row.append(skip, useUrl, pick);
      body.append(url, err, file, row);
    });
  }

  function renameGame(g) {
    openModal('Rinomina', (body) => {
      const inp = el('input', 'field');
      inp.value = g.name;
      inp.maxLength = 60;
      const err = el('p', 'err');
      err.hidden = true;
      const save = btn('Salva', 'red', async () => {
        try { await post('rename', { id: g.id, name: inp.value }); await loadLibrary(); closeModal(); }
        catch (e) { err.textContent = e.message; err.hidden = false; }
      });
      inp.onkeydown = (e) => { if (e.key === 'Enter') save.click(); };
      const row = el('div', 'row');
      row.append(btn('Annulla', '', closeModal), save);
      body.append(inp, err, row);
      setTimeout(() => { inp.focus(); inp.select(); }, 50);
    });
  }

  function deleteGame(g) {
    openModal('Elimina gioco', (body) => {
      body.append(el('p', 'hint', 'Elimino «' + g.name + '» e tutti i suoi file (' + fmtSize(g.size) + '). Non si può annullare.'));
      const row = el('div', 'row');
      row.append(btn('Annulla', '', closeModal), btn('Elimina', 'red', async () => {
        await post('delete', { id: g.id }).catch(() => {});
        await loadLibrary();
        closeModal();
      }));
      body.append(row);
    });
  }

  /* ------------------------------------------------------------ tool */
  async function openTools() {
    closeSidebar();
    let tools = [];
    try { tools = (await api('tools')).tools; } catch (e) { /* ignora */ }
    openModal('Tool', (body) => {
      body.append(el('p', 'hint', 'I tool per agire dentro i giochi arriveranno presto. I plugin andranno nella cartella tools.'));
      if (tools.length) {
        const ul = el('ul', 'toollist');
        tools.forEach((t) => ul.append(el('li', null, t.name)));
        body.append(ul);
      }
      const row = el('div', 'row');
      row.append(btn('Chiudi', '', closeModal));
      body.append(row);
    });
  }

  /* ------------------------------------------------------------ aggiornamenti */
  function openUpdate() {
    closeSidebar();
    openModal('Aggiornamenti', (body) => {
      const dl = el('dl', 'kv');
      const cur = el('dd', null, '…');
      const lat = el('dd', null, '—');
      dl.append(el('dt', null, 'Versione attuale'), cur, el('dt', null, 'Ultima versione'), lat);
      const msg = el('p', 'hint');
      const repo = el('input', 'field');
      repo.placeholder = 'Repository GitHub (utente/repo)';
      repo.autocomplete = 'off';
      repo.spellcheck = false;
      const row = el('div', 'row');
      const close = btn('Chiudi', '', closeModal);
      const check = btn('Controlla ora', '');
      const apply = btn('Aggiorna', 'red');
      apply.hidden = true;
      row.append(close, check, apply);
      body.append(dl, msg, repo, row);

      function show(r) {
        cur.textContent = r.current;
        lat.textContent = r.latest || '—';
        apply.hidden = !r.newer;
        repo.hidden = !!r.configured && !r.error;
        lat.className = r.newer ? 'new' : (r.latest ? 'good' : '');
        if (!r.configured) msg.textContent = 'Imposta la repository GitHub da cui scaricare gli aggiornamenti (serve un file VERSION nel branch principale).';
        else if (r.error) msg.textContent = r.error;
        else if (r.newer) msg.textContent = 'È disponibile una nuova versione.';
        else msg.textContent = 'Hai l’ultima versione.';
        msg.className = r.error ? 'err' : 'hint';
      }
      async function doCheck() {
        check.disabled = true;
        msg.className = 'hint';
        msg.textContent = 'Controllo in corso…';
        try {
          const val = repo.value.trim();
          if (!repo.hidden && val) await post('config', { update_repo: val });
          show(await api('update/check'));
        } catch (e) { msg.className = 'err'; msg.textContent = e.message; }
        check.disabled = false;
      }
      check.onclick = doCheck;
      apply.onclick = async () => {
        apply.disabled = true;
        msg.className = 'hint';
        msg.textContent = 'Scarico l’aggiornamento…';
        try {
          const r = await post('update/apply');
          msg.className = r.ok ? 'hint good' : 'err';
          msg.textContent = r.message;
          if (r.ok) apply.hidden = true;
        } catch (e) { msg.className = 'err'; msg.textContent = e.message; }
        apply.disabled = false;
      };
      api('config').then((c) => { repo.value = c.update_repo || ''; }).catch(() => {});
      doCheck();
    });
  }

  /* ------------------------------------------------------------ gioco */
  function gameOrigin(g) { return 'http://' + g.id + '.localhost' + (location.port ? ':' + location.port : ''); }

  function play(g) {
    playing = g;
    const path = g.entry.split('/').map(encodeURIComponent).join('/');
    frame.src = gameOrigin(g) + path;
    $('#player').hidden = false;
    $('#sbClosegame').hidden = false;
    document.title = g.name + ' · just game';
    closeSidebar(true);
    setTimeout(focusGame, 300);
  }

  function closeGame() {
    playing = null;
    frame.src = 'about:blank';
    $('#player').hidden = true;
    $('#sbClosegame').hidden = true;
    document.title = 'just game';
    closeSidebar(true);
  }

  function focusGame() { try { frame.focus(); frame.contentWindow.focus(); } catch (e) { /* ignora */ } }

  /* ------------------------------------------------------------ sidebar */
  function sidebarOpen() { return document.body.classList.contains('sb-open'); }
  function openSidebar() {
    document.body.classList.add('sb-open');
    $('#sidebar').setAttribute('aria-hidden', 'false');
    $('#backdrop').hidden = false;
  }
  function closeSidebar(silent) {
    document.body.classList.remove('sb-open');
    $('#sidebar').setAttribute('aria-hidden', 'true');
    $('#backdrop').hidden = true;
    if (!silent && playing) focusGame();
  }
  function toggleSidebar() { sidebarOpen() ? closeSidebar() : openSidebar(); }

  function toggleFullscreen() {
    closeSidebar();
    if (document.fullscreenElement) document.exitFullscreen();
    else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => {});
  }

  async function quitApp() {
    closeSidebar(true);
    try { await post('quit'); } catch (e) { /* il server si sta chiudendo */ }
    document.body.innerHTML = '<main style="display:grid;place-items:center;height:100vh;text-align:center;padding:20px">' +
      '<div><h2 style="font-size:28px;margin-bottom:8px">just game è chiuso</h2><p style="color:#8f8f8f">Puoi chiudere questa finestra.</p></div></main>';
    try { window.close(); } catch (e) { /* ignora */ }
  }

  /* ------------------------------------------------------------ eventi */
  $('#menuBtn').onclick = toggleSidebar;
  $('#fab').onclick = toggleSidebar;
  $('#sbClose').onclick = () => closeSidebar();
  $('#backdrop').onclick = () => closeSidebar();
  $('#sbAdd').onclick = openAdd;
  $('#emptyAdd').onclick = openAdd;
  $('#sbTools').onclick = openTools;
  $('#sbUpdate').onclick = openUpdate;
  $('#sbFull').onclick = toggleFullscreen;
  $('#sbClosegame').onclick = closeGame;
  $('#sbQuit').onclick = quitApp;
  $('#search').oninput = render;

  window.addEventListener('keydown', (e) => {
    if (e.key === 'F10') { e.preventDefault(); toggleSidebar(); return; }
    if (e.key === 'Escape') {
      closeBookMenu();
      if (!modal.hidden) closeModal();
      else if (sidebarOpen()) closeSidebar();
    }
  }, true);

  window.addEventListener('message', (e) => {
    if (!playing || e.origin !== gameOrigin(playing)) return;
    if (e.data && e.data.jg === 'f10') toggleSidebar();
  });

  setInterval(() => { api('ping').catch(() => {}); }, 5000);
  api('ping').catch(() => {});

  loadLibrary().catch((e) => {
    shelf.hidden = true;
    $('#empty').hidden = false;
    $('#empty h2').textContent = 'Impossibile caricare la libreria';
    $('#empty p').textContent = e.message;
  });
})();
