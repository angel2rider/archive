// ==UserScript==
// @name         HDHub4u Timer Bypass
// @namespace    hdhub4u.bypass.local
// @version      2.1.0
// @description  Skips hubdrive/hubcloud/greenmotors timers and resolves direct download links in parallel on HDHub4u movie pages
// @author       local
// @include      *://*hdhub4u*/*
// @include      *://hdhub4u.*/*
// @include      *://*.hdhub4u.*/*
// @include      *://*hubdrive*/file/*
// @include      *://*hubcloud*/drive/*
// @noframes
// @connect      *
// @connect      hubdrive.blog
// @connect      hubcdn.club
// @connect      hubcloud.mov
// @connect      gamerxyt.com
// @connect      hblinks.lol
// @grant        GM_xmlhttpRequest
// @grant        GM.xmlHttpRequest
// @grant        GM_setClipboard
// @grant        GM.setClipboard
// @grant        GM_addStyle
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  /* ------------------------------------------------------------------ *
   *  HDHub4u timer bypass (parallel)
   *
   *  movie page -> hubdrive / hubcdn / greenmotors
   *             -> hubcloud.mov/drive/<id>   (timer)
   *             -> gamerxyt.com/hubcloud.php (timer)
   *             -> direct link
   *
   *  Speed strategy:
   *   - every quality resolves concurrently (pool of 6)
   *   - archive search starts the moment the page loads
   *   - identical URLs are fetched once (promise cache)
   *   - archive candidates are probed in parallel waves
   *   - no artificial delays
   * ------------------------------------------------------------------ */

  const HBLINKS_API = 'https://hblinks.lol/wp-json/wp/v2/search';
  const QUALITY_RE = /\d{3,4}p|\b4k\b|2160p/i;
  const HOST_RE = /hubdrive|hubcdn|greenmotors|hubcloud|gamerxyt/i;
  const MAX_PARALLEL = 6;

  /* ------------------------------------------------------------ network */

  // url -> Promise<responseText>. Dedupes every repeated fetch and keeps
  // responses warm for the lifetime of the page.
  const httpCache = new Map();

  function gmRequest(opts) {
    return new Promise((resolve, reject) => {
      const api =
        typeof GM_xmlhttpRequest === 'function' ? GM_xmlhttpRequest :
        (typeof GM !== 'undefined' && typeof GM.xmlHttpRequest === 'function') ? GM.xmlHttpRequest :
        null;
      if (!api) return reject(new Error('GM_xmlhttpRequest is not available'));

      api({
        method: opts.method || 'GET',
        url: opts.url,
        headers: opts.headers || {},
        data: opts.data,
        timeout: opts.timeout || 30000,
        onload: (res) => resolve(res),
        onerror: () => reject(new Error('Network error: ' + opts.url)),
        ontimeout: () => reject(new Error('Timeout: ' + opts.url)),
      });
    });
  }

  function getText(url, headers) {
    if (httpCache.has(url)) return httpCache.get(url);
    const p = gmRequest({ url, headers })
      .then((res) => {
        if (res.status < 200 || res.status >= 400) {
          throw new Error('HTTP ' + res.status + ': ' + url);
        }
        return res.responseText || '';
      })
      .catch((e) => {
        httpCache.delete(url);
        throw e;
      });
    httpCache.set(url, p);
    return p;
  }

  async function getJson(url) {
    return JSON.parse(await getText(url));
  }

  function copyText(text) {
    if (typeof GM_setClipboard === 'function') return GM_setClipboard(text);
    if (typeof GM !== 'undefined' && typeof GM.setClipboard === 'function') return GM.setClipboard(text);
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
  }

  /* ----------------------------------------------------------- scheduler */

  // Run `worker` over every item with at most `limit` in flight.
  async function pool(items, limit, worker) {
    const results = new Array(items.length);
    let next = 0;
    const run = async () => {
      while (next < items.length) {
        const i = next++;
        results[i] = await worker(items[i], i);
      }
    };
    await Promise.all(
      Array.from({ length: Math.min(limit, items.length) }, () => run())
    );
    return results;
  }

  /* ------------------------------------------------------------- parsing */
  const parser = new DOMParser();

  function parseHtml(html) {
    return parser.parseFromString(html || '', 'text/html');
  }

  function decodeEntities(s) {
    const ta = document.createElement('textarea');
    ta.innerHTML = s || '';
    return ta.value;
  }

  function nodeText(node) {
    return decodeEntities((node.textContent || '').replace(/\s+/g, ' ').trim());
  }

  function firstMatch(re, text) {
    const m = (text || '').match(re);
    return m ? (m[1] || m[0]) : null;
  }

  function normalizeTitle(t) {
    t = decodeEntities(t || '');
    // drop icon-font glyphs in the private-use area and any left-over entities
    t = t.replace(/[\uE000-\uF8FF]/g, ' ');
    t = t.replace(/&#x[0-9a-f]+;/gi, ' ');
    t = t.split('[')[0];
    t = t.replace(/\b(WEB-DL|WEBRip|DS4K|HDRip|BluRay|HDTC|Full Movie)\b/gi, '');
    t = t.replace(/\s+/g, ' ').trim();
    const m = t.match(/^(.+?\b(?:19|20)\d{2})/);
    if (m) t = m[1];
    return t.replace(/[\s(\-:]+$/, '').trim();
  }

  function qualityRes(text) {
    const t = (text || '').toLowerCase();
    if (/2160/.test(t)) return '2160';
    if (/\b4k\b/.test(t)) return '2160';
    for (const r of ['1080', '720', '480', '360']) {
      if (t.includes(r)) return r;
    }
    return null;
  }

  const SIZE_MULT = { TB: 1024 ** 4, GB: 1024 ** 3, MB: 1024 ** 2, KB: 1024 };

  function parseSize(text) {
    const m = (text || '').match(/(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB)/i);
    if (!m) return null;
    return parseFloat(m[1]) * SIZE_MULT[m[2].toUpperCase()];
  }

  function hubcloudSize(html) {
    const m = (html || '').match(/File Size[^0-9]{0,80}([\d.]+)\s*(TB|GB|MB|KB)/i);
    if (!m) return null;
    return parseFloat(m[1]) * SIZE_MULT[m[2].toUpperCase()];
  }

  function extractFinalLinks(html) {
    const doc = parseHtml(html);
    const out = [];
    doc.querySelectorAll('a[href]').forEach((a) => {
      const m = nodeText(a).match(/Download\s*\[([^\]]+)\]/i);
      if (!m) return;
      let url = a.getAttribute('href') || '';
      url = url.replace(/&amp;/g, '&');
      if (!/^https?:/i.test(url)) return;
      if (!/(r2\.cloudflarestorage\.com|r2\.dev|pixeldrain|fuckingfast|pixel\.hubcloud|t3dl\.php|drive\.google)/i.test(url)) return;
      out.push({ name: m[1].trim(), url });
    });
    const seen = new Set();
    return out.filter((l) => (seen.has(l.url) ? false : (seen.add(l.url), true)));
  }

  function extractHubcloudUrl(html) {
    return firstMatch(/(https:\/\/hubcloud\.[a-z.]+\/drive\/[a-zA-Z0-9]+)/, html);
  }

  function extractGenerateUrl(html) {
    return firstMatch(/(https:\/\/gamerxyt\.com\/hubcloud\.php\?[^"'\s<]+)/, html)?.replace(/&amp;/g, '&') || null;
  }

  /* -------------------------------------------------------- resolution */

  // hubcloud URL -> { gen, size }. The page HTML itself is cached.
  async function hubcloudInfo(hubUrl) {
    const html = await getText(hubUrl);
    const gen = extractGenerateUrl(html);
    const size = hubcloudSize(html);
    if (!gen && /r2\.cloudflarestorage|pixeldrain/i.test(html)) {
      return { gen: hubUrl, size };
    }
    return { gen, size };
  }

  async function resolveGenerate(gen) {
    if (!gen) return [];
    return extractFinalLinks(await getText(gen));
  }

  async function resolveHubcloud(hubUrl) {
    const info = await hubcloudInfo(hubUrl);
    if (!info.gen) throw new Error('no generate link on hubcloud page');
    return resolveGenerate(info.gen);
  }

  async function searchArchives(query) {
    const url = HBLINKS_API + '?search=' + encodeURIComponent(query) + '&per_page=40';
    const data = await getJson(url);
    return (data || [])
      .map((i) => ({ title: decodeEntities(i.title || '').trim(), url: i.url }))
      .filter((i) => i.url);
  }

  function rankArchives(candidates, label) {
    const wantRes = qualityRes(label);
    const want10 = /10bit/i.test(label);
    const wantX264 = /x264/i.test(label);
    const scored = [];

    for (const c of candidates) {
      const t = c.title.toLowerCase();
      const res = qualityRes(t);
      if (wantRes && res && res !== wantRes) continue;

      let score = 0;
      if (wantRes && res === wantRes) score += 10;
      if (want10 && t.includes('10bit')) score += 5;
      if (!want10 && !t.includes('10bit')) score += 2;
      if (wantX264 && !t.includes('10bit')) score += 3;
      if (!wantX264 && t.includes('10bit') && !want10) score -= 1;
      scored.push({ score, c });
    }

    scored.sort((a, b) => b.score - a.score);
    return scored.filter((s) => s.score > 0).map((s) => s.c);
  }

  // One archive mirror page -> { cand, hub, gen, size } (or null).
  async function probeArchive(cand) {
    const hub = extractHubcloudUrl(await getText(cand.url));
    if (!hub) return null;
    const info = await hubcloudInfo(hub);
    if (!info.gen) return null;
    return { cand, hub, gen: info.gen, size: info.size };
  }

  async function resolveViaArchive(movieTitle, label, archiveCache) {
    if (!archiveCache.has(movieTitle)) {
      const p = searchArchives(normalizeTitle(movieTitle)).catch((e) => {
        archiveCache.delete(movieTitle);
        throw e;
      });
      archiveCache.set(movieTitle, p);
    }

    const ranked = rankArchives(await archiveCache.get(movieTitle), label);
    if (!ranked.length) return { method: null, links: [] };

    // Probe the best 3 candidates concurrently, then pick the first that
    // matches the expected size (the label carries it, e.g. "[1.3GB]").
    const expected = parseSize(label);
    const probed = (
      await Promise.all(ranked.slice(0, 3).map((c) => probeArchive(c).catch(() => null)))
    ).filter(Boolean);
    if (!probed.length) return { method: null, links: [] };

    let chosen = null;
    if (expected) {
      chosen = probed.find((p) => p.size && Math.abs(p.size - expected) / expected <= 0.2) || null;
    }
    if (!chosen) chosen = probed[0];

    const links = await resolveGenerate(chosen.gen);
    return { method: 'archive: ' + chosen.cand.title, links };
  }

  async function resolveOption(movieTitle, opt, archiveCache) {
    const host = opt.server;

    if (/hubdrive/i.test(host)) {
      const hub = extractHubcloudUrl(await getText(opt.href));
      if (hub) return { method: 'hubdrive', links: await resolveHubcloud(hub) };
    }

    if (/hubcloud/i.test(host)) {
      return { method: 'hubcloud', links: await resolveHubcloud(opt.href) };
    }

    if (/hubcdn/i.test(host)) {
      try {
        const hub = extractHubcloudUrl(await getText(opt.href));
        if (hub) return { method: 'hubcdn', links: await resolveHubcloud(hub) };
      } catch (e) {
        console.warn('[HDHub4u bypass] hubcdn direct failed:', e);
      }
    }

    return resolveViaArchive(movieTitle, opt.label, archiveCache);
  }

  /* --------------------------------------------------------------- state */
  const state = {
    title: '',
    options: [],
    archiveCache: new Map(), // movie title -> Promise<[{title,url}]>
    resolving: false,
    rows: new Map(),
  };

  function parseMoviePage() {
    const h1 = document.querySelector('h1');
    const title = h1 ? nodeText(h1) : document.title;

    const options = [];
    document.querySelectorAll('a[href]').forEach((a) => {
      const label = nodeText(a);
      if (!QUALITY_RE.test(label)) return;

      const href = a.href;
      if (!HOST_RE.test(href)) return;
      if (options.some((o) => o.href === href)) return;

      let server = '';
      try { server = new URL(href).hostname; } catch (e) { return; }

      options.push({ label, href, server });
    });

    return { title, options };
  }

  /* ------------------------------------------------------------------ UI */
  const STYLE = `
    #hdb-panel {
      position: fixed; right: 18px; bottom: 18px; z-index: 2147483000;
      width: min(560px, 92vw); max-height: 78vh; display: flex; flex-direction: column;
      background: linear-gradient(180deg, #121722 0%, #0f131b 100%);
      color: #e7ebf3; border: 1px solid #2a3242; border-radius: 14px;
      box-shadow: 0 18px 50px rgba(0,0,0,.6), inset 0 1px 0 rgba(255,255,255,.04);
      font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      overflow: hidden;
    }
    #hdb-panel.hdb-hidden { display: none; }
    .hdb-head {
      display: flex; align-items: center; gap: 8px; padding: 10px 12px 8px;
      background: rgba(20, 26, 37, .9); border-bottom: 1px solid #222a38;
      cursor: grab; user-select: none; flex: 0 0 auto;
    }
    .hdb-head:active { cursor: grabbing; }
    .hdb-brand { flex: 1; min-width: 0; }
    .hdb-name { display: flex; align-items: center; gap: 7px; font-weight: 700; font-size: 13px; letter-spacing: .2px; }
    .hdb-logo {
      width: 18px; height: 18px; border-radius: 5px; flex: 0 0 auto;
      background: linear-gradient(135deg, #8b5cf6, #6d28d9);
      box-shadow: 0 0 12px rgba(139, 92, 246, .45);
      display: inline-flex; align-items: center; justify-content: center;
      color: #fff; font-size: 10px; font-weight: 800;
    }
    .hdb-sub {
      margin-top: 2px; color: #8b97ab; font-size: 10.5px; white-space: nowrap;
      overflow: hidden; text-overflow: ellipsis;
    }
    .hdb-head-actions { display: flex; gap: 5px; flex: 0 0 auto; }
    .hdb-btn {
      appearance: none; border: 1px solid #313b4e; background: #1b2331; color: #cdd6e5;
      border-radius: 7px; padding: 4px 9px; font-size: 11.5px; line-height: 1.3;
      cursor: pointer; transition: background .15s, border-color .15s;
    }
    .hdb-btn:hover { background: #243046; border-color: #43516b; }
    .hdb-btn.hdb-icon { width: 26px; padding: 4px 0; text-align: center; }
    .hdb-btn.hdb-copy { color: #9fe3b0; border-color: #2c4a37; background: #14251b; }
    .hdb-btn.hdb-copy:hover { background: #1b3426; }
    .hdb-btn.hdb-aria { color: #ffd699; border-color: #4a3d2a; background: #241d12; }
    .hdb-btn.hdb-aria:hover { background: #332917; }
    .hdb-btn.hdb-open { color: #9fc7ff; border-color: #2c3d55; background: #141d2b; }
    .hdb-btn.hdb-open:hover { background: #1a2940; }
    .hdb-body { padding: 10px 12px 12px; overflow: auto; }
    .hdb-opt {
      border: 1px solid #232c3c; border-radius: 11px; margin-bottom: 9px;
      overflow: hidden; background: rgba(17, 22, 32, .55);
    }
    .hdb-opt:last-child { margin-bottom: 0; }
    .hdb-opt-head {
      display: flex; align-items: center; gap: 8px; padding: 8px 10px;
      background: #151b26; border-bottom: 1px solid #232c3c;
      cursor: pointer; user-select: none;
    }
    .hdb-opt-head:hover { background: #182030; }
    .hdb-chev { flex: 0 0 auto; width: 12px; color: #6f7f98; font-size: 10px; transition: transform .15s; }
    .hdb-opt.hdb-collapsed .hdb-chev { transform: rotate(-90deg); }
    .hdb-opt.hdb-collapsed .hdb-links,
    .hdb-opt.hdb-collapsed .hdb-status { display: none; }
    .hdb-label { font-weight: 600; font-size: 12.5px; flex: 1; word-break: break-word; }
    .hdb-badge {
      flex: 0 0 auto; font-size: 10px; text-transform: uppercase; letter-spacing: .4px;
      color: #8ea2c0; background: #1c2536; border: 1px solid #2c3850;
      border-radius: 20px; padding: 1px 8px;
    }
    .hdb-time {
      flex: 0 0 auto; font-size: 10.5px; color: #6f7f98;
      font-variant-numeric: tabular-nums; min-width: 36px; text-align: right;
    }
    .hdb-status { padding: 7px 10px 8px 30px; font-size: 11.5px; color: #8b97ab; position: relative; }
    .hdb-status::before {
      content: ''; position: absolute; left: 13px; top: 11px; width: 8px; height: 8px;
      border-radius: 50%; background: #5b6a84;
    }
    .hdb-status.hdb-busy::before { background: #8b5cf6; animation: hdb-pulse 1s ease-in-out infinite; }
    .hdb-status.hdb-ok { color: #7fd59a; }
    .hdb-status.hdb-ok::before { background: #34d399; }
    .hdb-status.hdb-err { color: #ff9b9b; }
    .hdb-status.hdb-err::before { background: #f87171; }
    @keyframes hdb-pulse { 0%, 100% { opacity: .35; transform: scale(.85); } 50% { opacity: 1; transform: scale(1.1); } }
    .hdb-links { padding: 0 10px 8px; }
    .hdb-link {
      display: flex; align-items: center; gap: 6px; padding: 5px 0;
      border-top: 1px solid #1d2533; font-size: 11.5px;
    }
    .hdb-srv {
      flex: 0 0 auto; min-width: 100px; max-width: 120px; font-weight: 600;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      color: #b9c6da; font-size: 11px;
    }
    .hdb-srv.srv-r2 { color: #6ee7a8; }
    .hdb-srv.srv-pxl { color: #7dd3fc; }
    .hdb-srv.srv-t3 { color: #fcd34d; }
    .hdb-srv.srv-10g { color: #c4b5fd; }
    .hdb-srv.srv-buzz { color: #f0abfc; }
    .hdb-url {
      flex: 1; min-width: 0; color: #6f7f98; overflow: hidden;
      text-overflow: ellipsis; white-space: nowrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 10.5px;
    }
    .hdb-actions { display: flex; gap: 4px; flex: 0 0 auto; }
    .hdb-foot {
      padding: 7px 12px 9px; border-top: 1px solid #222a38; color: #64748b;
      font-size: 10.5px; display: flex; align-items: center; gap: 6px;
    }
    .hdb-foot .hdb-kbd {
      background: #1b2331; border: 1px solid #313b4e; border-radius: 5px;
      padding: 0 5px; font-size: 10px; color: #9aa8bd;
    }
    #hdb-fab {
      position: fixed; right: 18px; bottom: 18px; z-index: 2147483000;
      display: none; align-items: center; gap: 7px; padding: 9px 14px;
      background: linear-gradient(135deg, #8b5cf6, #6d28d9); color: #fff;
      border: 0; border-radius: 999px; cursor: pointer;
      font: 600 12.5px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      box-shadow: 0 10px 30px rgba(109,40,217,.55);
    }
    #hdb-fab.show { display: inline-flex; }
    #hdb-fab:hover { filter: brightness(1.1); }
  `;

  function installStyle() {
    if (typeof GM_addStyle === 'function') {
      GM_addStyle(STYLE);
    } else {
      const s = document.createElement('style');
      s.textContent = STYLE;
      document.head.appendChild(s);
    }
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  let refs = null; // { panel, body, sub, fab }

  function buildPanel() {
    const panel = el('div');
    panel.id = 'hdb-panel';

    const head = el('div', 'hdb-head');
    const brand = el('div', 'hdb-brand');
    const name = el('div', 'hdb-name');
    name.append(el('span', 'hdb-logo', 'H'), document.createTextNode('HDHub4u Direct Links'));
    const sub = el('div', 'hdb-sub', 'timers & redirects bypassed · starting…');
    brand.append(name, sub);

    const actions = el('div', 'hdb-head-actions');

    const refresh = el('button', 'hdb-btn hdb-icon', '⟳');
    refresh.title = 'Re-resolve everything';
    refresh.addEventListener('click', (e) => {
      e.stopPropagation();
      httpCache.clear();
      run(true);
    });

    const min = el('button', 'hdb-btn hdb-icon', '–');
    min.title = 'Minimize';
    min.addEventListener('click', (e) => {
      e.stopPropagation();
      minimize();
    });

    actions.append(refresh, min);
    head.append(brand, actions);
    makeDraggable(panel, head);

    const body = el('div', 'hdb-body');
    const foot = el('div', 'hdb-foot');
    foot.append(
      document.createTextNode('greenmotors mediator skipped · mirrored by'),
      el('span', 'hdb-kbd', 'hblinks.lol')
    );

    panel.append(head, body, foot);

    const fab = el('button');
    fab.id = 'hdb-fab';
    fab.textContent = 'HDHub4u links';
    fab.addEventListener('click', () => restore());

    document.body.append(panel, fab);
    refs = { panel, body, sub, fab };
    return refs;
  }

  function minimize() {
    refs.panel.classList.add('hdb-hidden');
    refs.fab.classList.add('show');
  }

  function restore() {
    refs.fab.classList.remove('show');
    refs.panel.classList.remove('hdb-hidden');
  }

  function makeDraggable(panel, handle) {
    let sx = 0, sy = 0, ox = 0, oy = 0, dragging = false;

    handle.addEventListener('mousedown', (e) => {
      if (e.target.closest('button')) return;
      dragging = true;
      const rect = panel.getBoundingClientRect();
      sx = e.clientX; sy = e.clientY;
      ox = rect.left; oy = rect.top;
      panel.style.right = 'auto';
      panel.style.bottom = 'auto';
      panel.style.left = rect.left + 'px';
      panel.style.top = rect.top + 'px';
      e.preventDefault();
    });

    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const maxX = window.innerWidth - panel.offsetWidth - 4;
      const maxY = window.innerHeight - 40;
      const x = Math.max(4, Math.min(maxX, ox + e.clientX - sx));
      const y = Math.max(4, Math.min(maxY, oy + e.clientY - sy));
      panel.style.left = x + 'px';
      panel.style.top = y + 'px';
    });

    window.addEventListener('mouseup', () => { dragging = false; });
  }

  function optionRow(opt) {
    const wrap = el('div', 'hdb-opt');

    const head = el('div', 'hdb-opt-head');
    const chev = el('span', 'hdb-chev', '▾');
    const time = el('span', 'hdb-time', '');
    head.append(chev, el('span', 'hdb-label', opt.label), el('span', 'hdb-badge', opt.server), time);
    head.addEventListener('click', () => wrap.classList.toggle('hdb-collapsed'));

    const status = el('div', 'hdb-status hdb-busy', 'resolving');
    const links = el('div', 'hdb-links');
    wrap.append(head, status, links);
    refs.body.appendChild(wrap);

    const row = { wrap, status, links, time };
    state.rows.set(opt.href, row);
    return row;
  }

  function serverClass(name) {
    const n = name.toLowerCase();
    if (n.includes('fsl')) return 'srv-r2';
    if (n.includes('pixel')) return 'srv-pxl';
    if (n.includes('t3')) return 'srv-t3';
    if (n.includes('10gbps')) return 'srv-10g';
    if (n.includes('buzz')) return 'srv-buzz';
    return '';
  }

  function flash(btn, text) {
    const orig = btn.dataset.orig || btn.textContent;
    btn.dataset.orig = orig;
    btn.textContent = text;
    setTimeout(() => { btn.textContent = orig; }, 1200);
  }

  function renderLinks(row, result, elapsedMs) {
    row.links.textContent = '';
    row.time.textContent = (elapsedMs / 1000).toFixed(2) + 's';

    if (!result.links || !result.links.length) {
      row.status.className = 'hdb-status hdb-err';
      row.status.textContent = 'no direct links found';
      return;
    }

    row.status.className = 'hdb-status hdb-ok';
    row.status.textContent =
      'resolved via ' + result.method + ' · ' + result.links.length + ' server(s)';

    result.links.forEach((link) => {
      const line = el('div', 'hdb-link');
      line.append(el('span', 'hdb-srv ' + serverClass(link.name), link.name));
      const url = el('span', 'hdb-url', link.url);
      url.title = link.url;
      line.appendChild(url);

      const actions = el('div', 'hdb-actions');

      const open = el('button', 'hdb-btn hdb-open hdb-icon', '↗');
      open.title = 'Open in a new tab';
      open.addEventListener('click', () => window.open(link.url, '_blank', 'noopener'));
      actions.appendChild(open);

      const copy = el('button', 'hdb-btn hdb-copy hdb-icon', '⧉');
      copy.title = 'Copy the direct URL';
      copy.addEventListener('click', () => { copyText(link.url); flash(copy, '✓'); });
      actions.appendChild(copy);

      const aria = el('button', 'hdb-btn hdb-aria', 'aria2');
      aria.title = 'Copy an aria2c command for this link';
      aria.addEventListener('click', () => {
        copyText('aria2c -x16 -s16 -k1M --continue=true --file-allocation=none -d downloads "' + link.url + '"');
        flash(aria, '✓');
      });
      actions.appendChild(aria);

      line.appendChild(actions);
      row.links.appendChild(line);
    });
  }

  /* ---------------------------------------------------------------- main */
  async function run(force) {
    if (state.resolving) return;
    state.resolving = true;
    const t0 = performance.now();

    if (force) {
      state.rows.clear();
      refs.body.textContent = '';
      state.options.forEach((opt) => optionRow(opt));
    }

    await pool(state.options, MAX_PARALLEL, async (opt) => {
      const row = state.rows.get(opt.href);
      const start = performance.now();
      row.status.className = 'hdb-status hdb-busy';
      row.status.textContent = 'resolving';
      row.links.textContent = '';
      try {
        const result = await resolveOption(state.title, opt, state.archiveCache);
        renderLinks(row, result, performance.now() - start);
      } catch (e) {
        console.warn('[HDHub4u bypass]', opt.href, e);
        row.status.className = 'hdb-status hdb-err';
        row.status.textContent = 'error: ' + (e && e.message ? e.message : e);
        row.time.textContent = ((performance.now() - start) / 1000).toFixed(2) + 's';
      }
    });

    const total = ((performance.now() - t0) / 1000).toFixed(2);
    refs.sub.textContent = `all ${state.options.length} qualities resolved in ${total}s`;
    state.resolving = false;
  }

  async function runPageMode() {
    const opt = {
      label: document.title || location.hostname,
      href: location.href,
      server: location.hostname,
    };
    state.options = [opt];
    state.title = document.title;
    optionRow(opt);

    const row = state.rows.get(opt.href);
    const start = performance.now();

    try {
      let links;
      if (/hubdrive/i.test(location.hostname)) {
        const hub = extractHubcloudUrl(await getText(location.href));
        if (!hub) throw new Error('no hubcloud link on page');
        links = await resolveHubcloud(hub);
      } else {
        links = await resolveHubcloud(location.href);
      }
      renderLinks(row, { method: location.hostname, links }, performance.now() - start);
      refs.sub.textContent = `resolved in ${((performance.now() - start) / 1000).toFixed(2)}s`;
    } catch (e) {
      row.status.className = 'hdb-status hdb-err';
      row.status.textContent = 'error: ' + e.message;
    }
  }

  function boot() {
    // never run inside iframes (the site embeds a slider iframe)
    if (window.top !== window.self) return;
    // never build a second panel (double injection / SPA re-run)
    if (document.getElementById('hdb-panel')) return;

    const onMoviePage = /hdhub4u/i.test(location.hostname);
    const onServerPage = /hubdrive|hubcloud/i.test(location.hostname);

    if (onMoviePage) {
      const { title, options } = parseMoviePage();
      if (options.length) {
        installStyle();
        buildPanel();
        state.title = title;
        state.options = options;

        // Warm the archive search immediately, in parallel with the
        // hubdrive chains (only used by greenmotors options).
        const warm = searchArchives(normalizeTitle(title)).catch(() => null);
        state.archiveCache.set(title, warm);
        warm.then((r) => { if (!r) state.archiveCache.delete(title); });

        options.forEach((opt) => optionRow(opt));
        run(false);
        return;
      }
    }

    if (onServerPage) {
      installStyle();
      buildPanel();
      runPageMode();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(boot, 300), { once: true });
  } else {
    setTimeout(boot, 300);
  }
})();
