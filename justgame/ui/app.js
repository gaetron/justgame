(function () {
  'use strict';

  const TOKEN = (document.querySelector('meta[name="jg-token"]') || {}).content || '';

  const $ = (s, r) => (r || document).querySelector(s);
  function el(tag, cls, txt) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  async function api(path, opt) {
    const o = Object.assign({}, opt || {});
    o.headers = Object.assign({ 'X-JG': TOKEN }, o.headers || {});
    const r = await fetch('/__jg/api/' + path, o);
    let j = {};
    try { j = await r.json(); } catch (e) { /* risposta vuota */ }
    if (!r.ok) throw new Error(j.error || ('Errore ' + r.status));
    return j;
  }
  const post = (p, b) => api(p, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {})
  });

  const shelvesEl = $('#shelves');
  const frame = $('#frame');
  const modal = $('#modal');
  const box = $('#modalBox');
  let games = [];
  let mods = [];
  let shelves = [];
  let jobs = [];
  let playing = null;
  let jobTimer = null;
  let dragId = null;
  const coverQueue = [];

  function fmtSize(b) {
    if (b > 1073741824) return (b / 1073741824).toFixed(1) + ' GB';
    if (b > 1048576) return (b / 1048576).toFixed(1) + ' MB';
    return Math.max(1, Math.round(b / 1024)) + ' KB';
  }
  function hash(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0; return h; }
  function newId() { return 's' + Math.random().toString(36).slice(2, 8); }
  function shelfName(s, i) { return s.name || ('Mensola ' + (i + 1)); }

  let toastTimer = null;
  function toast(msg, bad) {
    const t = $('#toast');
    t.textContent = msg;
    t.className = 'toast' + (bad ? ' bad' : '');
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 7000 : 4000);
  }

  /* ------------------------------------------------------------ libreria */
  async function loadLibrary() {
    const d = await api('library');
    games = d.games;
    mods = d.mods || [];
    shelves = d.shelves;
    $('#sbVer').textContent = 'v' + d.version;
    render();
  }

  async function saveLayout() {
    try {
      const r = await post('layout', { shelves });
      shelves = r.shelves;
      render();
    } catch (e) { toast(e.message, true); }
  }

  function placeholder(name) { return el('div', 'noc', name); }

  function book(g) {
    const b = el('div', 'book');
    b.tabIndex = 0;
    b.draggable = true;
    b.dataset.id = g.id;
    b.setAttribute('role', 'button');
    b.setAttribute('aria-label', 'Gioca a ' + g.name);
    b.style.setProperty('--h', (238 + hash(g.id) % 34) + 'px');
    const c = el('div', 'cover');
    if (g.cover) {
      const img = new Image();
      img.alt = '';
      img.draggable = false;
      img.src = '/__jg/cover/' + encodeURIComponent(g.id) + '?v=' + g.cover_v;
      img.onerror = () => { img.remove(); c.prepend(placeholder(g.name)); };
      c.append(img);
    } else {
      c.append(placeholder(g.name));
    }
    const t = el('div', 'ttl', g.name);
    t.append(el('small', null, fmtSize(g.size)));
    c.append(t);
    const k = el('button', 'kebab', '⋮');
    k.type = 'button';
    k.draggable = false;
    k.setAttribute('aria-label', 'Opzioni di ' + g.name);
    k.onclick = (ev) => { ev.stopPropagation(); bookMenu(g, k); };
    b.append(c, k);
    b.onclick = () => play(g);
    b.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); play(g); } };
    b.ondragstart = (e) => {
      dragId = g.id;
      e.dataTransfer.setData('text/plain', g.id);
      e.dataTransfer.effectAllowed = 'move';
      setTimeout(() => b.classList.add('dragging'), 0);
    };
    b.ondragend = () => {
      dragId = null;
      document.querySelectorAll('.dragging, .over').forEach((n) => n.classList.remove('dragging', 'over'));
    };
    return b;
  }

  function ghostText(j) {
    if (!(j.est_total > 0)) return 'Avvio…';
    return Math.round(j.progress * 100) + '% · ' + fmtSize(j.bytes) + ' / ~' + fmtSize(j.est_total);
  }

  function setGhostCover(node, j) {
    if (!j.has_cover || node.querySelector('img')) return;
    const c = node.querySelector('.cover');
    const img = new Image();
    img.alt = '';
    img.draggable = false;
    img.onload = () => { const n = c.querySelector('.noc'); if (n) n.remove(); c.prepend(img); };
    img.src = '/__jg/jobcover/' + encodeURIComponent(j.id) + '?v=' + Date.now();
  }

  function ghost(j) {
    const b = el('div', 'book ghost');
    b.dataset.job = j.id;
    b.style.setProperty('--h', '250px');
    const c = el('div', 'cover');
    c.append(placeholder(j.name || '…'));
    const p = el('div', 'gprog');
    const bar = el('div', 'gbar');
    bar.append(el('i'));
    p.append(el('div', 'gname', j.name || 'Download'), bar, el('div', 'gtxt', ghostText(j)));
    c.append(p);
    const x = el('button', 'gcancel', '✕');
    x.type = 'button';
    x.title = 'Annulla il download';
    x.onclick = () => { post('cancel', { job: j.id }).catch(() => {}); x.disabled = true; };
    b.append(c, x);
    b.querySelector('.gbar i').style.width = Math.round(j.progress * 100) + '%';
    setGhostCover(b, j);
    return b;
  }

  function updateGhosts() {
    for (const j of jobs) {
      const n = shelvesEl.querySelector('[data-job="' + j.id + '"]');
      if (!n) { render(); return; }
      n.querySelector('.gname').textContent = j.name || 'Download';
      n.querySelector('.gtxt').textContent = ghostText(j);
      n.querySelector('.gbar i').style.width = Math.round(j.progress * 100) + '%';
      const noc = n.querySelector('.noc');
      if (noc) noc.textContent = j.name || '…';
      setGhostCover(n, j);
    }
  }

  function shelfEl(s, si, map, q) {
    const sec = el('section', 'shelfwrap');
    const head = el('div', 'shead');
    const nm = el('button', 'sname', shelfName(s, si));
    nm.type = 'button';
    nm.title = 'Rinomina la mensola';
    nm.onclick = () => renameShelf(s, si);
    head.append(nm);
    const mk = (label, title, fn) => {
      const b = el('button', 'sbtn', label);
      b.type = 'button';
      b.title = title;
      b.onclick = fn;
      head.append(b);
    };
    if (si > 0) mk('↑', 'Sposta la mensola in alto', () => shiftShelf(si, -1));
    if (si < shelves.length - 1) mk('↓', 'Sposta la mensola in basso', () => shiftShelf(si, 1));
    if (shelves.length > 1) mk('✕', 'Rimuovi la mensola', () => removeShelf(si));
    sec.append(head);

    const grid = el('div', 'shelf');
    grid.dataset.sid = s.id;
    s.games.forEach((id) => {
      const g = map[id];
      if (!g || (q && !g.name.toLowerCase().includes(q))) return;
      grid.append(book(g));
    });
    jobs.forEach((j) => {
      const target = shelves.some((x) => x.id === j.shelf) ? j.shelf : shelves[0].id;
      if (target === s.id) grid.append(ghost(j));
    });

    grid.ondragover = (e) => { if (!dragId) return; e.preventDefault(); grid.classList.add('over'); };
    grid.ondragleave = (e) => { if (!grid.contains(e.relatedTarget)) grid.classList.remove('over'); };
    grid.ondrop = (e) => {
      if (!dragId) return;
      e.preventDefault();
      grid.classList.remove('over');
      let before = null;
      const books = Array.from(grid.querySelectorAll('.book:not(.ghost)')).filter((n) => n.dataset.id !== dragId);
      for (const n of books) {
        const r = n.getBoundingClientRect();
        if (e.clientY < r.top || (e.clientY <= r.bottom && e.clientX < r.left + r.width / 2)) { before = n.dataset.id; break; }
      }
      moveGame(dragId, s.id, before);
    };
    sec.append(grid);
    return sec;
  }

  function render() {
    closeBookMenu();
    const q = ($('#search').value || '').trim().toLowerCase();
    const map = {};
    games.forEach((g) => { map[g.id] = g; });
    const empty = games.length === 0 && jobs.length === 0;
    $('#empty').hidden = !empty;
    shelvesEl.hidden = empty;
    $('#addShelf').hidden = empty;
    shelvesEl.innerHTML = '';
    if (!shelves.length) return;
    shelves.forEach((s, si) => shelvesEl.append(shelfEl(s, si, map, q)));
  }

  /* ------------------------------------------------------------ mensole */
  async function moveGame(id, toId, beforeId) {
    const t = shelves.find((s) => s.id === toId);
    if (!t) return;
    shelves.forEach((s) => { s.games = s.games.filter((x) => x !== id); });
    const i = beforeId ? t.games.indexOf(beforeId) : -1;
    if (i < 0) t.games.push(id); else t.games.splice(i, 0, id);
    render();
    await saveLayout();
  }

  function addShelf() {
    closeSidebar(true);
    shelves.push({ id: newId(), name: '', games: [] });
    render();
    saveLayout();
    window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });
  }

  function shiftShelf(i, d) {
    const j = i + d;
    if (j < 0 || j >= shelves.length) return;
    const t = shelves[i]; shelves[i] = shelves[j]; shelves[j] = t;
    render();
    saveLayout();
  }

  function removeShelf(i) {
    const s = shelves[i];
    const dest = shelves[i === 0 ? 1 : i - 1];
    dest.games = dest.games.concat(s.games);
    shelves.splice(i, 1);
    if (s.games.length) toast('I giochi sono passati in «' + shelfName(dest, shelves.indexOf(dest)) + '»');
    render();
    saveLayout();
  }

  function renameShelf(s, si) {
    openModal('Nome della mensola', (body) => {
      const inp = el('input', 'field');
      inp.value = s.name;
      inp.maxLength = 40;
      inp.placeholder = 'Mensola ' + (si + 1);
      const save = btn('Salva', 'pri', () => { s.name = inp.value.trim(); closeModal(); render(); saveLayout(); });
      inp.onkeydown = (e) => { if (e.key === 'Enter') save.click(); };
      const row = el('div', 'row');
      row.append(btn('Annulla', '', closeModal), save);
      body.append(inp, row);
      setTimeout(() => { inp.focus(); inp.select(); }, 50);
    });
  }

  function moveMenu(g) {
    openModal('Sposta «' + g.name + '»', (body) => {
      body.append(el('p', 'hint', 'Scegli la mensola. Sul computer puoi anche trascinare il libro.'));
      shelves.forEach((s, i) => {
        body.append(btn(shelfName(s, i), 'wide', () => { closeModal(); moveGame(g.id, s.id, null); }));
      });
      body.append(btn('＋ Nuova mensola', 'wide', () => {
        const ns = { id: newId(), name: '', games: [] };
        shelves.push(ns);
        closeModal();
        moveGame(g.id, ns.id, null);
      }));
      const row = el('div', 'row');
      row.append(btn('Annulla', '', closeModal));
      body.append(row);
    });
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
    item('Sposta in un’altra mensola', () => moveMenu(g));
    item('Cambia copertina', () => askCover(g.id, g.name, true));
    item('Rinomina', () => renameGame(g));
    item('Aggiungi mod', () => modsDialog(g));
    item('Elimina', () => deleteGame(g));
    document.body.append(m);
    const r = anchor.getBoundingClientRect();
    const mw = m.offsetWidth, mh = m.offsetHeight;
    m.style.left = Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw)) + 'px';
    m.style.top = Math.max(8, Math.min(innerHeight - mh - 8, r.bottom + 6)) + 'px';
  }
  document.addEventListener('click', (e) => { if (!e.target.closest('.bmenu')) closeBookMenu(); });

  /* ------------------------------------------------------------ modale */
  function openModal(title, build) {
    box.innerHTML = '';
    box.append(el('h2', null, title));
    const body = el('div');
    box.append(body);
    build(body);
    modal.hidden = false;
    document.body.classList.add('modal-open');
  }
  function closeModal() {
    modal.hidden = true;
    box.innerHTML = '';
    document.body.classList.remove('modal-open');
    maybeAskCover();
  }
  modal.addEventListener('mousedown', (e) => { if (e.target === modal) closeModal(); });

  function btn(label, cls, fn) {
    const b = el('button', 'btn' + (cls ? ' ' + cls : ''), label);
    b.type = 'button';
    if (fn) b.onclick = fn;
    return b;
  }

  /* ------------------------------------------------------------ aggiungi gioco (in background) */
  function openAdd() {
    closeSidebar(true);
    openModal('Aggiungi gioco', (body) => {
      body.append(el('p', 'hint', 'Incolla l’URL della pagina del gioco. Il download parte in background: intanto puoi usare la libreria.'));
      const inp = el('input', 'field');
      inp.type = 'url';
      inp.placeholder = 'https://…';
      inp.autocomplete = 'off';
      inp.spellcheck = false;
      const err = el('p', 'err');
      err.hidden = true;
      const go = btn('Scarica', 'pri');
      const row = el('div', 'row');
      row.append(btn('Annulla', '', closeModal), go);
      body.append(inp, err, row);
      setTimeout(() => inp.focus(), 50);
      inp.onkeydown = (e) => { if (e.key === 'Enter') go.click(); };
      go.onclick = async () => {
        const url = inp.value.trim();
        if (!url) { inp.focus(); return; }
        go.disabled = true;
        try {
          await post('add', { url, shelf: shelves.length ? shelves[0].id : '' });
        } catch (e) {
          err.textContent = e.message;
          err.hidden = false;
          go.disabled = false;
          return;
        }
        closeModal();
        toast('Download avviato');
        startJobs(true);
      };
    });
  }

  /* ------------------------------------------------------------ download in background */
  function startJobs(now) {
    if (jobTimer && !now) return;
    clearTimeout(jobTimer);
    jobTimer = setTimeout(tickJobs, now ? 0 : 900);
  }

  async function tickJobs() {
    jobTimer = null;
    let list;
    try { list = (await api('jobs')).jobs; } catch (e) { jobTimer = setTimeout(tickJobs, 2500); return; }
    const prev = jobs.map((j) => j.id).join();
    const running = list.filter((j) => j.state === 'running');
    const finished = list.filter((j) => j.state !== 'running');
    jobs = running;
    let reload = false;
    for (const j of finished) {
      await post('jobs/ack', { id: j.id }).catch(() => {});
      if (j.state === 'done') {
        reload = true;
        toast('«' + j.name + '» scaricato (' + fmtSize(j.bytes) + ')');
        if (j.needs_cover) coverQueue.push({ id: j.game_id, name: j.name });
      } else if (j.state === 'error') {
        reload = true;
        toast('Download non riuscito: ' + (j.error || 'errore sconosciuto'), true);
      } else {
        reload = true;
      }
    }
    if (reload) {
      try { await loadLibrary(); } catch (e) { render(); }
    } else if (running.map((j) => j.id).join() !== prev) {
      render();
    } else {
      updateGhosts();
    }
    maybeAskCover();
    if (running.length) jobTimer = setTimeout(tickJobs, 900);
  }

  /* ------------------------------------------------------------ copertina */
  function maybeAskCover() {
    if (!modal.hidden || playing || !coverQueue.length) return;
    const c = coverQueue.shift();
    askCover(c.id, c.name, false);
  }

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
            method: 'POST', headers: { 'X-JG': TOKEN, 'Content-Type': f.type || 'application/octet-stream' }, body: f
          });
          const j = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(j.error || 'Caricamento non riuscito.');
          await done();
        } catch (e) { fail(e); }
      };
      const pick = btn('Scegli un file', 'pri', () => file.click());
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

  function modsDialog(g0) {
    openModal('Mod · ' + g0.name, (body) => {
      const err = el('p', 'err');
      err.hidden = true;
      const fail = (e) => { err.textContent = e.message; err.hidden = false; };
      const file = el('input');
      file.type = 'file';
      file.accept = '.js,.css';
      file.hidden = true;

      function draw() {
        const g = games.find((x) => x.id === g0.id) || g0;
        const cur = g.mods || [];
        body.innerHTML = '';
        err.hidden = true;

        body.append(el('p', 'mh', 'Mod di questo gioco'));
        const mine = cur.map((id) => mods.find((m) => m.id === id)).filter(Boolean);
        if (!mine.length) {
          body.append(el('p', 'hint', 'Nessuna mod attiva.'));
        } else {
          const list = el('div', 'modlist');
          mine.forEach((m) => {
            const row = el('div', 'modrow');
            const nm = el('span', null, m.name);
            nm.append(el('small', null, m.ext.slice(1).toUpperCase() + ' · ' + fmtSize(m.size)));
            row.append(nm, btn('Rimuovi', '', async () => {
              try { await post('mod/set', { id: g.id, mods: cur.filter((x) => x !== m.id) }); await loadLibrary(); draw(); }
              catch (e) { fail(e); }
            }));
            list.append(row);
          });
          body.append(list);
        }

        body.append(el('p', 'mh', 'Mod già salvate'));
        const free = mods.filter((m) => !cur.includes(m.id));
        if (!free.length) {
          body.append(el('p', 'hint', 'Nessun’altra mod salvata.'));
        } else {
          const sel = el('select', 'field');
          free.forEach((m) => {
            const o = el('option', null, m.name + ' (' + m.ext.slice(1) + ', ' + fmtSize(m.size) + ')');
            o.value = m.id;
            sel.append(o);
          });
          body.append(sel, btn('Aggiungi la mod selezionata', 'pri', async () => {
            try { await post('mod/set', { id: g.id, mods: cur.concat(sel.value) }); await loadLibrary(); draw(); }
            catch (e) { fail(e); }
          }));
        }

        body.append(el('p', 'mh', 'Carica una nuova mod'));
        body.append(el('p', 'hint', 'File .js o .css. Viene salvata, parte ogni volta che apri il gioco e potrai riusarla su altri giochi.'));
        body.append(btn('Scegli un file…', '', () => file.click()), file, err);
        const row = el('div', 'row');
        row.append(btn('Chiudi', '', closeModal));
        body.append(row);
      }

      file.onchange = async () => {
        const f = file.files[0];
        file.value = '';
        if (!f) return;
        try {
          const r = await fetch('/__jg/api/mod/upload?id=' + encodeURIComponent(g0.id) + '&name=' + encodeURIComponent(f.name), {
            method: 'POST', headers: { 'X-JG': TOKEN, 'Content-Type': 'application/octet-stream' }, body: f
          });
          const j = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(j.error || 'Caricamento non riuscito.');
          await loadLibrary();
          draw();
          toast('Mod «' + j.mod.name + '» aggiunta');
        } catch (e) { fail(e); }
      };
      draw();
    });
  }

  function renameGame(g) {
    openModal('Rinomina', (body) => {
      const inp = el('input', 'field');
      inp.value = g.name;
      inp.maxLength = 60;
      const err = el('p', 'err');
      err.hidden = true;
      const save = btn('Salva', 'pri', async () => {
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
      row.append(btn('Annulla', '', closeModal), btn('Elimina', 'pri', async () => {
        await post('delete', { id: g.id }).catch(() => {});
        await loadLibrary();
        closeModal();
      }));
      body.append(row);
    });
  }

  /* ------------------------------------------------------------ tool */
  async function openTools() {
    closeSidebar(true);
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
    closeSidebar(true);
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
      const check = btn('Controlla ora', '');
      const apply = btn('Aggiorna', 'pri');
      apply.hidden = true;
      row.append(btn('Chiudi', '', closeModal), check, apply);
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

  /* ------------------------------------------------------------ salvataggi: ripristino da disco */
  function b64ToBuf(b) {
    const s = atob(b), u = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
    return u.buffer;
  }
  function dec(x) {
    if (x === null || typeof x !== 'object') return x;
    switch (x.$) {
      case 'undef': return undefined;
      case 'num': return Number(x.d);
      case 'date': return new Date(x.d);
      case 'ab': return b64ToBuf(x.d);
      case 'ta': { const buf = b64ToBuf(x.d); return x.t === 'DataView' ? new DataView(buf) : new window[x.t](buf); }
      case 'blob': return new Blob([b64ToBuf(x.d)], { type: x.type });
      case 'a': return x.d.map(dec);
      case 'o': { const o = {}; for (const k of Object.keys(x.d)) o[k] = dec(x.d[k]); return o; }
      default: return null;
    }
  }
  function delDb(name) {
    return new Promise((res) => {
      const rq = indexedDB.deleteDatabase(name);
      rq.onsuccess = rq.onerror = rq.onblocked = () => res();
      setTimeout(res, 4000);
    });
  }
  function restoreDb(d) {
    return new Promise((resolve, reject) => {
      const rq = indexedDB.open(d.name, d.version);
      rq.onupgradeneeded = () => {
        const db = rq.result;
        for (const s of d.stores) {
          const st = db.createObjectStore(s.name, { keyPath: s.keyPath, autoIncrement: s.autoIncrement });
          for (const ix of s.indexes) st.createIndex(ix.name, ix.keyPath, { unique: ix.unique, multiEntry: ix.multiEntry });
        }
      };
      rq.onerror = () => reject(rq.error);
      rq.onsuccess = () => {
        const db = rq.result;
        if (!d.stores.length) { db.close(); resolve(); return; }
        const tx = db.transaction(d.stores.map((s) => s.name), 'readwrite');
        for (const s of d.stores) {
          const st = tx.objectStore(s.name);
          for (const rec of s.records) {
            if (st.keyPath !== null) st.put(dec(rec[1])); else st.put(dec(rec[1]), dec(rec[0]));
          }
        }
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = tx.onabort = () => { db.close(); reject(tx.error); };
      };
    });
  }
  // Ripristina i salvataggi del gioco (da games/<id>/saves/) nella memoria del browser prima di aprirlo.
  // Se il gioco non ha ancora salvataggi su disco, non tocca nulla.
  async function prepareSaves(gid) {
    const r = await fetch('/play/' + encodeURIComponent(gid) + '/__jg/save', { cache: 'no-store' });
    if (!r.ok) return;
    const snap = await r.json();
    if (!snap || snap.v !== 1) return;
    localStorage.clear();
    sessionStorage.clear();
    if (indexedDB.databases) {
      for (const db of await indexedDB.databases()) { if (db.name) await delDb(db.name); }
    }
    for (const k of Object.keys(snap.ls || {})) localStorage.setItem(k, snap.ls[k]);
    for (const d of (snap.idb || [])) {
      try { await restoreDb(d); } catch (e) { console.error('ripristino', d.name, e); }
    }
  }

  async function play(g) {
    // stessa finestra: il gioco e la libreria hanno la stessa origine (/play/<id>/)
    try { await prepareSaves(g.id); } catch (e) { console.error('salvataggi', e); }
    location.href = '/play/' + encodeURIComponent(g.id) + g.entry.split('/').map(encodeURIComponent).join('/');
  }

  function closeGame() {
    playing = null;
    frame.src = 'about:blank';
    $('#player').hidden = true;
    $('#sbClosegame').hidden = true;
    document.title = 'just game';
    closeSidebar(true);
    maybeAskCover();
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
  $('#sbShelf').onclick = addShelf;
  $('#addShelf').onclick = addShelf;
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
    shelvesEl.hidden = true;
    $('#addShelf').hidden = true;
    $('#empty').hidden = false;
    $('#empty h2').textContent = 'Impossibile caricare la libreria';
    $('#empty p').textContent = e.message;
  }).then(() => startJobs(true));
})();
