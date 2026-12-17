import asyncio
from collections import OrderedDict
import hashlib
import hmac
import json
import mimetypes
import os
import time
from lmb.library import get_album_art_bytes, search_tracks
from lmb.paths import reveal_file_in_explorer
from lmb.player import get_latest_spectrum

for _ext, _mime in (
    (".mp3", "audio/mpeg"),
    (".flac", "audio/flac"),
    (".m4a", "audio/mp4"),
    (".mp4", "audio/mp4"),
    (".wav", "audio/wav"),
    (".ogg", "audio/ogg"),
    (".aac", "audio/aac"),
):
    mimetypes.add_type(_mime, _ext)

_WEB_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#242424">
<meta name="apple-mobile-web-app-capable" content="yes">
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
  body.has-bg{background:#161616}
  .web-bg{position:fixed;inset:0;z-index:0;background-size:cover;background-position:center;background-repeat:no-repeat;opacity:0;pointer-events:none;transition:opacity .25s ease}
  body.has-bg .web-bg{opacity:.36}
  body.has-bg .topbar,body.has-bg .card{background:rgba(36,36,36,.80);border-color:rgba(255,255,255,.11)}
  body.has-bg .tab-pane{background:rgba(32,32,32,.80);border-color:rgba(255,255,255,.11)}
  body.has-bg .tab-btn{background:rgba(46,46,46,.78);border-color:rgba(255,255,255,.10)}
  body.has-bg .tab-btn.active{background:rgba(32,32,32,.88)}
  body.has-bg .list-box,body.has-bg .logs-box{background:rgba(24,24,24,.72);border-color:rgba(255,255,255,.10)}
  body.has-bg .sec-hdr{background:rgba(38,38,38,.78)}
  body.has-bg .mini-bar,body.has-bg .mob-nav{background:rgba(34,34,34,.88);border-color:rgba(255,255,255,.12)}
  ::-webkit-scrollbar{width:8px;height:8px}
  ::-webkit-scrollbar-track{background:#2a2a2a;border-radius:4px}
  ::-webkit-scrollbar-thumb{background:#555;border-radius:4px}
  ::-webkit-scrollbar-thumb:hover{background:var(--acc)}

  .app{position:relative;z-index:1;max-width:1280px;margin:0 auto;padding:12px 14px;display:flex;flex-direction:column;gap:12px;min-height:100vh}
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
  .np-banner{font-size:13.5px;font-weight:700;color:var(--acc-bright);background:rgba(33,150,243,.11);border-left:3px solid var(--acc);border-radius:5px;padding:6px 10px;min-height:44px;display:flex;align-items:center;word-break:break-word;line-height:1.3;transition:background .14s}
  .np-banner.clickable,.cover-box.clickable{cursor:pointer}
  .np-banner.clickable:hover{background:rgba(33,150,243,.19)}
  .cover-box.clickable:hover{border-color:var(--acc-bright)}
  .prog-wrap{padding:6px 0;cursor:default;user-select:none;touch-action:none}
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
  .transport{display:flex;align-items:center;gap:5px;padding-top:1px;flex-wrap:wrap}
  .trans-btns{display:flex;align-items:center;gap:5px}
  .vol-group{display:flex;align-items:center;gap:5px;flex:1;min-width:130px}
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

  .row-item{padding:6px 10px;border-radius:5px;display:flex;align-items:center;gap:8px;font-size:13px;color:#ececec;cursor:pointer;transition:background .1s;border-left:2px solid transparent;user-select:none}
  .row-item:hover{background:#353535}
  .row-item.selected{background:rgba(33,150,243,.20);border-left-color:var(--acc)}
  .row-item.auto-row{color:#c4c4c4}
  .bulk-bar{display:none;align-items:center;gap:6px;flex-wrap:wrap;padding:6px 8px;background:rgba(33,150,243,.11);border:1px solid rgba(33,150,243,.32);border-radius:7px}
  .bulk-bar.open{display:flex}
  .bulk-count{font-size:12px;font-weight:700;color:#90CAF9;margin-right:4px}
  .bulk-spacer{flex:1}
  .row-num{font-family:Consolas,monospace;font-size:12px;color:var(--txt-dim);min-width:24px}
  .row-title{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .row-dur{font-family:Consolas,monospace;font-size:11.5px;color:var(--txt-dim);flex-shrink:0}

  .pane-foot{font-size:12px;color:var(--txt-dim);padding:1px 4px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}

  /* Browser Audio Active Pill */
  .pill-cyan{color:#b3e5fc;background:rgba(3,169,244,.2);border-color:rgba(79,195,247,.55);box-shadow:0 0 10px rgba(33,150,243,.22)}

  /* Context Menu (Desktop Floating + Mobile Bottom Sheet) */
  .ctx-backdrop{position:fixed;inset:0;background:rgba(0,0,0,.48);z-index:900;display:none;opacity:0;transition:opacity .15s}
  .ctx-backdrop.open{display:block;opacity:1}
  .ctx-menu{position:fixed;z-index:910;background:#323232;border:1px solid #525252;border-radius:10px;padding:6px;min-width:250px;max-width:310px;box-shadow:0 12px 32px rgba(0,0,0,.55);display:none;flex-direction:column;gap:2px;user-select:none}
  .ctx-menu.open{display:flex}
  .ctx-hdr{display:flex;align-items:center;gap:10px;padding:7px 8px 9px;margin-bottom:3px;background:#292929;border-radius:7px;border-bottom:1px solid #444}
  .ctx-cov{width:46px;height:46px;border-radius:7px;border:1px solid rgba(33,150,243,.5);background:#222;flex-shrink:0;display:flex;align-items:center;justify-content:center;overflow:hidden}
  .ctx-cov img{width:100%;height:100%;object-fit:cover;display:none}
  .ctx-cov svg{width:22px;height:22px;stroke:#64B5F6;fill:none;stroke-width:1.7}
  .ctx-meta{flex:1;min-width:0}
  .ctx-title{font-size:12.5px;font-weight:700;color:#64B5F6;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}
  .ctx-sub{font-size:11px;color:var(--txt-dim);font-family:Consolas,monospace;margin-top:2px}
  .ctx-item{width:100%;border:none;background:transparent;color:#ececec;padding:8px 11px;border-radius:6px;font-size:13px;font-weight:500;cursor:pointer;display:flex;align-items:center;gap:10px;text-align:left;transition:background .12s}
  .ctx-item svg{width:16px;height:16px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex-shrink:0}
  .ctx-item:hover{background:#454545}
  .ctx-item:active{background:#0961aa;color:#fff}
  .ctx-item.ico-green svg{color:#81c784}
  .ctx-item.ico-blue svg{color:#64B5F6}
  .ctx-item.danger{color:#ff8a80}
  .ctx-item.danger:hover{background:rgba(194,22,10,.28);color:#ffcdd2}
  .ctx-sep{height:1px;background:#474747;margin:4px 6px}

  /* Confirm & PIN Modals */
  .modal-wrap{position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:950;display:none;align-items:center;justify-content:center;padding:16px}
  .modal-wrap.open{display:flex}
  .modal-card{background:#2e2e2e;border:1px solid #555;border-radius:12px;padding:16px 18px;max-width:380px;width:100%;box-shadow:0 14px 36px rgba(0,0,0,.6);display:flex;flex-direction:column;gap:12px}
  .modal-title{font-size:14.5px;font-weight:700;color:#fff}
  .modal-body{font-size:13px;color:#dadada;line-height:1.45;word-break:break-word}
  .modal-actions{display:flex;justify-content:flex-end;gap:8px}
  .pin-input{width:100%;height:38px;background:#242424;border:1px solid #555;border-radius:8px;color:#fff;font-size:16px;font-weight:700;text-align:center;letter-spacing:3px;outline:none;padding:0 12px}
  .pin-input:focus{border-color:var(--acc)}
  .pin-err{font-size:12px;color:#ff8a80;min-height:16px;display:none}
  .pin-err.show{display:block}

  /* Mobile Bottom Nav & Mini-Player (hidden on desktop) */
  .mob-nav,.mini-bar{display:none}

  @media(max-width:899px){
    html,body{height:100dvh;overflow:hidden;overscroll-behavior:none}
    .app{height:100dvh;min-height:0;padding:8px 8px 0 8px;gap:8px;overflow:hidden}
    .topbar{padding:7px 10px;gap:6px;border-radius:9px}
    .brand span{display:none}
    .brand{margin-right:0}
    .pill{font-size:11px;padding:3px 8px}

    .grid{display:flex;flex-direction:column;flex:1;min-height:0;overflow:hidden;gap:0}
    .left-col,.right-col{flex:1;min-height:0;overflow:hidden}

    /* Mobile View Switching */
    .app[data-mview="player"] .right-col{display:none}
    .app[data-mview="player"] .events-card{display:none}
    .app[data-mview="player"] .player-card{flex:1;justify-content:space-between;overflow-y:auto;padding:14px}

    .app[data-mview="music"] .left-col,
    .app[data-mview="queue"] .left-col{display:none}
    .app[data-mview="music"] .tab-bar,
    .app[data-mview="queue"] .tab-bar{display:none}
    .app[data-mview="music"] .tabs-wrap,
    .app[data-mview="queue"] .tabs-wrap{min-height:0;flex:1}
    .app[data-mview="music"] .tab-pane,
    .app[data-mview="queue"] .tab-pane{border-radius:10px;padding:9px}

    .app[data-mview="events"] .right-col{display:none}
    .app[data-mview="events"] .player-card{display:none}
    .app[data-mview="events"] .events-card{flex:1;min-height:0}
    .app[data-mview="events"] .logs-box{max-height:none}

    /* Mobile Player Ergonomics */
    .np-top{flex-direction:column;align-items:center;text-align:center;gap:12px}
    .cover-box{width:136px;height:136px;border-radius:14px;box-shadow:0 8px 24px rgba(0,0,0,.38)}
    .cover-box svg{width:54px;height:54px}
    .np-info{width:100%;gap:10px}
    .np-banner{justify-content:center;text-align:center;font-size:14.5px;min-height:48px}
    .prog-wrap{padding:9px 0}
    .prog-bg{height:7px}
    .prog-thumb{opacity:1;width:13px;height:13px}
    .spectrum{height:38px}
    .transport{flex-direction:column;gap:10px}
    .trans-btns{width:100%;justify-content:space-between;gap:6px}
    .trans-btns .ibtn{flex:1;height:44px;border-radius:11px}
    .trans-btns .ibtn-play{flex:1.25}
    .vsep{display:none}
    .vol-group{width:100%;background:#282828;padding:6px 10px;border-radius:9px;border:1px solid #3c3c3c}
    .vol-slider{height:6px}
    .vol-slider::-webkit-slider-thumb{width:18px;height:18px}

    /* Touch-friendly Rows */
    .list-box{min-height:0}
    .row-item{padding:10px 10px;font-size:13.5px;min-height:44px}
    .search-box input{height:38px;font-size:14px}
    #btnRefreshTracks{width:38px;height:38px}

    /* Sticky Mini-Player Bar */
    .mini-bar{background:#2d2d2d;border:1px solid #484848;border-radius:10px;padding:6px 9px;align-items:center;gap:9px;flex-shrink:0;box-shadow:0 -4px 14px rgba(0,0,0,.28)}
    .mini-bar.visible{display:flex}
    .app[data-mview="player"] .mini-bar{display:none!important}
    .mini-cov{width:36px;height:36px;border-radius:7px;background:#222;border:1px solid rgba(33,150,243,.45);flex-shrink:0;display:flex;align-items:center;justify-content:center;overflow:hidden}
    .mini-cov img{width:100%;height:100%;object-fit:cover;display:none}
    .mini-cov svg{width:18px;height:18px;stroke:#64B5F6;fill:none;stroke-width:1.8}
    .mini-title{flex:1;min-width:0;font-size:12.5px;font-weight:700;color:#ececec;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .mini-btn{width:34px;height:34px;border-radius:8px;border:1px solid rgba(255,255,255,.1);background:var(--ctrl);color:#fff;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0}
    .mini-btn.play{background:var(--acc-dark)}
    .mini-btn svg{width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:2}

    /* Mobile Bottom Navigation */
    .mob-nav{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;background:var(--card);border-top:1px solid var(--border);margin:0 -8px;padding:5px 8px calc(6px + env(safe-area-inset-bottom));flex-shrink:0}
    .mob-tab{border:none;background:transparent;color:var(--txt-dim);padding:5px 4px;border-radius:8px;display:flex;flex-direction:column;align-items:center;gap:3px;font-size:10.5px;font-weight:600;cursor:pointer;position:relative}
    .mob-tab svg{width:19px;height:19px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
    .mob-tab.active{color:var(--acc-bright);background:rgba(33,150,243,.12)}
    .mob-badge{position:absolute;top:2px;right:calc(50% - 18px);background:var(--acc);color:#fff;font-size:9.5px;font-weight:700;padding:0 5px;border-radius:8px;min-width:15px;text-align:center;display:none}

    /* Mobile Context Menu = Bottom Sheet */
    .ctx-menu.sheet{left:0!important;right:0!important;bottom:0!important;top:auto!important;max-width:none;width:100%;border-radius:16px 16px 0 0;border-bottom:none;padding:10px 12px calc(14px + env(safe-area-inset-bottom));gap:4px}
    .ctx-menu.sheet .ctx-cov{width:54px;height:54px}
    .ctx-menu.sheet .ctx-title{font-size:13.5px}
    .ctx-menu.sheet .ctx-item{padding:12px 12px;font-size:14px;border-radius:8px}
    .ctx-menu.sheet .ctx-item svg{width:18px;height:18px}
    .bulk-bar{display:none!important}
  }
</style>
</head>
<body>
<div class="web-bg" id="webBg"></div>
<div class="app" id="appRoot" data-mview="player">
  <audio id="localAudio" preload="auto" playsinline></audio>

  <!-- Top Bar -->
  <header class="topbar">
    <div class="brand" id="brandLogo"></div>
    <div class="status-wrap">
      <span class="sdot" id="sdot"></span>
      <span id="stext">—</span>
    </div>
    <span class="pill pill-blue" id="bname" style="display:none"></span>
    <span class="pill pill-btn" id="btnBrowserAudio" onclick="toggleBrowserAudio()"></span>
    <div class="lang-seg" id="audioModeSeg" style="display:none">
      <button type="button" class="btn-lang" id="btnAudioSync" onclick="setBrowserAudioSubMode('sync')"></button>
      <button type="button" class="btn-lang" id="btnAudioLocal" onclick="setBrowserAudioSubMode('local')"></button>
    </div>
    <span class="pill pill-green pill-btn" id="btnAutoPill" onclick="uiAction('toggle_autoplay')" title="Autoplay"></span>
    <span class="pill pill-btn" id="btnModePill" onclick="uiAction('toggle_mode')" title="Mode"></span>
    <span class="pill pill-amber" id="bsleep" style="display:none"></span>

    <div class="topbar-right">
      <span class="pill pill-btn" id="btnPinLock" style="display:none" onclick="onPinButtonClick()"></span>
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
      <section class="card player-card">
        <div class="card-hdr">
          <span id="lblNowPlaying">Сейчас играет</span>
          <span class="pill pill-cyan" id="playerModeBadge" style="display:none"></span>
        </div>
        <div class="np-top">
          <div class="cover-box" id="coverBox" onclick="openCurrentTrackMenu(event)" oncontextmenu="openCurrentTrackMenu(event)">
            <img id="coverImg" alt="">
            <span id="coverFallback"></span>
          </div>
          <div class="np-info">
            <div class="np-banner" id="np" onclick="openCurrentTrackMenu(event)" oncontextmenu="openCurrentTrackMenu(event)">—</div>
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
          <div class="trans-btns">
            <button type="button" class="ibtn ibtn-red" id="btnStop" onclick="uiAction('stop')"></button>
            <button type="button" class="ibtn ibtn-skip" id="btnPrev" onclick="uiAction('prev')"></button>
            <button type="button" class="ibtn ibtn-play" id="btnPause" onclick="uiAction('pause')"></button>
            <button type="button" class="ibtn ibtn-skip" id="btnSkip" onclick="uiAction('skip')"></button>
            <button type="button" class="ibtn" id="btnLoop" onclick="uiAction('loop')"></button>
          </div>
          <div class="vsep"></div>
          <div class="vol-group">
            <button type="button" class="mute-btn" id="btnMute" onclick="toggleMute()"></button>
            <input type="range" class="vol-slider" min="0" max="100" id="vol" oninput="onVolInput(this.value)">
            <span class="vol-pct" id="volv">50%</span>
          </div>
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
          <div class="bulk-bar" id="musicBulkBar">
            <span class="bulk-count" id="musicBulkCount"></span>
            <button type="button" class="ibtn btn-sm" id="btnBulkAddQueue" onclick="bulkLibAction('queue')"></button>
            <button type="button" class="ibtn btn-sm" id="btnBulkPlayNext" onclick="bulkLibAction('next')"></button>
            <button type="button" class="ibtn ibtn-red btn-sm" id="btnBulkDelete" onclick="bulkLibAction('delete')"></button>
            <div class="bulk-spacer"></div>
            <button type="button" class="ibtn ibtn-icon" id="btnBulkLibClear" onclick="clearLibSelection()"></button>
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
            <button type="button" class="ibtn btn-sm" id="btnClearQueue" onclick="uiAction('clear_queue')"></button>
          </div>
          <div class="bulk-bar" id="queueBulkBar">
            <span class="bulk-count" id="queueBulkCount"></span>
            <button type="button" class="ibtn btn-sm" id="btnBulkQNext" onclick="bulkQueueAction('move_next')"></button>
            <button type="button" class="ibtn ibtn-red btn-sm" id="btnBulkQRemove" onclick="bulkQueueAction('remove')"></button>
            <div class="bulk-spacer"></div>
            <button type="button" class="ibtn ibtn-icon" id="btnBulkQClear" onclick="clearQueueSelection()"></button>
          </div>
          <div class="list-box" id="qlist"></div>
          <div class="pane-foot"><span id="queueHint"></span></div>
        </div>
      </div>
    </div>
  </div>

  <!-- Mobile Mini-Player -->
  <div class="mini-bar" id="miniBar" onclick="setMobileView('player')">
    <div class="mini-cov">
      <img id="miniCovImg" alt="">
      <span id="miniCovFallback"></span>
    </div>
    <div class="mini-title" id="miniTitle">—</div>
    <button type="button" class="mini-btn play" id="miniBtnPause" onclick="event.stopPropagation();uiAction(isPaused?'resume':'pause')"></button>
    <button type="button" class="mini-btn" id="miniBtnSkip" onclick="event.stopPropagation();uiAction('skip')"></button>
  </div>

  <!-- Mobile Bottom Navigation -->
  <nav class="mob-nav" id="mobNav">
    <button type="button" class="mob-tab active" id="mobTabPlayer" onclick="setMobileView('player')"></button>
    <button type="button" class="mob-tab" id="mobTabMusic" onclick="setMobileView('music')"></button>
    <button type="button" class="mob-tab" id="mobTabQueue" onclick="setMobileView('queue')"></button>
    <button type="button" class="mob-tab" id="mobTabEvents" onclick="setMobileView('events')"></button>
  </nav>
</div>

<!-- Context Menu & Confirm Dialog -->
<div class="ctx-backdrop" id="ctxBackdrop" onclick="closeCtxMenu()"></div>
<div class="ctx-menu" id="ctxMenu"></div>

<div class="modal-wrap" id="confirmModal" onclick="closeConfirmModal()">
  <div class="modal-card" onclick="event.stopPropagation()">
    <div class="modal-title" id="confirmTitle"></div>
    <div class="modal-body" id="confirmBody"></div>
    <div class="modal-actions">
      <button type="button" class="ibtn btn-sm" id="confirmCancelBtn" onclick="closeConfirmModal()"></button>
      <button type="button" class="ibtn ibtn-red btn-sm" id="confirmOkBtn"></button>
    </div>
  </div>
</div>

<div class="modal-wrap" id="pinModal" onclick="closePinModal()">
  <div class="modal-card" onclick="event.stopPropagation()">
    <div class="modal-title" id="pinModalTitle"></div>
    <input type="password" class="pin-input" id="pinModalInput" autocomplete="off">
    <div class="pin-err" id="pinModalErr"></div>
    <div class="modal-actions">
      <button type="button" class="ibtn btn-sm" id="pinCancelBtn" onclick="closePinModal()"></button>
      <button type="button" class="ibtn ibtn-play btn-sm" id="pinSubmitBtn" style="width:auto;padding:0 16px" onclick="submitPin()"></button>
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
  seq:'<svg viewBox="0 0 24 24"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>',
  headphones:'<svg viewBox="0 0 24 24"><path d="M3 18v-6a9 9 0 0 1 18 0v6"/><path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z"/></svg>',
  plus:'<svg viewBox="0 0 24 24"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
  folder:'<svg viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
  events:'<svg viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
  lock:'<svg viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>',
  unlock:'<svg viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/></svg>'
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
    musicHint:'ПКМ — меню · Shift/Ctrl — выбор',
    musicHintMob:'Тап по треку — меню действий',
    queueHint:'ПКМ — меню · Shift/Ctrl — выбор',
    queueHintMob:'Тап по треку — меню действий',
    qUser:'Заказ: ',
    qAuto:'Автоплейлист: ',
    qAutoOff:'Автоплейлист: выкл',
    qAutoRand:'Автоплейлист: случайно',
    secUser:'ЗАКАЗАНО ПОЛЬЗОВАТЕЛЯМИ',
    secAuto:'ДАЛЕЕ — АВТОПЛЕЙЛИСТ',
    queueEmpty:'Очередь пуста — выберите трек во вкладке «Музыка»',
    noLogs:'Пока нет событий',
    playerTab:'Плеер',
    browserOn:'В браузере',
    browserOff:'В браузере: выкл',
    modeSync:'Синхронно',
    modeLocal:'Локально',
    browserTip:'Слушать музыку в браузере (синхронно с ботом или автономно)',
    browserBadgeLocal:'Локально в браузере',
    browserBadgeSync:'Синхронно с ботом',
    ctxAddQueue:'Добавить в очередь',
    ctxPlayNext:'Сделать следующим',
    ctxPlayNow:'Играть сейчас',
    ctxRestart:'С начала (0:00)',
    ctxRemoveQueue:'Убрать из очереди',
    ctxShowFolder:'Показать в папке',
    ctxDeleteDisk:'Удалить файл с диска',
    delTitle:'Удалить файл с диска?',
    delBody:'Файл «{name}» будет безвозвратно удалён с компьютера.',
    cancel:'Отмена',
    confirmDel:'Удалить',
    stopBrowserTip:'Остановить плеер в браузере',
    pinLocked:'PIN',
    pinUnlocked:'Админ',
    pinUnlockTip:'Ввести PIN для управления ботом и удаления файлов',
    pinLogoutTip:'Нажмите, чтобы сбросить авторизацию PIN в этом браузере',
    pinTitle:'Введите PIN для доступа',
    pinSubmit:'Войти',
    pinWrong:'Неверный PIN',
    pinRateLimit:'Слишком много попыток, подождите 30 сек',
    selectedCount:'Выбрано: ',
    bulkAddQueue:'В очередь',
    bulkPlayNext:'Следующими',
    bulkRemoveQueue:'Убрать',
    bulkDelete:'Удалить',
    bulkClear:'Снять выделение',
    delMultiTitle:'Удалить файлы с диска?',
    delMultiBody:'Выбранные файлы ({count} шт.) будут безвозвратно удалены с компьютера.',
    bulkHeader:'Выбрано треков: {count}'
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
    musicHint:'Right-click — menu · Shift/Ctrl — select',
    musicHintMob:'Tap any track for actions',
    queueHint:'Right-click — menu · Shift/Ctrl — select',
    queueHintMob:'Tap any track for actions',
    qUser:'User queue: ',
    qAuto:'Autoplay: ',
    qAutoOff:'Autoplay: off',
    qAutoRand:'Autoplay: random',
    secUser:'USER QUEUE',
    secAuto:'UP NEXT — AUTOPLAY',
    queueEmpty:'Queue is empty — pick a track from the Music tab',
    noLogs:'No events yet',
    playerTab:'Player',
    browserOn:'In browser',
    browserOff:'In browser: off',
    modeSync:'Sync',
    modeLocal:'Local',
    browserTip:'Listen in this browser (synced with bot or standalone)',
    browserBadgeLocal:'Local in browser',
    browserBadgeSync:'Synced with bot',
    ctxAddQueue:'Add to queue',
    ctxPlayNext:'Play next',
    ctxPlayNow:'Play now',
    ctxRestart:'Restart from 0:00',
    ctxRemoveQueue:'Remove from queue',
    ctxShowFolder:'Show in folder',
    ctxDeleteDisk:'Delete file from disk',
    delTitle:'Delete file from disk?',
    delBody:'File "{name}" will be permanently deleted from the host PC.',
    cancel:'Cancel',
    confirmDel:'Delete',
    stopBrowserTip:'Stop browser player',
    pinLocked:'PIN',
    pinUnlocked:'Admin',
    pinUnlockTip:'Enter PIN to control the bot and delete files',
    pinLogoutTip:'Click to lock and clear PIN session in this browser',
    pinTitle:'Enter PIN to unlock',
    pinSubmit:'Unlock',
    pinWrong:'Invalid PIN',
    pinRateLimit:'Too many attempts, wait 30s',
    selectedCount:'Selected: ',
    bulkAddQueue:'Add to queue',
    bulkPlayNext:'Play next',
    bulkRemoveQueue:'Remove',
    bulkDelete:'Delete',
    bulkClear:'Clear selection',
    delMultiTitle:'Delete files from disk?',
    delMultiBody:'{count} selected files will be permanently deleted from the host PC.',
    bulkHeader:'Selected tracks: {count}'
  }
};

const LS_KEY='lmb_web_lang';
const LS_WEB_AUTH='lmb_web_auth';
const LS_AUDIO_ON='lmb_browser_audio';
const LS_AUDIO_SUB='lmb_browser_audio_sub';
const LS_AUDIO_CFG='lmb_browser_audio_cfg';
const IS_MOBILE_UA=/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent||'');

let webLang='ru';
let webAuthToken='';
let activeTab='music';
let mobileView='player';
let browserAudioOn=false;
let browserSubMode='sync'; // 'sync' | 'local'
let serverDiscordEnabled=true;
let syncedTrackToken='';
let pendingSyncSeek=null;
let clientPerms={is_local:false,can_control:true,can_admin:false,can_open_folder:false,pin_required:false,pin_unlocked:false};

function isLocalBrowserMode(){
  return browserAudioOn&&(browserSubMode==='local'||!serverDiscordEnabled);
}
function isSyncBrowserMode(){
  return browserAudioOn&&browserSubMode==='sync'&&serverDiscordEnabled;
}
function selectRow(rowEl){
  const parent=rowEl&&rowEl.parentNode;
  if(!parent) return;
  parent.querySelectorAll('.row-item.selected').forEach(el=>el.classList.remove('selected'));
  rowEl.classList.add('selected');
}

const bState={
  current:null,
  userQueue:[],
  autoPool:[],
  history:[],
  vol:70,
  preMute:70,
  auto:true,
  mode:'shuffle',
  loop:'off',
  paused:false
};
let bAudioCtx=null;
let bAnalyser=null;
let bFreqBuf=null;

let bars=Array(N_BARS).fill(0);
let liveBands=null;
let lastWsTime=0;
let seekDragging=false;
let seekGraceUntil=0;
let playing=false;
let isPaused=false;
let isSleeping=false;
let posSeconds=0;
let totalSeconds=0;
let lastTrackName='';
let lastCoverToken='';
let lastWallpaperToken='';
let preMuteVol=50;
let volTimer=null;
let trackData=[];
let lastStatusData=null;
let lastLogsSig='';

let libSelected=new Set();
let libAnchorIdx=-1;
let libRendered=[];
let libRowEls=[];
let libBaseStats='';

let qSelected=new Set();
let qAnchorIdx=-1;
let qRendered=[];
let qRowEls=[];

function qRowKey(e){
  return (e.source||'user')+':'+(e.index||0)+':'+(e.path||e.rel||'');
}

function syncWebWallpaper(tok){
  const clean=tok||'';
  if(clean===lastWallpaperToken) return;
  lastWallpaperToken=clean;
  const bg=g('webBg');
  if(!bg) return;
  if(clean){
    bg.style.backgroundImage="url('/api/wallpaper?v="+encodeURIComponent(clean)+"')";
    document.body.classList.add('has-bg');
  }else{
    document.body.classList.remove('has-bg');
    bg.style.backgroundImage='';
  }
}

function applyRangeSelection(ev,idx,items,keyFn,selSet,anchorIdx){
  const key=keyFn(items[idx]);
  if(ev.shiftKey&&anchorIdx>=0&&anchorIdx<items.length){
    try{const s=window.getSelection();if(s)s.removeAllRanges();}catch(e){}
    if(!ev.ctrlKey&&!ev.metaKey) selSet.clear();
    const lo=Math.min(anchorIdx,idx);
    const hi=Math.max(anchorIdx,idx);
    for(let i=lo;i<=hi;i++) selSet.add(keyFn(items[i]));
    return anchorIdx;
  }
  if(ev.ctrlKey||ev.metaKey){
    if(selSet.has(key)) selSet.delete(key);
    else selSet.add(key);
    return idx;
  }
  selSet.clear();
  selSet.add(key);
  return idx;
}

function getSelectedLibItems(){
  return libRendered.filter(it=>libSelected.has(it.rel));
}

function getSelectedQueueEntries(){
  return qRendered.filter(e=>qSelected.has(qRowKey(e)));
}

function syncLibSelectionUI(){
  const t=WEB_STR[webLang];
  libRowEls.forEach((row,i)=>{
    const it=libRendered[i];
    if(it) row.classList.toggle('selected',libSelected.has(it.rel));
  });
  const count=libSelected.size;
  const bar=g('musicBulkBar');
  const canCtrl=isLocalBrowserMode()||clientPerms.can_control;
  if(bar){
    bar.classList.toggle('open',!isMobileLayout()&&count>1);
    g('musicBulkCount').textContent=t.selectedCount+count;
    g('btnBulkAddQueue').style.display=canCtrl?'inline-flex':'none';
    g('btnBulkPlayNext').style.display=canCtrl?'inline-flex':'none';
    g('btnBulkDelete').style.display=clientPerms.can_admin?'inline-flex':'none';
  }
  if(libBaseStats){
    g('musicStats').textContent=count>1?(libBaseStats+'  ·  '+t.selectedCount+count):libBaseStats;
  }
}

function syncQueueSelectionUI(){
  const t=WEB_STR[webLang];
  qRowEls.forEach((row,i)=>{
    const e=qRendered[i];
    if(e) row.classList.toggle('selected',qSelected.has(qRowKey(e)));
  });
  const count=qSelected.size;
  const bar=g('queueBulkBar');
  const canCtrl=isLocalBrowserMode()||clientPerms.can_control;
  if(bar){
    bar.classList.toggle('open',!isMobileLayout()&&count>1&&canCtrl);
    g('queueBulkCount').textContent=t.selectedCount+count;
  }
}

function clearLibSelection(){
  libSelected.clear();
  libAnchorIdx=-1;
  syncLibSelectionUI();
}

function clearQueueSelection(){
  qSelected.clear();
  qAnchorIdx=-1;
  syncQueueSelectionUI();
}

function bulkLibAction(mode){
  const items=getSelectedLibItems();
  if(!items.length) return;
  if(mode==='delete'){
    if(!clientPerms.can_admin){
      if(clientPerms.pin_required) openPinModal();
      return;
    }
    if(items.length===1) openConfirmDelete(items[0].name,items[0].rel,'',false);
    else openConfirmBulkDelete(items);
    return;
  }
  if(items.length===1){
    uiAction(mode==='next'?'play_next':'play',{rel:items[0].rel,query:items[0].name,dur:items[0].dur||0});
  }else{
    uiAction('bulk_tracks',{mode,items:items.map(it=>({rel:it.rel,query:it.name,dur:it.dur||0}))});
  }
  clearLibSelection();
}

function bulkQueueAction(op){
  const entries=getSelectedQueueEntries();
  if(!entries.length) return;
  const filtered=op==='remove'?entries.filter(e=>e.source==='user'||e.source==='auto'||e.source==='temp_playlist'):entries;
  if(!filtered.length) return;
  if(filtered.length===1){
    const e=filtered[0];
    uiAction('queue_item',{op,source:e.source,index:e.index,path:e.path||'',rel:e.rel||''});
  }else{
    uiAction('bulk_queue_items',{op,items:filtered.map(e=>({source:e.source,index:e.index,path:e.path||'',rel:e.rel||''}))});
  }
  clearQueueSelection();
}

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

const miniCovImg=g('miniCovImg');
miniCovImg.onload=()=>{miniCovImg.style.display='block';g('miniCovFallback').style.display='none';};
miniCovImg.onerror=()=>{miniCovImg.style.display='none';g('miniCovFallback').style.display='flex';};
g('miniCovFallback').innerHTML=SVG.disc;
g('miniBtnSkip').innerHTML=SVG.skip;

const localAudio=g('localAudio');

function isMobileLayout(){
  return window.innerWidth<900;
}

function setMobileView(v){
  mobileView=v;
  g('appRoot').setAttribute('data-mview',v);
  if(v==='music'||v==='queue') switchTab(v);
  ['Player','Music','Queue','Events'].forEach(k=>{
    const btn=g('mobTab'+k);
    if(btn) btn.classList.toggle('active',k.toLowerCase()===v);
  });
}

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
  g('btnBulkAddQueue').innerHTML=SVG.plus+'<span>'+t.bulkAddQueue+'</span>';
  g('btnBulkPlayNext').innerHTML=SVG.next+'<span>'+t.bulkPlayNext+'</span>';
  g('btnBulkDelete').innerHTML=SVG.trash+'<span>'+t.bulkDelete+'</span>';
  g('btnBulkLibClear').innerHTML=SVG.x;
  g('btnBulkLibClear').title=t.bulkClear;
  g('btnBulkQNext').innerHTML=SVG.next+'<span>'+t.bulkPlayNext+'</span>';
  g('btnBulkQRemove').innerHTML=SVG.x+'<span>'+t.bulkRemoveQueue+'</span>';
  g('btnBulkQClear').innerHTML=SVG.x;
  g('btnBulkQClear').title=t.bulkClear;
  g('btnStop').title=isLocalBrowserMode()?t.stopBrowserTip:t.tipStop;
  g('btnPrev').title=t.tipPrev;
  g('btnSkip').title=t.tipSkip;
  g('btnMute').title=t.tipMute;
  g('musicHint').textContent=isMobileLayout()?t.musicHintMob:t.musicHint;
  g('queueHint').textContent=isMobileLayout()?t.queueHintMob:t.queueHint;
  g('tabBtnMusic').innerHTML=SVG.music+'<span>'+t.musicTab+'</span>';
  g('mobTabPlayer').innerHTML=SVG.disc+'<span>'+t.playerTab+'</span>';
  g('mobTabMusic').innerHTML=SVG.music+'<span>'+t.musicTab+'</span>';
  g('mobTabEvents').innerHTML=SVG.events+'<span>'+t.events+'</span>';
  g('btnLangRu').classList.toggle('active',webLang==='ru');
  g('btnLangEn').classList.toggle('active',webLang==='en');
  syncBrowserToggleUI();
  renderEffectiveUI();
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
  const canSeekNow=()=>wrap.classList.contains('seekable')&&totalSeconds>0;
  const ratioFromEv=(ev)=>{
    const r=bg.getBoundingClientRect();
    const cx=(ev.touches&&ev.touches[0])?ev.touches[0].clientX:ev.clientX;
    return Math.max(0,Math.min(1,(cx-r.left)/Math.max(1,r.width)));
  };
  const preview=(ratio)=>{
    g('pf').style.width=(ratio*100)+'%';
    g('ct').textContent=fmt(Math.round(ratio*totalSeconds));
  };
  let lastRatio=0;
  wrap.addEventListener('pointerdown',(ev)=>{
    if(!canSeekNow()) return;
    if(ev.button!==undefined&&ev.button!==0) return;
    ev.preventDefault();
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
  const finishSeek=()=>{
    if(!seekDragging) return;
    seekDragging=false;
    wrap.classList.remove('dragging');
    if(canSeekNow()){
      const sec=Math.max(0,Math.min(totalSeconds-1,Math.round(lastRatio*totalSeconds)));
      posSeconds=sec;
      seekGraceUntil=Date.now()+1800;
      updateProgressDOM();
      uiAction('seek',{seconds:sec});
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

function sampleBrowserSpectrum(){
  if(!browserAudioOn||!playing) return null;
  if(bAnalyser&&bFreqBuf){
    bAnalyser.getByteFrequencyData(bFreqBuf);
    const out=[];
    const bins=bFreqBuf.length;
    for(let i=0;i<N_BARS;i++){
      const idx=Math.min(bins-1,Math.floor(Math.pow(i/N_BARS,1.45)*(bins*0.78))+1);
      const tilt=1+i*0.03;
      out.push(Math.min(1,Math.pow((bFreqBuf[idx]/255)*tilt,0.85)));
    }
    return out;
  }
  if(document.hidden) return null;
  const t=Date.now()/1000;
  const out=[];
  for(let i=0;i<N_BARS;i++){
    const w=((Math.sin(t*4.4+i*.65)+Math.sin(t*2.6+i*1.2)+Math.sin(t*6.2+i*.35))/3+1)/2;
    out.push(Math.min(1,0.12+w*0.76));
  }
  return out;
}

function tickSpectrum(){
  if(document.hidden) return;
  const srcBands=isLocalBrowserMode()?sampleBrowserSpectrum():((playing&&liveBands&&(Date.now()-lastWsTime<400))?liveBands:(isSyncBrowserMode()?sampleBrowserSpectrum():null));
  const allIdle=!playing&&bars.every(b=>b<0.02);
  if(!srcBands){
    bars=bars.map(b=>b*0.72);
  }else{
    bars=bars.map((b,i)=>{
      const target=Math.min(1,Math.max(0.06,(srcBands[i]||0)*1.15));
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
  if(isLocalBrowserMode()){
    if(!isNaN(localAudio.currentTime)) posSeconds=Math.floor(localAudio.currentTime);
    if(localAudio.duration&&isFinite(localAudio.duration)) totalSeconds=Math.floor(localAudio.duration);
  }else{
    if(totalSeconds>0) posSeconds=Math.min(posSeconds+1,totalSeconds);
    else posSeconds+=1;
  }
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
  g('mobTabQueue').innerHTML=SVG.queue+'<span>'+t.queueTab+'</span><span class="mob-badge" id="mobQueueBadge" style="'+(uTotal>0?'display:inline-block':'display:none')+'">'+uTotal+'</span>';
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
    qRendered=[];
    qRowEls=[];
    qSelected.clear();
    qAnchorIdx=-1;
    syncQueueSelectionUI();
    const emp=document.createElement('div');
    emp.className='empty-msg';
    emp.textContent=(autoOn&&autoRand)?t.qAutoRand:t.queueEmpty;
    el.appendChild(emp);
    return;
  }

  qRendered=[];
  qRowEls=[];
  const validKeys=new Set();
  uItems.forEach(it=>validKeys.add(qRowKey(it)));
  aItems.forEach(it=>validKeys.add(qRowKey(it)));
  for(const k of Array.from(qSelected)){
    if(!validKeys.has(k)) qSelected.delete(k);
  }

  const buildQueueRow=(entry,idx,isAuto)=>{
    const flatIdx=qRendered.length;
    qRendered.push(entry);
    const key=qRowKey(entry);
    const row=document.createElement('div');
    row.className='row-item'+(isAuto?' auto-row':'')+(qSelected.has(key)?' selected':'');
    row.onclick=(ev)=>{
      if(isMobileLayout()||ev.pointerType==='touch'){
        selectRow(row);
        openTrackMenu(ev,{type:'queue',entry});
        return;
      }
      qAnchorIdx=applyRangeSelection(ev,flatIdx,qRendered,qRowKey,qSelected,qAnchorIdx);
      syncQueueSelectionUI();
    };
    row.oncontextmenu=(ev)=>{
      ev.preventDefault();
      if(!qSelected.has(key)){
        qSelected.clear();
        qSelected.add(key);
        qAnchorIdx=flatIdx;
        syncQueueSelectionUI();
      }
      if(!isMobileLayout()&&qSelected.size>1){
        openBulkTrackMenu(ev,'queue',getSelectedQueueEntries());
      }else{
        openTrackMenu(ev,{type:'queue',entry});
      }
    };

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
    qRowEls.push(row);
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
  syncQueueSelectionUI();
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

function syncMiniBar(activeTrack,titleText,coverSrc){
  const mb=g('miniBar');
  mb.classList.toggle('visible',Boolean(activeTrack));
  g('miniTitle').textContent=titleText||'—';
  g('miniBtnPause').innerHTML=isPaused?SVG.play:SVG.pause;
  if(coverSrc){
    if(miniCovImg.getAttribute('src')!==coverSrc) miniCovImg.src=coverSrc;
  }else{
    miniCovImg.removeAttribute('src');
    miniCovImg.style.display='none';
    g('miniCovFallback').style.display='flex';
  }
}

function syncBrowserToggleUI(){
  const t=WEB_STR[webLang];
  const btn=g('btnBrowserAudio');
  btn.innerHTML=SVG.headphones+'<span>'+(browserAudioOn?t.browserOn:t.browserOff)+'</span>';
  btn.title=t.browserTip;
  btn.className='pill pill-btn '+(browserAudioOn?'pill-cyan':'');

  const seg=g('audioModeSeg');
  seg.style.display=(browserAudioOn&&serverDiscordEnabled)?'inline-flex':'none';
  const bs=g('btnAudioSync');
  const bl=g('btnAudioLocal');
  bs.textContent=t.modeSync;
  bl.textContent=t.modeLocal;
  bs.classList.toggle('active',browserSubMode==='sync');
  bl.classList.toggle('active',browserSubMode==='local');

  const badge=g('playerModeBadge');
  badge.textContent=isLocalBrowserMode()?t.browserBadgeLocal:t.browserBadgeSync;
  badge.style.display=browserAudioOn?'inline-flex':'none';
  g('btnStop').title=isLocalBrowserMode()?t.stopBrowserTip:t.tipStop;
  syncPinLockUI();
}

function syncPinLockUI(){
  const t=WEB_STR[webLang];
  const b=g('btnPinLock');
  if(!clientPerms.pin_required){
    b.style.display='none';
    return;
  }
  b.style.display='inline-flex';
  if(clientPerms.pin_unlocked){
    b.className='pill pill-btn pill-green';
    b.innerHTML=SVG.unlock+'<span>'+t.pinUnlocked+'</span>';
    b.title=t.pinLogoutTip;
  }else{
    b.className='pill pill-btn pill-amber';
    b.innerHTML=SVG.lock+'<span>'+t.pinLocked+'</span>';
    b.title=t.pinUnlockTip;
  }
}

function onPinButtonClick(){
  if(clientPerms.pin_unlocked){
    webAuthToken='';
    try{localStorage.removeItem(LS_WEB_AUTH);}catch(e){}
    fetchStatus();
  }else{
    openPinModal();
  }
}

function openPinModal(){
  const t=WEB_STR[webLang];
  g('pinModalTitle').textContent=t.pinTitle;
  g('pinCancelBtn').textContent=t.cancel;
  g('pinSubmitBtn').textContent=t.pinSubmit;
  const err=g('pinModalErr');
  err.textContent='';
  err.classList.remove('show');
  const inp=g('pinModalInput');
  inp.value='';
  g('pinModal').classList.add('open');
  setTimeout(()=>inp.focus(),40);
}

function closePinModal(){
  g('pinModal').classList.remove('open');
}

async function submitPin(){
  const t=WEB_STR[webLang];
  const pin=g('pinModalInput').value.trim();
  if(!pin) return;
  const err=g('pinModalErr');
  err.classList.remove('show');
  try{
    const r=await fetch('/api/auth',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({pin})
    });
    if(r.status===429){
      err.textContent=t.pinRateLimit;
      err.classList.add('show');
      return;
    }
    if(!r.ok){
      err.textContent=t.pinWrong;
      err.classList.add('show');
      return;
    }
    const d=await r.json();
    if(d&&d.token){
      webAuthToken=d.token;
      try{localStorage.setItem(LS_WEB_AUTH,webAuthToken);}catch(e){}
      closePinModal();
      await fetchStatus();
    }
  }catch(e){}
}
g('pinModalInput').addEventListener('keydown',(ev)=>{if(ev.key==='Enter') submitPin();});

function saveBrowserCfg(){
  try{
    localStorage.setItem(LS_AUDIO_SUB,browserSubMode);
    localStorage.setItem(LS_AUDIO_CFG,JSON.stringify({
      vol:bState.vol,auto:bState.auto,mode:bState.mode,loop:bState.loop
    }));
  }catch(e){}
}

function loadBrowserCfg(){
  try{
    browserAudioOn=localStorage.getItem(LS_AUDIO_ON)==='1';
    const sub=localStorage.getItem(LS_AUDIO_SUB);
    if(sub==='sync'||sub==='local') browserSubMode=sub;
    const raw=localStorage.getItem(LS_AUDIO_CFG);
    if(raw){
      const c=JSON.parse(raw);
      if(typeof c.vol==='number') bState.vol=Math.max(0,Math.min(100,c.vol));
      if(bState.vol>0) bState.preMute=bState.vol;
      if(typeof c.auto==='boolean') bState.auto=c.auto;
      if(c.mode==='shuffle'||c.mode==='sequential') bState.mode=c.mode;
      if(c.loop==='off'||c.loop==='track'||c.loop==='queue') bState.loop=c.loop;
    }
  }catch(e){}
  localAudio.volume=bState.vol/100;
}

function ensureDesktopAnalyser(){
  if(IS_MOBILE_UA||bAnalyser) return;
  try{
    const Ctx=window.AudioContext||window.webkitAudioContext;
    if(!Ctx) return;
    bAudioCtx=new Ctx();
    const src=bAudioCtx.createMediaElementSource(localAudio);
    bAnalyser=bAudioCtx.createAnalyser();
    bAnalyser.fftSize=128;
    bAnalyser.smoothingTimeConstant=0.7;
    bFreqBuf=new Uint8Array(bAnalyser.frequencyBinCount);
    src.connect(bAnalyser);
    bAnalyser.connect(bAudioCtx.destination);
  }catch(e){}
}

function updateMediaSession(){
  if(!('mediaSession' in navigator)) return;
  if(!browserAudioOn){
    try{navigator.mediaSession.playbackState='none';}catch(e){}
    return;
  }
  if(isLocalBrowserMode()){
    if(!bState.current){
      try{navigator.mediaSession.playbackState='none';}catch(e){}
      return;
    }
    const cur=bState.current;
    const artUrl=location.origin+'/api/track_cover?rel='+encodeURIComponent(cur.rel);
    try{
      navigator.mediaSession.metadata=new MediaMetadata({
        title:cur.name,
        artist:'Local Music Bot',
        artwork:[{src:artUrl,sizes:'512x512'}]
      });
      navigator.mediaSession.playbackState=bState.paused?'paused':'playing';
    }catch(e){}
    updateMediaPositionState();
    return;
  }
  const d=lastStatusData;
  if(!d||!d.now_playing){
    try{navigator.mediaSession.playbackState='none';}catch(e){}
    return;
  }
  const artUrl=d.cover_token?(location.origin+'/api/cover?v='+encodeURIComponent(d.cover_token)):'';
  try{
    navigator.mediaSession.metadata=new MediaMetadata({
      title:d.now_playing,
      artist:d.bot_name||'Local Music Bot',
      artwork:artUrl?[{src:artUrl,sizes:'512x512'}]:[]
    });
    navigator.mediaSession.playbackState=d.is_paused?'paused':(d.is_playing?'playing':'none');
  }catch(e){}
  updateMediaPositionState();
}

function updateMediaPositionState(){
  if(!('mediaSession' in navigator)||!navigator.mediaSession.setPositionState) return;
  if(!browserAudioOn) return;
  const dur=(localAudio.duration&&isFinite(localAudio.duration))?localAudio.duration:(isLocalBrowserMode()?(bState.current?.dur||0):(lastStatusData?.duration||0));
  if(dur>0){
    try{
      navigator.mediaSession.setPositionState({
        duration:dur,
        playbackRate:localAudio.playbackRate||1,
        position:Math.min(dur,Math.max(0,localAudio.currentTime||0))
      });
    }catch(e){}
  }
}

function bindMediaSessionHandlers(){
  if(!('mediaSession' in navigator)) return;
  const bind=(act,fn)=>{try{navigator.mediaSession.setActionHandler(act,fn);}catch(e){}};
  bind('play',()=>{if(isLocalBrowserMode()) bResume(); else if(isSyncBrowserMode()) action('resume');});
  bind('pause',()=>{if(isLocalBrowserMode()) bPause(); else if(isSyncBrowserMode()) action('pause');});
  bind('previoustrack',()=>{if(isLocalBrowserMode()) bPrev(); else if(isSyncBrowserMode()) action('prev');});
  bind('nexttrack',()=>{if(isLocalBrowserMode()) bSkip(); else if(isSyncBrowserMode()) action('skip');});
  bind('stop',()=>{if(isLocalBrowserMode()) bStop(); else if(isSyncBrowserMode()) toggleBrowserAudio();});
  bind('seekto',(det)=>{
    if(!det||typeof det.seekTime!=='number') return;
    const s=Math.floor(det.seekTime);
    if(isLocalBrowserMode()) bSeek(s);
    else if(isSyncBrowserMode()){try{localAudio.currentTime=s;}catch(e){} action('seek',{seconds:s});}
  });
  bind('seekbackward',(det)=>{
    const s=Math.max(0,Math.floor((localAudio.currentTime||0)-(det.seekOffset||10)));
    if(isLocalBrowserMode()) bSeek(s);
    else if(isSyncBrowserMode()){try{localAudio.currentTime=s;}catch(e){} action('seek',{seconds:s});}
  });
  bind('seekforward',(det)=>{
    const s=Math.floor((localAudio.currentTime||0)+(det.seekOffset||10));
    if(isLocalBrowserMode()) bSeek(s);
    else if(isSyncBrowserMode()){try{localAudio.currentTime=s;}catch(e){} action('seek',{seconds:s});}
  });
}
bindMediaSessionHandlers();

function bRefillAutoPool(){
  if(!bState.auto||trackData.length===0){bState.autoPool=[];return;}
  if(bState.mode==='shuffle'){
    const copy=trackData.slice();
    for(let i=copy.length-1;i>0;i--){
      const j=Math.floor(Math.random()*(i+1));
      const tmp=copy[i];copy[i]=copy[j];copy[j]=tmp;
    }
    bState.autoPool=copy;
  }else{
    let startIdx=0;
    if(bState.current){
      const ci=trackData.findIndex(x=>x.rel===bState.current.rel);
      if(ci>=0) startIdx=(ci+1)%trackData.length;
    }
    bState.autoPool=trackData.slice(startIdx).concat(trackData.slice(0,startIdx));
  }
}

function bBuildSnapshot(){
  if(bState.auto&&bState.autoPool.length===0&&trackData.length>0) bRefillAutoPool();
  const uItems=bState.userQueue.map((t,i)=>({
    path:t.rel,rel:t.rel,name:t.name,duration:t.dur||0,source:'user',index:i
  }));
  const aItems=bState.auto?bState.autoPool.slice(0,30).map((t,i)=>({
    path:t.rel,rel:t.rel,name:t.name,duration:t.dur||0,source:'temp_playlist',index:i
  })):[];
  return {
    user_items:uItems,
    user_total:uItems.length,
    auto_items:aItems,
    auto_total:bState.auto?bState.autoPool.length:0,
    autoplay_enabled:bState.auto,
    auto_random_live:false
  };
}

function bStartTrack(item,pushPrev=true){
  if(!item||!item.rel) return;
  if(pushPrev&&bState.current&&bState.current.rel!==item.rel){
    if(bState.history[bState.history.length-1]?.rel!==bState.current.rel){
      bState.history.push(bState.current);
      if(bState.history.length>30) bState.history.shift();
    }
  }
  bState.current={name:item.name,rel:item.rel,dur:item.dur||0};
  bState.paused=false;
  ensureDesktopAnalyser();
  if(bAudioCtx&&bAudioCtx.state==='suspended'){bAudioCtx.resume().catch(()=>{});}
  localAudio.src='/api/stream?rel='+encodeURIComponent(item.rel);
  localAudio.volume=bState.vol/100;
  posSeconds=0;
  totalSeconds=item.dur||0;
  localAudio.play().catch(()=>{bState.paused=true;renderEffectiveUI();});
  updateMediaSession();
  renderEffectiveUI();
}

function bPlayNextFromQueues(fromNaturalEnd=false){
  if(fromNaturalEnd&&bState.loop==='track'&&bState.current){
    bStartTrack(bState.current,false);
    return;
  }
  if(bState.current){
    const prev=bState.current;
    if(bState.history[bState.history.length-1]?.rel!==prev.rel){
      bState.history.push(prev);
      if(bState.history.length>30) bState.history.shift();
    }
    if(bState.loop==='queue'){
      bState.userQueue.push(prev);
    }
  }
  if(bState.userQueue.length>0){
    const nxt=bState.userQueue.shift();
    bStartTrack(nxt,false);
    return;
  }
  if(bState.auto&&trackData.length>0){
    if(bState.autoPool.length===0) bRefillAutoPool();
    const nxt=bState.autoPool.shift();
    if(nxt){bStartTrack(nxt,false);return;}
  }
  bStop();
}

function bPause(){
  if(!bState.current) return;
  localAudio.pause();
  bState.paused=true;
  updateMediaSession();
  renderEffectiveUI();
}

function bResume(){
  if(!bState.current){
    bPlayNextFromQueues(false);
    return;
  }
  if(bAudioCtx&&bAudioCtx.state==='suspended'){bAudioCtx.resume().catch(()=>{});}
  localAudio.play().then(()=>{
    bState.paused=false;
    updateMediaSession();
    renderEffectiveUI();
  }).catch(()=>{});
}

function bSkip(){
  bPlayNextFromQueues(false);
}

function bPrev(){
  if(bState.history.length===0){
    if(bState.current&&(localAudio.currentTime||0)>3){bSeek(0);}
    return;
  }
  const prev=bState.history.pop();
  if(bState.current&&bState.current.rel!==prev.rel){
    bState.userQueue.unshift(bState.current);
  }
  bStartTrack(prev,false);
}

function bStop(){
  localAudio.pause();
  localAudio.removeAttribute('src');
  localAudio.load();
  bState.current=null;
  bState.userQueue=[];
  bState.paused=false;
  posSeconds=0;
  totalSeconds=0;
  updateMediaSession();
  renderEffectiveUI();
}

function bSeek(sec){
  if(!bState.current) return;
  const target=Math.max(0,sec);
  if(localAudio.readyState>=1){
    try{localAudio.currentTime=target;}catch(e){}
  }else{
    const once=()=>{try{localAudio.currentTime=target;}catch(e){} localAudio.removeEventListener('loadedmetadata',once);};
    localAudio.addEventListener('loadedmetadata',once);
  }
  posSeconds=target;
  updateProgressDOM();
  updateMediaPositionState();
}

localAudio.addEventListener('ended',()=>{
  if(isLocalBrowserMode()) bPlayNextFromQueues(true);
});
localAudio.addEventListener('loadedmetadata',()=>{
  if(isSyncBrowserMode()&&pendingSyncSeek!==null){
    try{localAudio.currentTime=Math.max(0,pendingSyncSeek);}catch(e){}
    pendingSyncSeek=null;
    updateMediaPositionState();
    return;
  }
  if(!isLocalBrowserMode()) return;
  if(localAudio.duration&&isFinite(localAudio.duration)){
    totalSeconds=Math.floor(localAudio.duration);
    if(bState.current) bState.current.dur=totalSeconds;
    updateProgressDOM();
    updateMediaPositionState();
  }
});
localAudio.addEventListener('play',()=>{if(isLocalBrowserMode()){bState.paused=false;updateMediaSession();renderEffectiveUI();}});
localAudio.addEventListener('pause',()=>{if(isLocalBrowserMode()&&bState.current&&!localAudio.ended){bState.paused=true;updateMediaSession();renderEffectiveUI();}});

function syncAudioStreamWithBot(d){
  if(!isSyncBrowserMode()) return;
  const tok=d&&d.track_token&&d.now_playing&&!d.is_sleeping?d.track_token:'';
  if(!tok){
    if(syncedTrackToken){
      syncedTrackToken='';
      pendingSyncSeek=null;
      localAudio.pause();
      localAudio.removeAttribute('src');
      localAudio.load();
      updateMediaSession();
    }
    return;
  }
  ensureDesktopAnalyser();
  if(bAudioCtx&&bAudioCtx.state==='suspended'&&d.is_playing&&!d.is_paused){
    bAudioCtx.resume().catch(()=>{});
  }
  localAudio.volume=bState.vol/100;
  const srvPos=Math.max(0,Number(d.position)||0);

  if(tok!==syncedTrackToken){
    syncedTrackToken=tok;
    pendingSyncSeek=srvPos>1?srvPos:null;
    localAudio.src='/api/stream?current=1&t='+encodeURIComponent(tok);
    if(d.is_playing&&!d.is_paused){
      localAudio.play().catch(()=>{});
    }else{
      localAudio.pause();
    }
    updateMediaSession();
    return;
  }

  if(localAudio.readyState>=1&&pendingSyncSeek===null&&Date.now()>seekGraceUntil){
    const curPos=localAudio.currentTime||0;
    if(Math.abs(curPos-srvPos)>2.6){
      try{localAudio.currentTime=srvPos;}catch(e){}
    }
  }
  if(d.is_paused||!d.is_playing){
    if(!localAudio.paused) localAudio.pause();
  }else if(localAudio.paused){
    localAudio.play().catch(()=>{});
  }
  updateMediaSession();
}

function resetAudioElement(){
  syncedTrackToken='';
  pendingSyncSeek=null;
  localAudio.pause();
  localAudio.removeAttribute('src');
  localAudio.load();
}

function toggleBrowserAudio(){
  browserAudioOn=!browserAudioOn;
  try{localStorage.setItem(LS_AUDIO_ON,browserAudioOn?'1':'0');}catch(e){}
  resetAudioElement();
  bState.current=null;
  bState.paused=false;
  if(!browserAudioOn){
    try{if('mediaSession' in navigator) navigator.mediaSession.playbackState='none';}catch(e){}
  }else{
    localAudio.volume=bState.vol/100;
  }
  syncBrowserToggleUI();
  renderEffectiveUI();
}

function setBrowserAudioSubMode(sub){
  if(sub!=='sync'&&sub!=='local') return;
  if(browserSubMode===sub) return;
  browserSubMode=sub;
  resetAudioElement();
  bState.current=null;
  bState.paused=false;
  saveBrowserCfg();
  syncBrowserToggleUI();
  renderEffectiveUI();
}

function findLibraryItem(extra){
  if(!extra) return null;
  if(extra.rel){
    const f=trackData.find(x=>x.rel===extra.rel);
    if(f) return f;
  }
  if(extra.query){
    const f=trackData.find(x=>x.name===extra.query);
    if(f) return f;
  }
  return extra.rel?{name:extra.query||extra.rel,rel:extra.rel,dur:extra.dur||0}:null;
}

function renderBrowserStatusToDOM(){
  const t=WEB_STR[webLang];
  if(lastStatusData){
    g('sdot').className='sdot'+(lastStatusData.running?' on':'');
    g('stext').textContent=lastStatusData.running?t.running:t.stopped;
    const bn=g('bname');
    if(lastStatusData.bot_name&&lastStatusData.bot_name!=='Unknown'){bn.textContent=lastStatusData.bot_name;bn.style.display='inline-flex';}
    else bn.style.display='none';
    renderLogs(lastStatusData.logs||[]);
  }
  g('bsleep').style.display='none';

  const ap=g('btnAutoPill');
  ap.textContent=bState.auto?t.autoOn:t.autoOff;
  ap.className='pill pill-btn '+(bState.auto?'pill-green':'');

  const mp=g('btnModePill');
  const isShuf=bState.mode==='shuffle';
  mp.innerHTML=(isShuf?SVG.shuffle:SVG.seq)+'<span>'+(isShuf?t.shuffle:t.sequential)+'</span>';

  const cur=bState.current;
  const hasActive=Boolean(cur);
  isPaused=Boolean(cur&&bState.paused);
  playing=Boolean(cur&&!bState.paused);

  const npText=cur?cur.name:'—';
  lastTrackName=cur?cur.name:'';
  g('np').textContent=npText;
  g('np').classList.toggle('clickable',hasActive);
  g('coverBox').classList.toggle('clickable',hasActive);

  const bp=g('btnPause');
  bp.disabled=!hasActive&&trackData.length===0;
  bp.innerHTML=(!hasActive||isPaused)?SVG.play:SVG.pause;
  bp.title=(!hasActive||isPaused)?t.tipResume:t.tipPause;
  bp.onclick=()=>uiAction((!hasActive||isPaused)?'resume':'pause');

  g('btnPrev').disabled=false;
  g('btnSkip').disabled=!hasActive&&bState.userQueue.length===0&&!bState.auto;
  g('btnStop').disabled=!hasActive&&bState.userQueue.length===0;

  const bl=g('btnLoop');
  bl.disabled=false;
  bl.innerHTML=bState.loop==='track'?SVG.repeat1:SVG.repeat;
  bl.classList.toggle('ibtn-active',bState.loop!=='off');
  bl.title=bState.loop==='track'?t.tipLoopTrack:(bState.loop==='queue'?t.tipLoopQueue:t.tipLoopOff);

  g('progWrap').classList.toggle('seekable',Boolean(hasActive&&totalSeconds>0));

  g('coverFallback').innerHTML=SVG.disc;
  let covUrl='';
  if(cur&&cur.rel){
    covUrl='/api/track_cover?rel='+encodeURIComponent(cur.rel);
    if(lastCoverToken!=='b:'+cur.rel){
      lastCoverToken='b:'+cur.rel;
      coverImg.src=covUrl;
    }
  }else if(lastCoverToken!==''){
    lastCoverToken='';
    coverImg.removeAttribute('src');
    coverImg.style.display='none';
    g('coverFallback').style.display='flex';
  }

  if(document.activeElement!==g('vol')){
    g('vol').value=bState.vol;
    g('volv').textContent=bState.vol+'%';
    setVolSliderFill(bState.vol);
  }

  updateProgressDOM();
  syncMiniBar(hasActive,npText,covUrl);
  renderQueueSnapshot(bBuildSnapshot());
}

function renderEffectiveUI(){
  if(isLocalBrowserMode()){
    renderBrowserStatusToDOM();
  }else if(lastStatusData){
    applyStatusToDOM(lastStatusData);
  }
}

function applyStatusToDOM(d){
  if(d.permissions){
    clientPerms=d.permissions;
    syncPinLockUI();
  }
  syncWebWallpaper(d.wallpaper_token||'');
  syncLibSelectionUI();
  syncQueueSelectionUI();
  const prevDisc=serverDiscordEnabled;
  serverDiscordEnabled=d.discord_enabled!==false;
  if(!serverDiscordEnabled){
    let hasSavedPref=false;
    try{hasSavedPref=localStorage.getItem(LS_AUDIO_ON)!==null;}catch(e){}
    if(!hasSavedPref&&!browserAudioOn){
      browserAudioOn=true;
      localAudio.volume=bState.vol/100;
    }
  }
  if(prevDisc!==serverDiscordEnabled) syncBrowserToggleUI();
  if(isLocalBrowserMode()){
    renderBrowserStatusToDOM();
    if(d.track_count!==undefined&&d.track_count!==trackData.length) loadTracks(false);
    return;
  }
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
  g('np').classList.toggle('clickable',hasActiveTrack);
  g('coverBox').classList.toggle('clickable',hasActiveTrack);

  const bp=g('btnPause');
  bp.disabled=!hasActiveTrack||!clientPerms.can_control;
  bp.innerHTML=isPaused?SVG.play:SVG.pause;
  bp.title=isPaused?t.tipResume:t.tipPause;
  bp.onclick=()=>uiAction(isPaused?'resume':'pause');

  g('btnPrev').disabled=!d.running||!clientPerms.can_control;
  g('btnSkip').disabled=!hasActiveTrack||!clientPerms.can_control;
  g('btnStop').disabled=!d.running||!clientPerms.can_admin;

  const lmode=d.loop_mode||'off';
  const bl=g('btnLoop');
  bl.disabled=!d.running||!clientPerms.can_control;
  bl.innerHTML=lmode==='track'?SVG.repeat1:SVG.repeat;
  bl.classList.toggle('ibtn-active',lmode!=='off');
  bl.title=lmode==='track'?t.tipLoopTrack:(lmode==='queue'?t.tipLoopQueue:t.tipLoopOff);

  g('progWrap').classList.toggle('seekable',Boolean(hasActiveTrack&&(d.duration||0)>0&&clientPerms.can_control));

  const coverToken=d.cover_token||'';
  g('coverFallback').innerHTML=isSleeping?SVG.moon:SVG.disc;
  const covUrl=coverToken?('/api/cover?v='+encodeURIComponent(coverToken)):'';
  if(coverToken!==lastCoverToken){
    lastCoverToken=coverToken;
    if(covUrl){
      coverImg.src=covUrl;
    }else{
      coverImg.removeAttribute('src');
      coverImg.style.display='none';
      g('coverFallback').style.display='flex';
    }
  }

  const vol=(d.volume!==undefined)?d.volume:50;
  if(vol>0) preMuteVol=vol;
  const dispVol=isSyncBrowserMode()?bState.vol:vol;
  if(document.activeElement!==g('vol')){
    g('vol').value=dispVol;
    g('volv').textContent=dispVol+'%';
    setVolSliderFill(dispVol);
  }

  totalSeconds=d.duration||0;
  if(d.now_playing!==lastTrackName||(Date.now()>seekGraceUntil&&Math.abs((d.position||0)-posSeconds)>2)||!playing){
    posSeconds=d.position||0;
    lastTrackName=d.now_playing||'';
  }
  updateProgressDOM();
  syncMiniBar(hasActiveTrack,npText,covUrl);
  renderQueueSnapshot(d.queue_snapshot||null);
  renderLogs(d.logs||[]);
  syncAudioStreamWithBot(d);

  if(d.track_count!==undefined&&d.track_count!==trackData.length){
    loadTracks(false);
  }
}

function authHeaders(extra={}){
  return webAuthToken?{...extra,'X-Web-Auth':webAuthToken}:{...extra};
}

async function fetchStatus(){
  try{
    const r=await fetch('/api/status',{headers:authHeaders()});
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
    const r=await fetch('/api/action',{
      method:'POST',
      headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({action:a,...extra})
    });
    if(r.status===403&&clientPerms.pin_required&&!clientPerms.pin_unlocked){
      openPinModal();
    }
  }catch(e){}
  setTimeout(fetchStatus,200);
}

function uiAction(a,extra={}){
  if(a==='open_folder'||a==='delete_file'||a==='bulk_delete_files'){
    if((a==='delete_file'||a==='bulk_delete_files')&&!clientPerms.can_admin&&clientPerms.pin_required){openPinModal();return;}
    return action(a,extra);
  }
  if(!isLocalBrowserMode()){
    if(!clientPerms.can_control&&clientPerms.pin_required){openPinModal();return;}
    if(a==='stop'&&!clientPerms.can_admin&&clientPerms.pin_required){openPinModal();return;}
    if(isSyncBrowserMode()&&a==='seek'&&typeof extra.seconds==='number'){
      try{localAudio.currentTime=Math.max(0,extra.seconds);}catch(e){}
    }
    return action(a,extra);
  }
  if(a==='pause') bPause();
  else if(a==='resume') bResume();
  else if(a==='skip') bSkip();
  else if(a==='prev') bPrev();
  else if(a==='stop') bStop();
  else if(a==='seek') bSeek(extra.seconds||0);
  else if(a==='loop'){
    const order=['off','track','queue'];
    bState.loop=order[(order.indexOf(bState.loop)+1)%3];
    saveBrowserCfg();
    renderEffectiveUI();
  }else if(a==='toggle_autoplay'){
    bState.auto=!bState.auto;
    bRefillAutoPool();
    saveBrowserCfg();
    renderEffectiveUI();
  }else if(a==='toggle_mode'){
    bState.mode=bState.mode==='shuffle'?'sequential':'shuffle';
    bRefillAutoPool();
    saveBrowserCfg();
    renderEffectiveUI();
  }else if(a==='clear_queue'){
    bState.userQueue=[];
    renderEffectiveUI();
  }else if(a==='play'){
    const it=findLibraryItem(extra);
    if(it){
      if(!bState.current) bStartTrack(it);
      else{bState.userQueue.push(it);renderEffectiveUI();}
    }
  }else if(a==='play_next'){
    const it=findLibraryItem(extra);
    if(it){
      if(!bState.current) bStartTrack(it);
      else{bState.userQueue.unshift(it);renderEffectiveUI();}
    }
  }else if(a==='play_now'){
    const it=findLibraryItem(extra);
    if(it) bStartTrack(it);
  }else if(a==='bulk_tracks'){
    const resolved=(extra.items||[]).map(x=>findLibraryItem(x)).filter(Boolean);
    if(!resolved.length) return;
    if(extra.mode==='next'){
      if(!bState.current){
        bStartTrack(resolved[0]);
        for(let i=resolved.length-1;i>=1;i--) bState.userQueue.unshift(resolved[i]);
      }else{
        for(let i=resolved.length-1;i>=0;i--) bState.userQueue.unshift(resolved[i]);
      }
    }else{
      if(!bState.current){
        bStartTrack(resolved[0]);
        for(let i=1;i<resolved.length;i++) bState.userQueue.push(resolved[i]);
      }else{
        resolved.forEach(it=>bState.userQueue.push(it));
      }
    }
    renderEffectiveUI();
  }else if(a==='bulk_queue_items'){
    const op=extra.op;
    const raw=extra.items||[];
    if(!raw.length) return;
    const keyed=raw.map((e,ord)=>({ord,source:e.source||'user',index:Number(e.index)||0,rel:e.rel||''}));
    const byPop=[...keyed].sort((a,b)=>a.source===b.source?(b.index-a.index):(a.source<b.source?-1:1));
    const pickedByOrd=new Map();
    byPop.forEach(k=>{
      let p=null;
      if(k.source==='user'){
        if(k.index>=0&&k.index<bState.userQueue.length) p=bState.userQueue.splice(k.index,1)[0];
      }else{
        if(k.index>=0&&k.index<bState.autoPool.length) p=bState.autoPool.splice(k.index,1)[0];
      }
      if(p) pickedByOrd.set(k.ord,p);
    });
    if(op==='move_next'){
      const ordered=keyed.map(k=>pickedByOrd.get(k.ord)).filter(Boolean);
      for(let i=ordered.length-1;i>=0;i--) bState.userQueue.unshift(ordered[i]);
    }
    renderEffectiveUI();
  }else if(a==='queue_item'){
    const op=extra.op;
    const src=extra.source;
    const idx=extra.index;
    let picked=null;
    if(src==='user'){
      if(idx>=0&&idx<bState.userQueue.length) picked=bState.userQueue.splice(idx,1)[0];
    }else{
      if(idx>=0&&idx<bState.autoPool.length) picked=bState.autoPool.splice(idx,1)[0];
      else picked=findLibraryItem(extra);
    }
    if(op==='play_now'&&picked) bStartTrack(picked);
    else if(op==='move_next'&&picked) bState.userQueue.unshift(picked);
    renderEffectiveUI();
  }
}

function onVolInput(v){
  const pct=parseInt(v,10)||0;
  g('volv').textContent=pct+'%';
  setVolSliderFill(pct);
  if(browserAudioOn){
    bState.vol=pct;
    if(pct>0) bState.preMute=pct;
    localAudio.volume=pct/100;
    saveBrowserCfg();
    return;
  }
  if(pct>0) preMuteVol=pct;
  if(volTimer) clearTimeout(volTimer);
  volTimer=setTimeout(()=>action('volume',{value:pct}),80);
}

function toggleMute(){
  const cur=parseInt(g('vol').value,10)||0;
  const fallback=browserAudioOn?(bState.preMute||70):(preMuteVol||50);
  const next=cur>0?0:Math.max(5,fallback);
  g('vol').value=next;
  onVolInput(next);
}

function closeCtxMenu(){
  g('ctxBackdrop').classList.remove('open');
  const m=g('ctxMenu');
  m.classList.remove('open','sheet');
  m.textContent='';
}

function closeConfirmModal(){
  g('confirmModal').classList.remove('open');
}

function openConfirmDelete(name,rel,rawPath,isCurrent=false){
  const t=WEB_STR[webLang];
  g('confirmTitle').textContent=t.delTitle;
  g('confirmBody').textContent=t.delBody.replace('{name}',name);
  g('confirmCancelBtn').textContent=t.cancel;
  const okBtn=g('confirmOkBtn');
  okBtn.textContent=t.confirmDel;
  okBtn.onclick=async ()=>{
    closeConfirmModal();
    await action('delete_file',{rel:rel||'',path:rawPath||'',current:Boolean(isCurrent)});
    if(rel){
      bState.userQueue=bState.userQueue.filter(x=>x.rel!==rel);
      bState.autoPool=bState.autoPool.filter(x=>x.rel!==rel);
      if(bState.current&&bState.current.rel===rel) bPlayNextFromQueues(false);
    }
    await loadTracks(false);
  };
  g('confirmModal').classList.add('open');
}

function openConfirmBulkDelete(items){
  const t=WEB_STR[webLang];
  g('confirmTitle').textContent=t.delMultiTitle;
  g('confirmBody').textContent=t.delMultiBody.replace('{count}',String(items.length));
  g('confirmCancelBtn').textContent=t.cancel;
  const okBtn=g('confirmOkBtn');
  okBtn.textContent=t.confirmDel;
  okBtn.onclick=async ()=>{
    closeConfirmModal();
    const rels=new Set(items.map(it=>it.rel).filter(Boolean));
    await action('bulk_delete_files',{items:items.map(it=>({rel:it.rel||'',path:''}))});
    if(rels.size){
      bState.userQueue=bState.userQueue.filter(x=>!rels.has(x.rel));
      bState.autoPool=bState.autoPool.filter(x=>!rels.has(x.rel));
      if(bState.current&&rels.has(bState.current.rel)) bPlayNextFromQueues(false);
    }
    clearLibSelection();
    await loadTracks(false);
  };
  g('confirmModal').classList.add('open');
}

function openBulkTrackMenu(ev,kind,items){
  if(!items||items.length<2) return;
  const t=WEB_STR[webLang];
  const m=g('ctxMenu');
  m.textContent='';

  const hdr=document.createElement('div');
  hdr.className='ctx-hdr';
  const meta=document.createElement('div');
  meta.className='ctx-meta';
  const ttl=document.createElement('div');
  ttl.className='ctx-title';
  ttl.textContent=t.bulkHeader.replace('{count}',String(items.length));
  meta.appendChild(ttl);
  hdr.appendChild(meta);
  m.appendChild(hdr);

  const canCtrl=isLocalBrowserMode()||clientPerms.can_control;
  const addBtn=(svg,label,cls,fn)=>{
    const b=document.createElement('button');
    b.type='button';
    b.className='ctx-item '+(cls||'');
    b.innerHTML=svg+'<span>'+label+'</span>';
    b.onclick=()=>{closeCtxMenu();fn();};
    m.appendChild(b);
  };
  const addSep=()=>{
    const s=document.createElement('div');
    s.className='ctx-sep';
    m.appendChild(s);
  };

  if(kind==='track'){
    if(canCtrl){
      addBtn(SVG.plus,t.ctxAddQueue+' ('+items.length+')','ico-blue',()=>bulkLibAction('queue'));
      addBtn(SVG.next,t.ctxPlayNext+' ('+items.length+')','ico-blue',()=>bulkLibAction('next'));
    }
    if(clientPerms.can_admin){
      if(m.childNodes.length>1) addSep();
      addBtn(SVG.trash,t.ctxDeleteDisk+' ('+items.length+')','danger',()=>bulkLibAction('delete'));
    }
  }else if(kind==='queue'&&canCtrl){
    addBtn(SVG.next,t.ctxPlayNext+' ('+items.length+')','ico-blue',()=>bulkQueueAction('move_next'));
    const removable=items.filter(e=>e.source==='user'||e.source==='auto'||e.source==='temp_playlist');
    if(removable.length){
      addBtn(SVG.x,t.ctxRemoveQueue+' ('+removable.length+')','danger',()=>bulkQueueAction('remove'));
    }
  }

  g('ctxBackdrop').classList.add('open');
  m.classList.remove('sheet');
  m.classList.add('open');
  m.style.left='0px';
  m.style.top='0px';
  const rect=m.getBoundingClientRect();
  const x=Math.max(8,Math.min((ev?ev.clientX:100),window.innerWidth-rect.width-8));
  const y=Math.max(8,Math.min((ev?ev.clientY:100),window.innerHeight-rect.height-8));
  m.style.left=x+'px';
  m.style.top=y+'px';
}

function openCurrentTrackMenu(ev){
  if(ev&&ev.type==='contextmenu') ev.preventDefault();
  if(isLocalBrowserMode()){
    if(!bState.current) return;
    openTrackMenu(ev,{
      type:'current',
      name:bState.current.name,
      rel:bState.current.rel||'',
      dur:bState.current.dur||totalSeconds||0,
      coverSrc:bState.current.rel?('/api/track_cover?rel='+encodeURIComponent(bState.current.rel)):'',
      useServerCurrent:false
    });
    return;
  }
  const d=lastStatusData;
  if(!d||!d.now_playing) return;
  openTrackMenu(ev,{
    type:'current',
    name:d.now_playing,
    rel:d.now_playing_rel||'',
    dur:d.duration||0,
    coverSrc:d.cover_token?('/api/cover?v='+encodeURIComponent(d.cover_token)):'',
    useServerCurrent:true
  });
}

function openTrackMenu(ev,ctx){
  const t=WEB_STR[webLang];
  const m=g('ctxMenu');
  m.textContent='';

  const isQueue=ctx.type==='queue';
  const isCurrent=ctx.type==='current';
  const name=isCurrent?ctx.name:(isQueue?ctx.entry.name:ctx.item.name);
  const rel=isCurrent?(ctx.rel||''):(isQueue?(ctx.entry.rel||''):ctx.item.rel);
  const rawPath=isQueue?(ctx.entry.path||''):'';
  const dur=isCurrent?(ctx.dur||0):(isQueue?(ctx.entry.duration||0):(ctx.item.dur||0));
  const useSrvCur=Boolean(isCurrent&&ctx.useServerCurrent);

  const hdr=document.createElement('div');
  hdr.className='ctx-hdr';
  const cov=document.createElement('div');
  cov.className='ctx-cov';
  const fb=document.createElement('span');
  fb.innerHTML=SVG.disc;
  cov.appendChild(fb);
  const covSrc=isCurrent?(ctx.coverSrc||''):((rel||rawPath)?('/api/track_cover?'+(rel?('rel='+encodeURIComponent(rel)):('path='+encodeURIComponent(rawPath)))):'');
  if(covSrc){
    const img=document.createElement('img');
    img.onload=()=>{img.style.display='block';fb.style.display='none';};
    img.onerror=()=>{img.style.display='none';fb.style.display='flex';};
    img.src=covSrc;
    cov.appendChild(img);
  }
  const meta=document.createElement('div');
  meta.className='ctx-meta';
  const ttl=document.createElement('div');
  ttl.className='ctx-title';
  ttl.textContent=name;
  meta.appendChild(ttl);
  if(dur>0){
    const sub=document.createElement('div');
    sub.className='ctx-sub';
    sub.textContent=fmt(dur);
    meta.appendChild(sub);
  }
  hdr.appendChild(cov);
  hdr.appendChild(meta);
  m.appendChild(hdr);

  const canCtrl=isLocalBrowserMode()||clientPerms.can_control;
  const canOpenFolder=Boolean(!IS_MOBILE_UA&&clientPerms.can_open_folder);
  const addBtn=(svg,label,cls,fn)=>{
    const b=document.createElement('button');
    b.type='button';
    b.className='ctx-item '+(cls||'');
    b.innerHTML=svg+'<span>'+label+'</span>';
    b.onclick=()=>{closeCtxMenu();fn();};
    m.appendChild(b);
  };
  const addSep=()=>{
    const s=document.createElement('div');
    s.className='ctx-sep';
    m.appendChild(s);
  };

  if(canCtrl){
    if(isCurrent){
      if(dur>0) addBtn(SVG.prev,t.ctxRestart,'ico-green',()=>uiAction('seek',{seconds:0}));
      if(rel){
        addBtn(SVG.next,t.ctxPlayNext,'ico-blue',()=>uiAction('play_next',{rel,query:name,dur}));
        addBtn(SVG.plus,t.ctxAddQueue,'ico-blue',()=>uiAction('play',{rel,query:name,dur}));
      }
    }else if(isQueue){
      const e=ctx.entry;
      addBtn(SVG.play,t.ctxPlayNow,'ico-green',()=>uiAction('queue_item',{op:'play_now',source:e.source,index:e.index,path:e.path,rel:rel}));
      addBtn(SVG.next,t.ctxPlayNext,'ico-blue',()=>uiAction('queue_item',{op:'move_next',source:e.source,index:e.index,path:e.path,rel:rel}));
      if(e.source==='user'||e.source==='auto'||e.source==='temp_playlist'){
        addBtn(SVG.x,t.ctxRemoveQueue,'danger',()=>uiAction('queue_item',{op:'remove',source:e.source,index:e.index,path:e.path,rel:rel}));
      }
    }else{
      addBtn(SVG.play,t.ctxPlayNow,'ico-green',()=>uiAction('play_now',{rel,query:name,dur}));
      addBtn(SVG.next,t.ctxPlayNext,'ico-blue',()=>uiAction('play_next',{rel,query:name,dur}));
      addBtn(SVG.plus,t.ctxAddQueue,'ico-blue',()=>uiAction('play',{rel,query:name,dur}));
    }
  }

  if(canOpenFolder||clientPerms.can_admin){
    if(m.childNodes.length>1) addSep();
    if(canOpenFolder){
      addBtn(SVG.folder,t.ctxShowFolder,'',()=>action('open_folder',{rel,path:rawPath,current:useSrvCur}));
    }
    if(clientPerms.can_admin){
      addBtn(SVG.trash,t.ctxDeleteDisk,'danger',()=>openConfirmDelete(name,rel,rawPath,useSrvCur));
    }
  }

  const useSheet=isMobileLayout()||(ev&&ev.pointerType==='touch');
  g('ctxBackdrop').classList.add('open');
  m.classList.toggle('sheet',useSheet);
  m.classList.add('open');

  if(!useSheet){
    m.style.left='0px';
    m.style.top='0px';
    const rect=m.getBoundingClientRect();
    const x=Math.max(8,Math.min((ev?ev.clientX:100),window.innerWidth-rect.width-8));
    const y=Math.max(8,Math.min((ev?ev.clientY:100),window.innerHeight-rect.height-8));
    m.style.left=x+'px';
    m.style.top=y+'px';
  }else{
    m.style.left='';
    m.style.top='';
  }
}

document.addEventListener('keydown',(ev)=>{
  const tag=(ev.target&&ev.target.tagName)||'';
  const inInput=tag==='INPUT'||tag==='TEXTAREA'||(ev.target&&ev.target.isContentEditable);
  const anyModal=g('ctxMenu').classList.contains('open')||g('confirmModal').classList.contains('open')||g('pinModal').classList.contains('open');
  if(ev.key==='Escape'){
    if(anyModal){closeCtxMenu();closeConfirmModal();closePinModal();return;}
    if(activeTab==='music'&&libSelected.size>0) clearLibSelection();
    else if(activeTab==='queue'&&qSelected.size>0) clearQueueSelection();
    return;
  }
  if(inInput||anyModal||isMobileLayout()) return;
  if((ev.ctrlKey||ev.metaKey)&&(ev.key==='a'||ev.key==='A')){
    if(activeTab==='music'&&libRendered.length>0){
      ev.preventDefault();
      libSelected=new Set(libRendered.map(it=>it.rel));
      syncLibSelectionUI();
    }else if(activeTab==='queue'&&qRendered.length>0){
      ev.preventDefault();
      qSelected=new Set(qRendered.map(qRowKey));
      syncQueueSelectionUI();
    }
    return;
  }
  if(ev.key==='Delete'){
    if(activeTab==='queue'&&qSelected.size>0){
      ev.preventDefault();
      bulkQueueAction('remove');
    }else if(activeTab==='music'&&libSelected.size>0&&clientPerms.can_admin){
      ev.preventDefault();
      bulkLibAction('delete');
    }
  }
});
window.addEventListener('resize',()=>{
  const t=WEB_STR[webLang];
  g('musicHint').textContent=isMobileLayout()?t.musicHintMob:t.musicHint;
  g('queueHint').textContent=isMobileLayout()?t.queueHintMob:t.queueHint;
});

async function loadTracks(forceRender){
  const btn=g('btnRefreshTracks');
  if(forceRender&&btn){btn.classList.add('spinning');}
  const t0=Date.now();
  try{
    const r=await fetch('/api/tracks');
    trackData=await r.json();
    if(browserAudioOn&&bState.auto&&bState.autoPool.length===0) bRefillAutoPool();
    renderTracks(currentFilteredTracks());
    if(browserAudioOn) renderEffectiveUI();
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
  libBaseStats=statsTxt;
  g('musicStats').textContent=statsTxt;

  libRendered=slice;
  libRowEls=[];
  const validRels=new Set(slice.map(x=>x.rel));
  for(const k of Array.from(libSelected)){
    if(!validRels.has(k)) libSelected.delete(k);
  }

  if(slice.length===0){
    libAnchorIdx=-1;
    syncLibSelectionUI();
    const emp=document.createElement('div');
    emp.className='empty-msg';
    emp.textContent='—';
    el.appendChild(emp);
    return;
  }

  slice.forEach((item,idx)=>{
    const row=document.createElement('div');
    row.className='row-item'+(libSelected.has(item.rel)?' selected':'');
    row.onclick=(ev)=>{
      if(isMobileLayout()||ev.pointerType==='touch'){
        selectRow(row);
        openTrackMenu(ev,{type:'track',item});
        return;
      }
      libAnchorIdx=applyRangeSelection(ev,idx,libRendered,x=>x.rel,libSelected,libAnchorIdx);
      syncLibSelectionUI();
    };
    row.oncontextmenu=(ev)=>{
      ev.preventDefault();
      if(!libSelected.has(item.rel)){
        libSelected.clear();
        libSelected.add(item.rel);
        libAnchorIdx=idx;
        syncLibSelectionUI();
      }
      if(!isMobileLayout()&&libSelected.size>1){
        openBulkTrackMenu(ev,'track',getSelectedLibItems());
      }else{
        openTrackMenu(ev,{type:'track',item});
      }
    };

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

    libRowEls.push(row);
    el.appendChild(row);
  });
  syncLibSelectionUI();
}

function searchTracks(){
  renderTracks(currentFilteredTracks());
}

try{
  const s=localStorage.getItem(LS_KEY);
  if(s==='ru'||s==='en') webLang=s;
  const tok=localStorage.getItem(LS_WEB_AUTH);
  if(tok) webAuthToken=tok;
}catch(e){}
loadBrowserCfg();
setVolSliderFill(browserAudioOn?bState.vol:50);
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
        self._track_cover_cache: OrderedDict[str, object] = OrderedDict()
        self._failed_pin_attempts: dict[str, list[float]] = {}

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

        def _norm_ip(raw: str) -> str:
            ip = (raw or "").strip().strip("[]").lower()
            if ip.startswith("::ffff:"):
                ip = ip[7:]
            return ip

        def _is_same_pc_request(request) -> bool:
            for hdr in ("X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP", "True-Client-IP"):
                if request.headers.get(hdr):
                    return False
            peer_ip = _norm_ip(request.remote or "")
            sock_ip = ""
            if request.transport is not None:
                sockname = request.transport.get_extra_info("sockname")
                if isinstance(sockname, tuple) and sockname:
                    sock_ip = _norm_ip(str(sockname[0]))
            is_loopback = peer_ip in ("127.0.0.1", "::1", "localhost")
            same_iface = bool(peer_ip and sock_ip and peer_ip == sock_ip)
            if not (is_loopback or same_iface):
                return False
            host_hdr = (request.host or "").strip()
            if host_hdr.startswith("["):
                host_only = host_hdr.split("]")[0].lstrip("[").lower()
            else:
                host_only = host_hdr.split(":")[0].lower()
            allowed_hosts = {"localhost", "127.0.0.1", "::1"}
            if sock_ip:
                allowed_hosts.add(sock_ip)
            return host_only in allowed_hosts

        def _pin_token(pin: str) -> str:
            return hashlib.sha256(f"lmb-web-pin-v1:{pin}".encode("utf-8")).hexdigest()[:32]

        def _client_perms(request) -> dict:
            same_pc = _is_same_pc_request(request)
            cfg_pin = str(bt.config.web_pin or "").strip()
            if same_pc:
                return {
                    "is_local": True,
                    "can_control": True,
                    "can_admin": True,
                    "can_open_folder": True,
                    "pin_required": False,
                    "pin_unlocked": True,
                }
            if cfg_pin:
                req_tok = (request.headers.get("X-Web-Auth") or "").strip()
                expected = _pin_token(cfg_pin)
                unlocked = bool(req_tok) and hmac.compare_digest(req_tok, expected)
                return {
                    "is_local": False,
                    "can_control": unlocked,
                    "can_admin": unlocked,
                    "can_open_folder": False,
                    "pin_required": True,
                    "pin_unlocked": unlocked,
                }
            return {
                "is_local": False,
                "can_control": True,
                "can_admin": True,
                "can_open_folder": False,
                "pin_required": False,
                "pin_unlocked": False,
            }

        async def _api_auth(request):
            cfg_pin = str(bt.config.web_pin or "").strip()
            if not cfg_pin:
                return aio_web.Response(
                    text=json.dumps({"ok": True, "token": ""}),
                    content_type="application/json",
                )
            client_key = (
                request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                or _norm_ip(request.remote or "unknown")
            )
            now = time.monotonic()
            recent = [ts for ts in self._failed_pin_attempts.get(client_key, []) if now - ts < 30.0]
            if len(recent) >= 5:
                self._failed_pin_attempts[client_key] = recent
                return aio_web.Response(status=429, text="too many attempts")
            try:
                body = await request.json()
            except Exception:
                return aio_web.Response(status=400, text="bad json")
            candidate = str(body.get("pin") or "").strip()
            if candidate and hmac.compare_digest(candidate.encode("utf-8"), cfg_pin.encode("utf-8")):
                self._failed_pin_attempts.pop(client_key, None)
                return aio_web.Response(
                    text=json.dumps({"ok": True, "token": _pin_token(cfg_pin)}),
                    content_type="application/json",
                )
            recent.append(now)
            self._failed_pin_attempts[client_key] = recent
            return aio_web.Response(status=401, text="invalid pin")

        def _is_whitelisted_path(path: str) -> bool:
            if not path:
                return False
            if path in bt._files_by_path:
                return True
            gid = bt._resolve_active_guild_id()
            st = bt.guild_states.get(gid) if gid else None
            return bool(st and (path in st.queue.user_queue or path in st.queue.auto_queue))

        def _resolve_whitelisted_file_path(rel: str = "", raw_path: str = "", use_current: bool = False) -> str:
            if use_current:
                gid = bt._resolve_active_guild_id()
                st = bt.guild_states.get(gid) if gid else None
                cur_p = ((st.current_song if st else None) or {}).get("path") or ""
                if cur_p:
                    return str(cur_p)
            rel_clean = (rel or "").strip()
            if rel_clean:
                for f in bt.get_all_music_files():
                    if f.get("relative") == rel_clean:
                        return str(f.get("path") or "")
            p_clean = (raw_path or "").strip()
            if p_clean and _is_whitelisted_path(p_clean):
                return p_clean
            return ""

        def _web_wallpaper_info() -> tuple[str, str]:
            if not bt.config.web_wallpaper_enabled:
                return "", ""
            wp = (bt.config.web_wallpaper_path or "").strip()
            if not wp or not os.path.isfile(wp):
                return "", ""
            try:
                st = os.stat(wp)
                sig = f"{wp}:{st.st_mtime_ns}:{st.st_size}"
            except OSError:
                return "", ""
            tok = hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:12]
            return wp, tok

        async def _api_status(request):
            guild_id = bt._resolve_active_guild_id()
            state = bt.guild_states.get(guild_id) if guild_id else None
            current = (state.current_song if state else None) or {}
            cur_path = current.get("path") or ""
            cur_rel = (bt._files_by_path.get(cur_path) or {}).get("relative", "") if cur_path else ""
            track_token = ""
            if cur_path:
                track_token = hashlib.sha1(cur_path.encode("utf-8", errors="ignore")).hexdigest()[:12]
            cover_token = track_token if bt.config.show_album_art else ""
            _, wallpaper_token = _web_wallpaper_info()

            vc = None
            if bt.bot and guild_id:
                guild = bt.bot.get_guild(guild_id)
                if guild:
                    vc = guild.voice_client

            snap = bt.build_queue_snapshot(guild_id, preview_limit=30)
            data = {
                "running": bt.is_running,
                "discord_enabled": bool(bt.config.discord_enabled),
                "bot_name": bt.bot_name,
                "now_playing": current.get("name", ""),
                "now_playing_rel": cur_rel,
                "track_token": track_token,
                "cover_token": cover_token,
                "wallpaper_token": wallpaper_token,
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
                "permissions": _client_perms(request),
            }
            return aio_web.Response(
                text=json.dumps(data, ensure_ascii=False),
                content_type="application/json",
            )

        async def _api_wallpaper(_request):
            wp_path, _tok = _web_wallpaper_info()
            if not wp_path:
                return aio_web.Response(status=404)
            return aio_web.FileResponse(
                wp_path,
                headers={"Cache-Control": "private, max-age=300"},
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

        async def _api_track_cover(request):
            if not bt.config.show_album_art:
                return aio_web.Response(status=404)
            rel = request.rel_url.query.get("rel", "")
            raw_path = request.rel_url.query.get("path", "")
            target_path = _resolve_whitelisted_file_path(rel, raw_path)
            if not target_path or not os.path.isfile(target_path):
                return aio_web.Response(status=404)
            if target_path in self._track_cover_cache:
                art = self._track_cover_cache.pop(target_path)
                self._track_cover_cache[target_path] = art
            else:
                art = await asyncio.to_thread(get_album_art_bytes, target_path)
                self._track_cover_cache[target_path] = art
                while len(self._track_cover_cache) > 24:
                    self._track_cover_cache.popitem(last=False)
            if not art:
                return aio_web.Response(status=404)
            raw_bytes, mime = art
            return aio_web.Response(
                body=raw_bytes,
                content_type=mime,
                headers={"Cache-Control": "private, max-age=600"},
            )

        async def _api_stream(request):
            if request.rel_url.query.get("current") == "1":
                guild_id = bt._resolve_active_guild_id()
                state = bt.guild_states.get(guild_id) if guild_id else None
                cur_path = ((state.current_song if state else None) or {}).get("path") or ""
                if not cur_path or not os.path.isfile(cur_path):
                    return aio_web.Response(status=404, text="not playing")
                return aio_web.FileResponse(
                    cur_path,
                    headers={"Cache-Control": "no-store"},
                )
            rel = request.rel_url.query.get("rel", "")
            raw_path = request.rel_url.query.get("path", "")
            target_path = _resolve_whitelisted_file_path(rel, raw_path)
            if not target_path or not os.path.isfile(target_path):
                return aio_web.Response(status=404, text="not found")
            return aio_web.FileResponse(
                target_path,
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
            perms = _client_perms(request)
            act = body.get("action", "")

            if act == "open_folder":
                if not perms["can_open_folder"]:
                    return aio_web.Response(status=403, text="forbidden")
                target_path = _resolve_whitelisted_file_path(
                    body.get("rel", ""), body.get("path", ""), bool(body.get("current"))
                )
                if not target_path or not os.path.exists(target_path):
                    return aio_web.Response(status=404, text="not found")
                try:
                    await asyncio.to_thread(reveal_file_in_explorer, target_path)
                except Exception:
                    return aio_web.Response(status=500, text="failed")
                return aio_web.Response(text="ok")

            if act == "delete_file":
                if not perms["can_admin"]:
                    return aio_web.Response(status=403, text="forbidden")
                target_path = _resolve_whitelisted_file_path(
                    body.get("rel", ""), body.get("path", ""), bool(body.get("current"))
                )
                if not target_path or not os.path.isfile(target_path):
                    return aio_web.Response(status=404, text="not found")
                ok = await bt.delete_file_from_disk(target_path)
                self._track_cover_cache.pop(target_path, None)
                return aio_web.Response(status=200 if ok else 500, text="ok" if ok else "failed")

            if act == "bulk_delete_files":
                if not perms["can_admin"]:
                    return aio_web.Response(status=403, text="forbidden")
                raw_items = body.get("items")
                if not isinstance(raw_items, list) or not raw_items:
                    return aio_web.Response(status=400, text="empty items")
                deleted_any = False
                for entry in raw_items:
                    if not isinstance(entry, dict):
                        continue
                    target_path = _resolve_whitelisted_file_path(
                        str(entry.get("rel") or ""), str(entry.get("path") or ""), False
                    )
                    if target_path and os.path.isfile(target_path):
                        ok = await bt.delete_file_from_disk(target_path)
                        self._track_cover_cache.pop(target_path, None)
                        if ok:
                            deleted_any = True
                return aio_web.Response(status=200 if deleted_any else 404, text="ok" if deleted_any else "not found")

            if act == "stop":
                if not perms["can_admin"]:
                    return aio_web.Response(status=403, text="forbidden")
                bt.on_stop_voice()
                return aio_web.Response(text="ok")

            if not perms["can_control"]:
                return aio_web.Response(status=403, text="forbidden")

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
            elif act == "bulk_tracks":
                mode = str(body.get("mode") or "queue")
                raw_items = body.get("items")
                if mode in ("queue", "next") and isinstance(raw_items, list) and bt.loop and bt.loop.is_running():
                    resolved = []
                    for entry in raw_items:
                        if not isinstance(entry, dict):
                            continue
                        found = _resolve_track(entry)
                        if found:
                            resolved.append((found["path"], found["display_name"]))
                    if resolved:
                        bt.on_bulk_tracks_from_gui(mode, resolved)
            elif act == "bulk_queue_items":
                op = str(body.get("op") or "")
                raw_items = body.get("items")
                if op in ("remove", "move_next") and isinstance(raw_items, list):
                    valid_items = []
                    for entry in raw_items:
                        if not isinstance(entry, dict):
                            continue
                        path = str(entry.get("path") or "")
                        if path and _is_whitelisted_path(path):
                            valid_items.append(entry)
                    if valid_items:
                        bt.on_bulk_queue_action(op, valid_items)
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
                allowed = _is_whitelisted_path(path)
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
        app.router.add_post("/api/auth", _api_auth)
        app.router.add_get("/api/cover", _api_cover)
        app.router.add_get("/api/wallpaper", _api_wallpaper)
        app.router.add_get("/api/track_cover", _api_track_cover)
        app.router.add_get("/api/stream", _api_stream)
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
