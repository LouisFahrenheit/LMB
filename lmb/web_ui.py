import asyncio
import hashlib
import json
from lmb.library import get_album_art_bytes, search_tracks
from lmb.player import get_latest_spectrum

_WEB_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Local Music Bot</title>
<style>
  :root{
    --bg:#242424;
    --panel:#2b2b2b;
    --card:#313131;
    --ctrl:#3c3c3c;
    --ctrl-hover:#4a4a4a;
    --border:#424242;
    --acc:#2196F3;
    --acc-bright:#42A5F5;
    --acc-dark:#0961aa;
    --acc-dark-hover:#1e88e5;
    --green:#00802b;
    --green-text:#81c784;
    --red:#c2160a;
    --red-hover:#e02416;
    --txt:#ececec;
    --txt-dim:#9e9e9e;
  }
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{height:100%;background:var(--bg);color:var(--txt);font-family:'Segoe UI',system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}
  ::-webkit-scrollbar{width:8px;height:8px}
  ::-webkit-scrollbar-track{background:#2a2a2a;border-radius:4px}
  ::-webkit-scrollbar-thumb{background:#555;border-radius:4px}
  ::-webkit-scrollbar-thumb:hover{background:var(--acc)}

  .app{max-width:1280px;margin:0 auto;padding:12px 14px;display:flex;flex-direction:column;gap:12px;min-height:100vh}
  @media(min-width:900px){.app{height:100vh;overflow:hidden}}

  /* Top Header */
  .topbar{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:9px 14px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;flex-shrink:0}
  .brand{display:flex;align-items:center;gap:9px;font-size:15px;font-weight:700;color:#fff;margin-right:4px}
  .brand svg{width:20px;height:20px;stroke:var(--acc-bright);fill:none;stroke-width:2}
  .status-wrap{display:flex;align-items:center;gap:7px;font-size:12.5px;font-weight:700}
  .sdot{width:9px;height:9px;border-radius:50%;background:#ff6b6b;box-shadow:0 0 8px rgba(255,107,107,.45)}
  .sdot.on{background:#4CAF50;box-shadow:0 0 8px rgba(76,175,80,.55)}
  .pill{font-size:11.5px;font-weight:600;padding:2px 9px;border-radius:10px;border:1px solid var(--border);background:var(--ctrl);color:var(--txt);display:inline-flex;align-items:center;gap:5px}
  .pill svg{width:13px;height:13px;stroke:currentColor;fill:none;stroke-width:2}
  .pill-blue{color:#90CAF9;background:rgba(33,150,243,.14);border-color:rgba(33,150,243,.35)}
  .pill-green{color:#c8e6c9;background:rgba(76,175,80,.16);border-color:rgba(76,175,80,.35)}
  .pill-amber{color:#ffb74d;background:rgba(255,165,0,.14);border-color:rgba(255,165,0,.35)}
  .pill-btn{cursor:pointer;transition:all .15s;user-select:none}
  .pill-btn:hover{filter:brightness(1.14);border-color:var(--acc)}

  .topbar-right{margin-left:auto;display:flex;align-items:center;gap:6px}
  .lang-seg{display:inline-flex;background:#262626;border:1px solid var(--border);border-radius:6px;padding:2px}
  .btn-lang{padding:3px 9px;font-size:11.5px;border:none;background:transparent;color:var(--txt-dim);border-radius:4px;cursor:pointer;font-weight:700;transition:all .15s}
  .btn-lang:hover{color:#fff}
  .btn-lang.active{background:var(--acc-dark);color:#fff}

  /* Main Split Grid */
  .grid{display:grid;grid-template-columns:1fr;gap:12px;flex:1;min-height:0}
  @media(min-width:900px){.grid{grid-template-columns:385px 1fr;overflow:hidden}}

  .left-col,.right-col{display:flex;flex-direction:column;gap:10px;min-height:0}

  /* Cards */
  .card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:10px}
  .card-hdr{font-size:12px;font-weight:700;color:#90CAF9;letter-spacing:.2px;display:flex;align-items:center;justify-content:space-between}

  /* Player Card */
  .np-top{display:flex;gap:12px;align-items:stretch}
  .cover-box{width:90px;height:90px;border-radius:10px;border:1px solid var(--acc);background:linear-gradient(135deg,#252525,#373737);flex-shrink:0;display:flex;align-items:center;justify-content:center;overflow:hidden;position:relative}
  .cover-box img{width:100%;height:100%;object-fit:cover;display:none}
  .cover-box svg{width:40px;height:40px;stroke:#5c8ec4;fill:none;stroke-width:1.6}
  .np-info{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:space-between;gap:6px}
  .np-banner{font-size:13.5px;font-weight:700;color:var(--acc-bright);background:rgba(33,150,243,.11);border-left:3px solid var(--acc);border-radius:5px;padding:6px 10px;min-height:44px;display:flex;align-items:center;word-break:break-word;line-height:1.3}
  .prog-wrap{padding:5px 0;cursor:default;user-select:none}
  .prog-wrap.seekable{cursor:pointer}
  .prog-bg{background:#424242;border-radius:3px;height:6px;position:relative}
  .prog-fill{height:100%;border-radius:3px;background:linear-gradient(90deg,var(--acc),var(--acc-bright));width:0%;position:relative}
  .prog-wrap.seekable:hover .prog-bg,.prog-wrap.dragging .prog-bg{height:7px}
  .prog-thumb{position:absolute;right:-5px;top:50%;transform:translateY(-50%);width:11px;height:11px;border-radius:50%;background:#fff;box-shadow:0 0 0 3px rgba(33,150,243,.45);opacity:0;transition:opacity .12s;pointer-events:none}
  .prog-wrap.seekable:hover .prog-thumb,.prog-wrap.dragging .prog-thumb{opacity:1}
  .times{display:flex;justify-content:space-between;font-size:11.5px;color:var(--txt-dim)}
  .times b{font-family:Consolas,monospace;font-weight:700;color:#b8b8b8}
  .times b.el{color:var(--acc-bright)}

  /* Spectrum */
  .spectrum{display:flex;align-items:flex-end;gap:3px;height:30px;padding:0 1px}
  .sbar{flex:1;min-width:3px;border-radius:2px;background:linear-gradient(180deg,var(--acc-dark),var(--acc));height:3px;transition:height .06s linear}
  .sbar.idle{background:#3c3c3c;height:3px!important}

  .sep{height:1px;background:#3f3f3f;margin:1px 0}

  /* Integrated Icon Transport & Volume */
  .transport{display:flex;align-items:center;gap:5px;padding-top:1px}
  .ibtn{height:34px;min-width:34px;padding:0 8px;border-radius:9px;border:1px solid rgba(255,255,255,.08);background:var(--ctrl);color:#f2f2f2;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;font-size:12.5px;font-weight:600;transition:all .14s;flex-shrink:0}
  .ibtn svg{width:16px;height:16px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
  .ibtn:hover:not(:disabled){background:var(--ctrl-hover);border-color:rgba(100,181,246,.45)}
  .ibtn:active:not(:disabled){transform:scale(.95) translateY(1px);border-color:var(--acc-bright)}
  .ibtn.flash{box-shadow:0 0 0 2px rgba(100,181,246,.55)}
  @keyframes lmb-spin{to{transform:rotate(360deg)}}
  .ibtn.spinning svg{animation:lmb-spin .6s linear infinite;stroke:var(--acc-bright)}
  .ibtn-icon{width:32px;height:32px;min-width:32px;padding:0;border-radius:6px}
  .ibtn:disabled{opacity:.42;cursor:default}
  .ibtn-play{width:40px;background:var(--acc-dark)}
  .ibtn-play:hover:not(:disabled){background:var(--acc-dark-hover)}
  .ibtn-active{background:var(--acc-dark);border-color:rgba(100,181,246,.5)}
  .ibtn-active:hover:not(:disabled){background:var(--acc-dark-hover)}
  .ibtn-skip:hover:not(:disabled){background:var(--acc-dark)}
  .ibtn-red{background:var(--red)}
  .ibtn-red:hover:not(:disabled){background:var(--red-hover)}
  .vsep{width:1px;height:22px;background:#444;margin:0 3px;flex-shrink:0}

  .mute-btn{width:28px;height:28px;border:none;background:transparent;color:#dcdcdc;border-radius:6px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0}
  .mute-btn:hover{background:#3d3d3d}
  .mute-btn.muted{color:#ff7878}
  .mute-btn svg{width:17px;height:17px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}

  .vol-slider{-webkit-appearance:none;appearance:none;flex:1;min-width:60px;height:5px;margin:8px 2px;border-radius:3px;background:#444;outline:none;cursor:pointer}
  .vol-slider::-webkit-slider-thumb{-webkit-appearance:none;width:14px;height:14px;border-radius:50%;background:#f2f2f2;border:2.5px solid var(--acc);cursor:pointer;transition:transform .12s,box-shadow .12s}
  .vol-slider::-webkit-slider-thumb:hover{background:#fff;border-color:var(--acc-bright);box-shadow:0 0 0 4px rgba(33,150,243,.22)}
  .vol-slider::-moz-range-thumb{width:11px;height:11px;border-radius:50%;background:#f2f2f2;border:2.5px solid var(--acc);cursor:pointer}
  .vol-pct{font-family:Consolas,monospace;font-size:12px;font-weight:700;color:var(--acc-bright);min-width:36px;text-align:right}

  /* Events Card */
  .events-card{flex:1;min-height:180px}
  .logs-box{flex:1;background:#252525;border:1px solid #3d3d3d;border-radius:6px;padding:8px 10px;font-family:Consolas,monospace;font-size:11.5px;color:#dadada;overflow-y:auto;line-height:1.5;max-height:360px}
  @media(min-width:900px){.logs-box{max-height:none}}
  .log-line{white-space:pre-wrap;word-break:break-word;padding:1px 0}

  /* Right Tabs Panel */
  .tabs-wrap{display:flex;flex-direction:column;flex:1;min-height:420px}
  @media(min-width:900px){.tabs-wrap{min-height:0}}
  .tab-bar{display:flex;gap:4px;padding-left:2px}
  .tab-btn{background:#353535;color:#bdbdbd;border:1px solid var(--border);border-bottom:none;border-radius:7px 7px 0 0;padding:8px 16px;font-size:13px;font-weight:600;cursor:pointer;display:inline-flex;align-items:center;gap:7px;transition:all .14s}
  .tab-btn svg{width:15px;height:15px;stroke:#64B5F6;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
  .tab-btn:hover:not(.active){background:#3f3f3f;color:#ececec}
  .tab-btn.active{background:var(--panel);color:#fff;border-top:2px solid var(--acc);margin-bottom:-1px;z-index:2}

  .tab-pane{background:var(--panel);border:1px solid var(--border);border-radius:0 8px 8px 8px;padding:10px;flex:1;display:none;flex-direction:column;gap:8px;min-height:0}
  .tab-pane.active{display:flex}

  /* Toolbar inside Music / Queue */
  .pane-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .search-box{position:relative;flex:1;min-width:180px;display:flex;align-items:center}
  .search-box svg.s-ico{position:absolute;left:10px;top:50%;transform:translateY(-50%);width:15px;height:15px;stroke:var(--txt-dim);fill:none;stroke-width:2;pointer-events:none}
  .search-box input{width:100%;height:32px;padding:4px 30px 4px 33px;background:#383838;color:#f0f0f0;border:1px solid #525252;border-radius:6px;font-size:13px;outline:none;transition:border-color .15s}
  .search-box input:focus{border-color:var(--acc);background:#3d3d3d}
  .search-clear{position:absolute;right:7px;width:20px;height:20px;border:none;background:transparent;color:var(--txt-dim);cursor:pointer;display:none;align-items:center;justify-content:center;border-radius:4px}
  .search-clear:hover{color:#fff;background:#4c4c4c}
  .search-clear svg{width:13px;height:13px;stroke:currentColor;fill:none;stroke-width:2.2}

  .btn-sm{height:30px;padding:0 11px;border-radius:6px;font-size:12px}
  .btn-sm svg{width:14px;height:14px}

  /* List Box (Library & Queue) */
  .list-box{flex:1;background:#262626;border:1px solid #444;border-radius:6px;padding:4px;overflow-y:auto;min-height:260px}
  @media(min-width:900px){.list-box{min-height:0}}
  .sec-hdr{padding:6px 10px;margin:2px 0;background:#2c2c2c;border-radius:4px;font-size:11px;font-weight:700;letter-spacing:.4px;color:#64B5F6}
  .sec-hdr.auto{color:var(--green-text);margin-top:6px}
  .empty-msg{padding:24px 14px;text-align:center;color:#888;font-size:13px}

  .row-item{padding:6px 10px;border-radius:5px;display:flex;align-items:center;gap:8px;font-size:13px;color:#ececec;cursor:pointer;transition:background .1s}
  .row-item:hover{background:#353535}
  .row-item.auto-row{color:#c4c4c4}
  .row-num{font-family:Consolas,monospace;font-size:12px;color:var(--txt-dim);min-width:24px}
  .row-title{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .row-dur{font-family:Consolas,monospace;font-size:11.5px;color:var(--txt-dim);flex-shrink:0}
  .row-acts{display:flex;gap:4px;flex-shrink:0;opacity:.82}
  .row-item:hover .row-acts{opacity:1}
  .act-mini{width:26px;height:24px;border-radius:5px;border:1px solid #525252;background:#343434;color:#dcdcdc;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;transition:all .12s}
  .act-mini svg{width:13px;height:13px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
  .act-mini:hover{background:var(--acc-dark);border-color:var(--acc);color:#fff}
  .act-mini:active{transform:scale(.92)}
  .act-mini.del:hover{background:var(--red);border-color:#ff6b6b;color:#fff}

  .pane-foot{font-size:12px;color:var(--txt-dim);padding:1px 4px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}
</style>
</head>
<body>
<div class="app">
  <!-- Top Bar -->
  <header class="topbar">
    <div class="brand" id="brandLogo"></div>
    <div class="status-wrap">
      <span class="sdot" id="sdot"></span>
      <span id="stext">—</span>
    </div>
    <span class="pill pill-blue" id="bname" style="display:none"></span>
    <span class="pill pill-green pill-btn" id="btnAutoPill" onclick="action('toggle_autoplay')" title="Autoplay"></span>
    <span class="pill pill-btn" id="btnModePill" onclick="action('toggle_mode')" title="Mode"></span>
    <span class="pill pill-amber" id="bsleep" style="display:none"></span>

    <div class="topbar-right">
      <div class="lang-seg">
        <button type="button" class="btn-lang" id="btnLangRu" onclick="setWebLang('ru')">RU</button>
        <button type="button" class="btn-lang" id="btnLangEn" onclick="setWebLang('en')">EN</button>
      </div>
    </div>
  </header>

  <!-- Main Grid -->
  <div class="grid">
    <!-- Left Column: Player + Events -->
    <div class="left-col">
      <section class="card">
        <div class="card-hdr"><span id="lblNowPlaying">Сейчас играет</span></div>
        <div class="np-top">
          <div class="cover-box" id="coverBox">
            <img id="coverImg" alt="">
            <span id="coverFallback"></span>
          </div>
          <div class="np-info">
            <div class="np-banner" id="np">—</div>
            <div>
              <div class="prog-wrap" id="progWrap"><div class="prog-bg" id="progBg"><div class="prog-fill" id="pf"><span class="prog-thumb"></span></div></div></div>
              <div class="times" style="margin-top:3px">
                <span><span id="lblElapsed">Прошло</span> <b class="el" id="ct">0:00</b></span>
                <span><span id="lblTotal">Всего</span> <b id="tt">0:00</b></span>
              </div>
            </div>
          </div>
        </div>

        <div class="spectrum" id="spectrum"></div>
        <div class="sep"></div>

        <div class="transport">
          <button type="button" class="ibtn ibtn-red" id="btnStop" onclick="action('stop')"></button>
          <button type="button" class="ibtn ibtn-skip" id="btnPrev" onclick="action('prev')"></button>
          <button type="button" class="ibtn ibtn-play" id="btnPause" onclick="action('pause')"></button>
          <button type="button" class="ibtn ibtn-skip" id="btnSkip" onclick="action('skip')"></button>
          <button type="button" class="ibtn" id="btnLoop" onclick="action('loop')"></button>
          <div class="vsep"></div>
          <button type="button" class="mute-btn" id="btnMute" onclick="toggleMute()"></button>
          <input type="range" class="vol-slider" min="0" max="100" id="vol" oninput="onVolInput(this.value)">
          <span class="vol-pct" id="volv">50%</span>
        </div>
      </section>

      <section class="card events-card">
        <div class="card-hdr"><span id="lblEvents">События</span></div>
        <div class="logs-box" id="logsBox"></div>
      </section>
    </div>

    <!-- Right Column: Music & Queue Tabs -->
    <div class="right-col">
      <div class="tabs-wrap">
        <div class="tab-bar">
          <button type="button" class="tab-btn active" id="tabBtnMusic" onclick="switchTab('music')"></button>
          <button type="button" class="tab-btn" id="tabBtnQueue" onclick="switchTab('queue')"></button>
        </div>

        <!-- Tab 1: Music -->
        <div class="tab-pane active" id="paneMusic">
          <div class="pane-bar">
            <div class="search-box">
              <span id="searchIcoWrap"></span>
              <input type="text" id="sq" oninput="searchTracks()">
              <button type="button" class="search-clear" id="btnClearSearch" onclick="clearSearch()"></button>
            </div>
            <button type="button" class="ibtn ibtn-icon" id="btnRefreshTracks" onclick="loadTracks(true)"></button>
          </div>
          <div class="list-box" id="tlist"></div>
          <div class="pane-foot">
            <span id="musicStats"></span>
            <span id="musicHint"></span>
          </div>
        </div>

        <!-- Tab 2: Queue -->
        <div class="tab-pane" id="paneQueue">
          <div class="pane-bar">
            <span class="pill pill-blue" id="qUserPill"></span>
            <span class="pill pill-green" id="qAutoPill"></span>
            <div style="flex:1"></div>
            <button type="button" class="ibtn btn-sm" id="btnClearQueue" onclick="action('clear_queue')"></button>
          </div>
          <div class="list-box" id="qlist"></div>
          <div class="pane-foot"><span id="queueHint"></span></div>
        </div>
      </div>
    </div>
  </div>
</div>

<script>
const N_BARS=26;
const MAX_RENDER_TRACKS=350;
const SVG={
  disc:'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5"/><circle cx="12" cy="12" r="3"/><path d="M6.5 12a5.5 5.5 0 0 1 5.5-5.5"/><path d="M17.5 12a5.5 5.5 0 0 1-5.5 5.5"/></svg>',
  moon:'<svg viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
  music:'<svg viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
  queue:'<svg viewBox="0 0 24 24"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="16" y2="18"/><polygon points="3 5 6 7 3 9 3 5" fill="currentColor"/><circle cx="4" cy="12" r="1" fill="currentColor"/><circle cx="4" cy="18" r="1" fill="currentColor"/></svg>',
  play:'<svg viewBox="0 0 24 24"><polygon points="7 4 20 12 7 20 7 4" fill="currentColor" stroke="currentColor"/></svg>',
  pause:'<svg viewBox="0 0 24 24"><rect x="6" y="4" width="4" height="16" rx="1" fill="currentColor" stroke="currentColor"/><rect x="14" y="4" width="4" height="16" rx="1" fill="currentColor" stroke="currentColor"/></svg>',
  prev:'<svg viewBox="0 0 24 24"><polygon points="19 4 9 12 19 20 19 4" fill="currentColor" stroke="currentColor"/><line x1="5" y1="5" x2="5" y2="19" stroke-width="2.4"/></svg>',
  skip:'<svg viewBox="0 0 24 24"><polygon points="5 4 15 12 5 20 5 4" fill="currentColor" stroke="currentColor"/><line x1="19" y1="5" x2="19" y2="19" stroke-width="2.4"/></svg>',
  repeat:'<svg viewBox="0 0 24 24"><polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>',
  repeat1:'<svg viewBox="0 0 24 24"><polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/><path d="M11 9.5h1.5v5.5" stroke-width="2.2"/></svg>',
  stop:'<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="currentColor"/></svg>',
  vol2:'<svg viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>',
  vol1:'<svg viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>',
  volx:'<svg viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor"/><line x1="22" y1="9" x2="16" y2="15"/><line x1="16" y1="9" x2="22" y2="15"/></svg>',
  search:'<svg class="s-ico" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7.5"/><line x1="20.5" y1="20.5" x2="16.3" y2="16.3"/></svg>',
  refresh:'<svg viewBox="0 0 24 24"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>',
  next:'<svg viewBox="0 0 24 24"><polyline points="9 10 4 15 9 20"/><path d="M20 4v7a4 4 0 0 1-4 4H4"/></svg>',
  trash:'<svg viewBox="0 0 24 24"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>',
  x:'<svg viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  shuffle:'<svg viewBox="0 0 24 24"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/><line x1="4" y1="4" x2="9" y2="9"/></svg>',
  seq:'<svg viewBox="0 0 24 24"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>'
};

const WEB_STR={
  ru:{
    nowPlaying:'Сейчас играет',
    elapsed:'Прошло',
    total:'Всего',
    events:'События',
    running:'Запущен',
    stopped:'Остановлен',
    sleep:'Ожидание',
    autoOn:'Авто: вкл',
    autoOff:'Авто: выкл',
    shuffle:'Перемешивание',
    sequential:'По порядку',
    musicTab:'Музыка',
    queueTab:'Очередь',
    searchPh:'Введите название или папку...',
    refresh:'Обновить',
    clear:'Очистить',
    tipStop:'Выйти из голосового канала',
    tipPrev:'Предыдущий трек',
    tipPause:'Пауза',
    tipResume:'Продолжить',
    tipSkip:'Пропустить трек',
    tipLoopOff:'Повтор: выкл',
    tipLoopTrack:'Повтор: один трек',
    tipLoopQueue:'Повтор: очередь',
    tipMute:'Звук вкл/выкл',
    tipPlayNow:'Играть сейчас',
    tipPlayNext:'Сделать следующим',
    tipRemove:'Убрать из очереди',
    totalFiles:'Всего файлов: ',
    foundFiles:'Найдено: ',
    shownCap:' (показаны первые 350)',
    musicHint:'Клик по строке — добавить в очередь',
    queueHint:'Нажмите на трек, чтобы включить его прямо сейчас',
    qUser:'Заказ: ',
    qAuto:'Автоплейлист: ',
    qAutoOff:'Автоплейлист: выкл',
    qAutoRand:'Автоплейлист: случайно',
    secUser:'ЗАКАЗАНО ПОЛЬЗОВАТЕЛЯМИ',
    secAuto:'ДАЛЕЕ — АВТОПЛЕЙЛИСТ',
    queueEmpty:'Очередь пуста — выберите трек во вкладке «Музыка»',
    noLogs:'Пока нет событий'
  },
  en:{
    nowPlaying:'Now Playing',
    elapsed:'Elapsed',
    total:'Total',
    events:'Events',
    running:'Running',
    stopped:'Stopped',
    sleep:'Waiting',
    autoOn:'Auto: on',
    autoOff:'Auto: off',
    shuffle:'Shuffle',
    sequential:'Sequential',
    musicTab:'Music',
    queueTab:'Queue',
    searchPh:'Search by title or folder...',
    refresh:'Refresh',
    clear:'Clear',
    tipStop:'Leave voice channel',
    tipPrev:'Previous track',
    tipPause:'Pause',
    tipResume:'Resume',
    tipSkip:'Skip track',
    tipLoopOff:'Loop: off',
    tipLoopTrack:'Loop: single track',
    tipLoopQueue:'Loop: queue',
    tipMute:'Mute / Unmute',
    tipPlayNow:'Play now',
    tipPlayNext:'Play next',
    tipRemove:'Remove from queue',
    totalFiles:'Total files: ',
    foundFiles:'Found: ',
    shownCap:' (showing first 350)',
    musicHint:'Click a track to add to queue',
    queueHint:'Click any queued track to play it immediately',
    qUser:'User queue: ',
    qAuto:'Autoplay: ',
    qAutoOff:'Autoplay: off',
    qAutoRand:'Autoplay: random',
    secUser:'USER QUEUE',
    secAuto:'UP NEXT — AUTOPLAY',
    queueEmpty:'Queue is empty — pick a track from the Music tab',
    noLogs:'No events yet'
  }
};

const LS_KEY='lmb_web_lang';
let webLang='ru';
let activeTab='music';
let bars=Array(N_BARS).fill(0);
let liveBands=null;
let lastWsTime=0;
let seekDragging=false;
let playing=false;
let isPaused=false;
let isSleeping=false;
let posSeconds=0;
let totalSeconds=0;
let lastTrackName='';
let lastCoverToken='';
let preMuteVol=50;
let volTimer=null;
let trackData=[];
let lastStatusData=null;
let lastLogsSig='';

const g=id=>document.getElementById(id);

g('brandLogo').innerHTML=SVG.disc+'<span>Local Music Bot</span>';
g('searchIcoWrap').innerHTML=SVG.search;
g('btnClearSearch').innerHTML=SVG.x;
g('btnStop').innerHTML=SVG.stop;
g('btnPrev').innerHTML=SVG.prev;
g('btnSkip').innerHTML=SVG.skip;
g('btnLoop').innerHTML=SVG.repeat;

const spec=g('spectrum');
for(let i=0;i<N_BARS;i++){
  const d=document.createElement('div');
  d.className='sbar idle';
  d.id='sb'+i;
  spec.appendChild(d);
}

const coverImg=g('coverImg');
coverImg.onload=()=>{coverImg.style.display='block';g('coverFallback').style.display='none';};
coverImg.onerror=()=>{coverImg.style.display='none';g('coverFallback').style.display='flex';};

function setVolSliderFill(val){
  const el=g('vol');
  const pct=Math.max(0,Math.min(100,Number(val)||0));
  el.style.background=`linear-gradient(90deg, var(--acc) ${pct}%, #444 ${pct}%)`;
  const mb=g('btnMute');
  if(pct<=0){mb.innerHTML=SVG.volx;mb.classList.add('muted');}
  else if(pct<50){mb.innerHTML=SVG.vol1;mb.classList.remove('muted');}
  else{mb.innerHTML=SVG.vol2;mb.classList.remove('muted');}
}

function switchTab(name){
  activeTab=name;
  g('tabBtnMusic').classList.toggle('active',name==='music');
  g('tabBtnQueue').classList.toggle('active',name==='queue');
  g('paneMusic').classList.toggle('active',name==='music');
  g('paneQueue').classList.toggle('active',name==='queue');
}

function applyWebLang(){
  const t=WEB_STR[webLang];
  document.documentElement.lang=webLang;
  g('lblNowPlaying').textContent=t.nowPlaying;
  g('lblElapsed').textContent=t.elapsed;
  g('lblTotal').textContent=t.total;
  g('lblEvents').textContent=t.events;
  g('sq').placeholder=t.searchPh;
  g('btnRefreshTracks').innerHTML=SVG.refresh;
  g('btnRefreshTracks').title=t.refresh;
  g('btnClearQueue').innerHTML=SVG.trash+'<span>'+t.clear+'</span>';
  g('btnStop').title=t.tipStop;
  g('btnPrev').title=t.tipPrev;
  g('btnSkip').title=t.tipSkip;
  g('btnMute').title=t.tipMute;
  g('musicHint').textContent=t.musicHint;
  g('queueHint').textContent=t.queueHint;
  g('tabBtnMusic').innerHTML=SVG.music+'<span>'+t.musicTab+'</span>';
  g('btnLangRu').classList.toggle('active',webLang==='ru');
  g('btnLangEn').classList.toggle('active',webLang==='en');
  if(lastStatusData) applyStatusToDOM(lastStatusData);
  else g('tabBtnQueue').innerHTML=SVG.queue+'<span>'+t.queueTab+'</span>';
  renderTracks(currentFilteredTracks());
}

function setWebLang(code){
  if(code!=='ru'&&code!=='en') return;
  webLang=code;
  try{localStorage.setItem(LS_KEY,code);}catch(e){}
  applyWebLang();
}

function syncWebLangFromServer(serverLang){
  let s=null;
  try{s=localStorage.getItem(LS_KEY);}catch(e){}
  if(s==='ru'||s==='en'){webLang=s;return;}
  webLang=(serverLang==='ru'||serverLang==='en')?serverLang:'ru';
}

function fmt(s){
  const sec=Math.max(0,Math.floor(s||0));
  return Math.floor(sec/60)+':'+(sec%60).toString().padStart(2,'0');
}

function updateProgressDOM(){
  if(seekDragging) return;
  g('ct').textContent=fmt(posSeconds);
  g('tt').textContent=fmt(totalSeconds);
  const pct=totalSeconds>0?Math.min(100,(posSeconds/totalSeconds*100)):0;
  g('pf').style.width=pct+'%';
}

(function initSeekBar(){
  const wrap=g('progWrap');
  const bg=g('progBg');
  const ratioFromEv=(ev)=>{
    const r=bg.getBoundingClientRect();
    const x=(ev.touches&&ev.touches[0]?ev.touches[0].clientX:ev.clientX)-r.left;
    return Math.max(0,Math.min(1,x/Math.max(1,r.width)));
  };
  const preview=(ratio)=>{
    g('pf').style.width=(ratio*100)+'%';
    g('ct').textContent=fmt(Math.round(ratio*totalSeconds));
  };
  let lastRatio=0;
  wrap.addEventListener('pointerdown',(ev)=>{
    if(totalSeconds<=0||!lastTrackName) return;
    seekDragging=true;
    wrap.classList.add('dragging');
    try{wrap.setPointerCapture(ev.pointerId);}catch(e){}
    lastRatio=ratioFromEv(ev);
    preview(lastRatio);
  });
  wrap.addEventListener('pointermove',(ev)=>{
    if(!seekDragging) return;
    lastRatio=ratioFromEv(ev);
    preview(lastRatio);
  });
  const finishSeek=(ev)=>{
    if(!seekDragging) return;
    seekDragging=false;
    wrap.classList.remove('dragging');
    if(totalSeconds>0&&lastTrackName){
      const sec=Math.max(0,Math.min(totalSeconds-1,Math.round(lastRatio*totalSeconds)));
      posSeconds=sec;
      updateProgressDOM();
      action('seek',{seconds:sec});
    }
  };
  wrap.addEventListener('pointerup',finishSeek);
  wrap.addEventListener('pointercancel',()=>{seekDragging=false;wrap.classList.remove('dragging');updateProgressDOM();});
})();

function connectSpectrumWS(){
  try{
    const proto=location.protocol==='https:'?'wss://':'ws://';
    const ws=new WebSocket(proto+location.host+'/ws/spectrum');
    ws.onmessage=(ev)=>{
      try{
        const arr=JSON.parse(ev.data);
        if(Array.isArray(arr)&&arr.length===N_BARS){
          liveBands=arr;
          lastWsTime=Date.now();
        }else{
          liveBands=null;
        }
      }catch(e){}
    };
    ws.onclose=()=>{liveBands=null;setTimeout(connectSpectrumWS,2000);};
    ws.onerror=()=>{try{ws.close();}catch(e){}};
  }catch(e){
    setTimeout(connectSpectrumWS,3000);
  }
}
connectSpectrumWS();

function tickSpectrum(){
  const hasLive=playing&&liveBands&&(Date.now()-lastWsTime<400);
  const allIdle=!playing&&bars.every(b=>b<0.02);
  if(!hasLive){
    bars=bars.map(b=>b*0.72);
  }else{
    bars=bars.map((b,i)=>{
      const target=Math.min(1,Math.max(0.06,(liveBands[i]||0)*1.15));
      const alpha=target>b?0.72:0.26;
      return b+(target-b)*alpha;
    });
  }
  bars.forEach((b,i)=>{
    const el=g('sb'+i);
    if(!el) return;
    if(allIdle){el.classList.add('idle');}
    else{el.classList.remove('idle');el.style.height=Math.max(3,Math.round(b*30))+'px';}
  });
}
setInterval(tickSpectrum,50);

setInterval(()=>{
  if(!playing) return;
  if(totalSeconds>0) posSeconds=Math.min(posSeconds+1,totalSeconds);
  else posSeconds+=1;
  updateProgressDOM();
},1000);

function renderQueueSnapshot(snap){
  const t=WEB_STR[webLang];
  const el=g('qlist');
  el.textContent='';
  const uItems=(snap&&snap.user_items)||[];
  const uTotal=(snap&&snap.user_total)||0;
  const aItems=(snap&&snap.auto_items)||[];
  const aTotal=(snap&&snap.auto_total)||0;
  const autoOn=Boolean(snap&&snap.autoplay_enabled);
  const autoRand=Boolean(snap&&snap.auto_random_live);

  g('tabBtnQueue').innerHTML=SVG.queue+'<span>'+(uTotal>0?`${t.queueTab} (${uTotal})`:t.queueTab)+'</span>';
  g('qUserPill').textContent=t.qUser+uTotal;
  if(!autoOn){
    g('qAutoPill').textContent=t.qAutoOff;
    g('qAutoPill').className='pill';
  }else if(autoRand&&aItems.length===0){
    g('qAutoPill').textContent=t.qAutoRand;
    g('qAutoPill').className='pill pill-green';
  }else{
    g('qAutoPill').textContent=t.qAuto+aTotal;
    g('qAutoPill').className='pill pill-green';
  }

  if(uItems.length===0&&aItems.length===0){
    const emp=document.createElement('div');
    emp.className='empty-msg';
    emp.textContent=(autoOn&&autoRand)?t.qAutoRand:t.queueEmpty;
    el.appendChild(emp);
    return;
  }

  const buildQueueRow=(entry,idx,isAuto)=>{
    const row=document.createElement('div');
    row.className='row-item'+(isAuto?' auto-row':'');
    row.onclick=()=>action('queue_item',{op:'play_now',source:entry.source,index:entry.index,path:entry.path});

    const num=document.createElement('span');
    num.className='row-num';
    num.textContent=(idx+1)+'.';

    const title=document.createElement('span');
    title.className='row-title';
    title.textContent=entry.name;

    row.appendChild(num);
    row.appendChild(title);

    if(entry.duration>0){
      const dur=document.createElement('span');
      dur.className='row-dur';
      dur.textContent=fmt(entry.duration);
      row.appendChild(dur);
    }

    const acts=document.createElement('div');
    acts.className='row-acts';

    const bNext=document.createElement('button');
    bNext.type='button';
    bNext.className='act-mini';
    bNext.title=t.tipPlayNext;
    bNext.innerHTML=SVG.next;
    bNext.onclick=(ev)=>{ev.stopPropagation();action('queue_item',{op:'move_next',source:entry.source,index:entry.index,path:entry.path});};
    acts.appendChild(bNext);

    if(entry.source==='user'||entry.source==='auto'||entry.source==='temp_playlist'){
      const bDel=document.createElement('button');
      bDel.type='button';
      bDel.className='act-mini del';
      bDel.title=t.tipRemove;
      bDel.innerHTML=SVG.x;
      bDel.onclick=(ev)=>{ev.stopPropagation();action('queue_item',{op:'remove',source:entry.source,index:entry.index,path:entry.path});};
      acts.appendChild(bDel);
    }

    row.appendChild(acts);
    return row;
  };

  if(uItems.length>0){
    const h=document.createElement('div');
    h.className='sec-hdr';
    h.textContent=`${t.secUser} (${uTotal})`;
    el.appendChild(h);
    uItems.forEach((it,i)=>el.appendChild(buildQueueRow(it,i,false)));
  }

  if(aItems.length>0){
    const shown=aTotal>aItems.length?`${aItems.length} / ${aTotal}`:`${aTotal}`;
    const h=document.createElement('div');
    h.className='sec-hdr auto';
    h.textContent=`${t.secAuto} (${shown})`;
    el.appendChild(h);
    aItems.forEach((it,i)=>el.appendChild(buildQueueRow(it,i,true)));
  }
}

function renderLogs(lines){
  const t=WEB_STR[webLang];
  const sig=(lines||[]).join('\n');
  if(sig===lastLogsSig&&g('logsBox').childNodes.length>0) return;
  lastLogsSig=sig;
  const box=g('logsBox');
  box.textContent='';
  if(!lines||lines.length===0){
    const emp=document.createElement('div');
    emp.style.color='#777';
    emp.textContent=t.noLogs;
    box.appendChild(emp);
    return;
  }
  lines.forEach(line=>{
    const d=document.createElement('div');
    d.className='log-line';
    d.textContent=line;
    box.appendChild(d);
  });
  box.scrollTop=box.scrollHeight;
}

function applyStatusToDOM(d){
  const t=WEB_STR[webLang];
  g('sdot').className='sdot'+(d.running?' on':'');
  g('stext').textContent=d.running?t.running:t.stopped;

  const bn=g('bname');
  if(d.bot_name&&d.bot_name!=='Unknown'){bn.textContent=d.bot_name;bn.style.display='inline-flex';}
  else{bn.style.display='none';}

  const ap=g('btnAutoPill');
  ap.textContent=d.autoplay?t.autoOn:t.autoOff;
  ap.className='pill pill-btn '+(d.autoplay?'pill-green':'');

  const mp=g('btnModePill');
  const isShuf=d.autoplay_mode==='shuffle';
  mp.innerHTML=(isShuf?SVG.shuffle:SVG.seq)+'<span>'+(isShuf?t.shuffle:t.sequential)+'</span>';

  isSleeping=Boolean(d.is_sleeping);
  const sb=g('bsleep');
  sb.style.display=isSleeping?'inline-flex':'none';
  sb.innerHTML=SVG.moon+'<span>'+t.sleep+'</span>';

  const npText=d.now_playing||(isSleeping?t.sleep:'—');
  g('np').textContent=npText;

  isPaused=Boolean(d.is_paused);
  playing=Boolean(d.is_playing&&!isPaused);
  const hasActiveTrack=Boolean(d.now_playing);

  const bp=g('btnPause');
  bp.disabled=!hasActiveTrack;
  bp.innerHTML=isPaused?SVG.play:SVG.pause;
  bp.title=isPaused?t.tipResume:t.tipPause;
  bp.onclick=()=>action(isPaused?'resume':'pause');

  g('btnPrev').disabled=!d.running;
  g('btnSkip').disabled=!hasActiveTrack;
  g('btnStop').disabled=!d.running;

  const lmode=d.loop_mode||'off';
  const bl=g('btnLoop');
  bl.disabled=!d.running;
  bl.innerHTML=lmode==='track'?SVG.repeat1:SVG.repeat;
  bl.classList.toggle('ibtn-active',lmode!=='off');
  bl.title=lmode==='track'?t.tipLoopTrack:(lmode==='queue'?t.tipLoopQueue:t.tipLoopOff);

  g('progWrap').classList.toggle('seekable',Boolean(hasActiveTrack&&(d.duration||0)>0));

  const coverToken=d.cover_token||'';
  g('coverFallback').innerHTML=isSleeping?SVG.moon:SVG.disc;
  if(coverToken!==lastCoverToken){
    lastCoverToken=coverToken;
    if(coverToken){
      coverImg.src='/api/cover?v='+encodeURIComponent(coverToken);
    }else{
      coverImg.removeAttribute('src');
      coverImg.style.display='none';
      g('coverFallback').style.display='flex';
    }
  }

  const vol=(d.volume!==undefined)?d.volume:50;
  if(vol>0) preMuteVol=vol;
  if(document.activeElement!==g('vol')){
    g('vol').value=vol;
    g('volv').textContent=vol+'%';
    setVolSliderFill(vol);
  }

  totalSeconds=d.duration||0;
  if(d.now_playing!==lastTrackName||Math.abs((d.position||0)-posSeconds)>2||!playing){
    posSeconds=d.position||0;
    lastTrackName=d.now_playing||'';
  }
  updateProgressDOM();
  renderQueueSnapshot(d.queue_snapshot||null);
  renderLogs(d.logs||[]);

  if(d.track_count!==undefined&&d.track_count!==trackData.length){
    loadTracks(false);
  }
}

async function fetchStatus(){
  try{
    const r=await fetch('/api/status');
    const d=await r.json();
    const prevLang=webLang;
    syncWebLangFromServer(d.language||'ru');
    lastStatusData=d;
    if(prevLang!==webLang) applyWebLang();
    else applyStatusToDOM(d);
  }catch(e){}
}

async function action(a,extra={}){
  try{
    await fetch('/api/action',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:a,...extra})
    });
  }catch(e){}
  setTimeout(fetchStatus,200);
}

function onVolInput(v){
  const pct=parseInt(v,10)||0;
  if(pct>0) preMuteVol=pct;
  g('volv').textContent=pct+'%';
  setVolSliderFill(pct);
  if(volTimer) clearTimeout(volTimer);
  volTimer=setTimeout(()=>action('volume',{value:pct}),80);
}

function toggleMute(){
  const cur=parseInt(g('vol').value,10)||0;
  const next=cur>0?0:Math.max(5,preMuteVol||50);
  g('vol').value=next;
  onVolInput(next);
}

async function loadTracks(forceRender){
  const btn=g('btnRefreshTracks');
  if(forceRender&&btn){btn.classList.add('spinning');}
  const t0=Date.now();
  try{
    const r=await fetch('/api/tracks');
    trackData=await r.json();
    renderTracks(currentFilteredTracks());
  }catch(e){}
  if(forceRender&&btn){
    const wait=Math.max(0,550-(Date.now()-t0));
    setTimeout(()=>btn.classList.remove('spinning'),wait);
  }
}

function clearSearch(){
  g('sq').value='';
  searchTracks();
  g('sq').focus();
}

function currentFilteredTracks(){
  const raw=g('sq').value.trim().toLowerCase();
  g('btnClearSearch').style.display=raw?'inline-flex':'none';
  if(!raw) return trackData;
  const tokens=raw.split(/\s+/).filter(Boolean);
  return trackData.filter(item=>{
    const hay=((item.name||'')+' '+(item.rel||'')).toLowerCase();
    return tokens.every(tok=>hay.includes(tok));
  });
}

function renderTracks(list){
  const t=WEB_STR[webLang];
  const el=g('tlist');
  el.textContent='';
  const total=trackData.length;
  const hasQuery=Boolean(g('sq').value.trim());
  const slice=list.slice(0,MAX_RENDER_TRACKS);

  let statsTxt=t.totalFiles+total;
  if(hasQuery) statsTxt+='  ·  '+t.foundFiles+list.length;
  if(list.length>MAX_RENDER_TRACKS) statsTxt+=t.shownCap;
  g('musicStats').textContent=statsTxt;

  if(slice.length===0){
    const emp=document.createElement('div');
    emp.className='empty-msg';
    emp.textContent='—';
    el.appendChild(emp);
    return;
  }

  slice.forEach((item,idx)=>{
    const row=document.createElement('div');
    row.className='row-item';
    row.onclick=()=>action('play',{rel:item.rel,query:item.name});

    const title=document.createElement('span');
    title.className='row-title';
    title.textContent=item.name;
    row.appendChild(title);

    if(item.dur>0){
      const dur=document.createElement('span');
      dur.className='row-dur';
      dur.textContent=fmt(item.dur);
      row.appendChild(dur);
    }

    const acts=document.createElement('div');
    acts.className='row-acts';

    const bNow=document.createElement('button');
    bNow.type='button';
    bNow.className='act-mini';
    bNow.title=t.tipPlayNow;
    bNow.innerHTML=SVG.play;
    bNow.onclick=(ev)=>{ev.stopPropagation();action('play_now',{rel:item.rel,query:item.name});};
    acts.appendChild(bNow);

    const bNext=document.createElement('button');
    bNext.type='button';
    bNext.className='act-mini';
    bNext.title=t.tipPlayNext;
    bNext.innerHTML=SVG.next;
    bNext.onclick=(ev)=>{ev.stopPropagation();action('play_next',{rel:item.rel,query:item.name});};
    acts.appendChild(bNext);

    row.appendChild(acts);
    el.appendChild(row);
  });
}

function searchTracks(){
  renderTracks(currentFilteredTracks());
}

try{
  const s=localStorage.getItem(LS_KEY);
  if(s==='ru'||s==='en') webLang=s;
}catch(e){}
setVolSliderFill(50);
applyWebLang();
fetchStatus();
loadTracks(false);
setInterval(fetchStatus,2000);
</script>
</body>
</html>"""


class BotWebServer:
    def __init__(self, bot_thread):
        self.bot_thread = bot_thread
        self._runner = None
        self._ws_clients: set = set()
        self._cached_cover_path: str = ""
        self._cached_cover_art = None

    @property
    def is_started(self) -> bool:
        return self._runner is not None

    async def start(self) -> None:
        if self._runner is not None:
            return
        try:
            from aiohttp import web as aio_web
        except ImportError:
            self.bot_thread.log(self.bot_thread.tr.t("log_aiohttp_missing"), is_error=True)
            return

        bt = self.bot_thread

        async def _api_status(_request):
            guild_id = bt._resolve_active_guild_id()
            state = bt.guild_states.get(guild_id) if guild_id else None
            current = (state.current_song if state else None) or {}
            cur_path = current.get("path") or ""
            cover_token = ""
            if cur_path and bt.config.show_album_art:
                cover_token = hashlib.sha1(cur_path.encode("utf-8", errors="ignore")).hexdigest()[:12]

            vc = None
            if bt.bot and guild_id:
                guild = bt.bot.get_guild(guild_id)
                if guild:
                    vc = guild.voice_client

            snap = bt.build_queue_snapshot(guild_id, preview_limit=30)
            data = {
                "running": bt.is_running,
                "bot_name": bt.bot_name,
                "now_playing": current.get("name", ""),
                "cover_token": cover_token,
                "position": state.elapsed_seconds if state else 0,
                "duration": current.get("duration", 0),
                "is_paused": bool((vc and vc.is_paused()) or (state and state.manual_paused)),
                "is_playing": bool(vc and vc.is_playing()) if vc else False,
                "is_sleeping": bool(state and state.idle_sleeping),
                "volume": int(round(bt.config.volume * 100)),
                "autoplay": bt.config.autoplay_enabled,
                "autoplay_mode": bt.config.autoplay_mode,
                "loop_mode": state.loop_mode if state else "off",
                "queue_user": snap["user_total"],
                "queue_auto": snap["auto_total"],
                "queue_snapshot": snap,
                "logs": list(bt.recent_logs)[-30:],
                "track_count": len(bt.sorted_music_files),
                "language": bt.config.language if bt.config.language in ("ru", "en") else "ru",
            }
            return aio_web.Response(
                text=json.dumps(data, ensure_ascii=False),
                content_type="application/json",
            )

        async def _api_cover(_request):
            guild_id = bt._resolve_active_guild_id()
            state = bt.guild_states.get(guild_id) if guild_id else None
            cur_path = ((state.current_song if state else None) or {}).get("path") or ""
            if not cur_path or not bt.config.show_album_art:
                return aio_web.Response(status=404)
            if cur_path != self._cached_cover_path:
                self._cached_cover_path = cur_path
                self._cached_cover_art = await asyncio.to_thread(get_album_art_bytes, cur_path)
            if not self._cached_cover_art:
                return aio_web.Response(status=404)
            raw_bytes, mime = self._cached_cover_art
            return aio_web.Response(
                body=raw_bytes,
                content_type=mime,
                headers={"Cache-Control": "private, max-age=300"},
            )

        def _resolve_track(body: dict):
            rel = (body.get("rel") or "").strip()
            all_files = bt.get_all_music_files()
            if rel:
                for f in all_files:
                    if f.get("relative") == rel:
                        return f
            query = (body.get("query") or "").strip()
            if query:
                matches = search_tracks(all_files, query)
                if matches:
                    return matches[0]
            return None

        async def _api_action(request):
            try:
                body = await request.json()
            except Exception:
                return aio_web.Response(status=400, text="bad json")
            act = body.get("action", "")
            if act == "pause":
                bt.on_pause()
            elif act == "resume":
                bt.on_resume()
            elif act == "skip":
                bt.on_skip()
            elif act == "prev":
                bt.on_prev()
            elif act == "loop":
                bt.on_cycle_loop()
            elif act == "seek":
                try:
                    sec = max(0, int(body.get("seconds", 0)))
                except (TypeError, ValueError):
                    sec = 0
                bt.on_seek(sec)
            elif act == "clear_queue":
                bt.on_clear_queue()
            elif act == "stop":
                bt.on_stop_voice()
            elif act == "volume":
                v = int(body.get("value", 50))
                bt.set_volume_from_remote(max(0, min(100, v)) / 100.0)
            elif act == "toggle_autoplay":
                bt.config.autoplay_enabled = not bt.config.autoplay_enabled
                bt.bot_info_signal.emit(bt.bot_name, bt.config.autoplay_enabled)
                bt.playback_settings_synced_signal.emit(bt.config.autoplay_enabled, bt.config.autoplay_mode)
                bt.emit_queue_state()
            elif act == "toggle_mode":
                bt.config.autoplay_mode = "sequential" if bt.config.autoplay_mode == "shuffle" else "shuffle"
                if bt.config.exclude_repeats:
                    bt.reset_temp_playlist()
                bt.playback_settings_synced_signal.emit(bt.config.autoplay_enabled, bt.config.autoplay_mode)
                bt.emit_queue_state()
            elif act == "play":
                found = _resolve_track(body)
                if found and bt.loop and bt.loop.is_running():
                    bt.add_track_from_gui.emit(found["path"], found["display_name"])
            elif act == "play_next":
                found = _resolve_track(body)
                if found and bt.loop and bt.loop.is_running():
                    bt.add_track_next_from_gui.emit(found["path"], found["display_name"])
            elif act == "play_now":
                found = _resolve_track(body)
                if found and bt.loop and bt.loop.is_running():
                    bt.play_track_now_from_gui.emit(found["path"], found["display_name"])
            elif act == "queue_item":
                op = str(body.get("op") or "")
                src = str(body.get("source") or "user")
                try:
                    idx = int(body.get("index") or 0)
                except (TypeError, ValueError):
                    idx = 0
                path = str(body.get("path") or "")
                gid = bt._resolve_active_guild_id()
                st = bt.guild_states.get(gid) if gid else None
                allowed = path in bt._files_by_path or bool(
                    st and (path in st.queue.user_queue or path in st.queue.auto_queue)
                )
                if op in ("play_now", "move_next", "remove") and path and allowed:
                    bt.on_queue_item_action(op, src, idx, path)
            return aio_web.Response(text="ok")

        async def _api_tracks(request):
            q = request.rel_url.query.get("q", "").strip()
            files = bt.get_all_music_files()
            filtered = search_tracks(files, q) if q else files
            result = [
                {"name": f["display_name"], "rel": f["relative"], "dur": int(f.get("duration") or 0)}
                for f in filtered
            ]
            return aio_web.Response(
                text=json.dumps(result, ensure_ascii=False),
                content_type="application/json",
            )

        async def _ws_spectrum(request):
            ws = aio_web.WebSocketResponse(heartbeat=20.0)
            await ws.prepare(request)
            self._ws_clients.add(ws)
            closed_ev = asyncio.Event()

            async def _reader():
                try:
                    async for _ in ws:
                        pass
                except Exception:
                    pass
                finally:
                    closed_ev.set()

            reader_task = asyncio.create_task(_reader())
            sent_empty = False
            try:
                while not ws.closed and not closed_ev.is_set() and bt.is_running:
                    bands = get_latest_spectrum()
                    if bands:
                        sent_empty = False
                        await ws.send_str(json.dumps([round(b, 3) for b in bands], separators=(",", ":")))
                        timeout = 0.05
                    else:
                        if not sent_empty:
                            sent_empty = True
                            await ws.send_str("[]")
                        timeout = 0.12
                    try:
                        await asyncio.wait_for(closed_ev.wait(), timeout=timeout)
                    except asyncio.TimeoutError:
                        pass
            except Exception:
                pass
            finally:
                reader_task.cancel()
                self._ws_clients.discard(ws)
            return ws

        async def _index(_request):
            return aio_web.Response(text=_WEB_HTML, content_type="text/html")

        app = aio_web.Application()
        app.router.add_get("/", _index)
        app.router.add_get("/api/status", _api_status)
        app.router.add_get("/api/cover", _api_cover)
        app.router.add_post("/api/action", _api_action)
        app.router.add_get("/api/tracks", _api_tracks)
        app.router.add_get("/ws/spectrum", _ws_spectrum)

        runner = aio_web.AppRunner(app)
        await runner.setup()
        site = aio_web.TCPSite(runner, "0.0.0.0", bt.config.web_port)
        try:
            await site.start()
            self._runner = runner
            bt.log(bt.tr.t("log_web_started").format(bt.config.web_port))
        except Exception as err:
            await runner.cleanup()
            bt.log(bt.tr.t("log_web_failed").format(err), is_error=True)

    async def stop(self) -> None:
        for ws in list(self._ws_clients):
            try:
                await ws.close()
            except Exception:
                pass
        self._ws_clients.clear()
        if self._runner is not None:
            try:
                await self._runner.cleanup()
            except Exception:
                pass
            self._runner = None
