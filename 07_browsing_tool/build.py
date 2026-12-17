#!/usr/bin/env python3
"""Build static pages to read the enriched extractions of step 04. No model call, no server.

usage: build.py [--out DIR] [--no-transcript] RUN [VIDEO_ID ...]

RUN is a folder of data/04_enrichment_and_checks/, named <model>_<tag>.

Reads   data/04_enrichment_and_checks/<RUN>/<date>_<id>.json
        the transcript the extraction was made from (for the "transcript" part of each segment)
Writes  data/07_browsing_tool/<RUN>/
        index.html        "La Chaîne": the channel as a whole
        equipe.html       "L'équipe": the members of the channel
        entites.html      "Entités": how the team treats people and organisations
        concepts.html     "Concepts": the language of the channel, with a lexicon
        references.html   "Œuvres et références": books, creators, media, articles, own videos
        donnees.html   "Données": the videos, entities and events as extracted, one tab each
        video/<date>_<id>.html   one page per video
        entite/<id>.html         one page per person, party, media...
        concept/<id>.html        one page per concept
The pages other than the videos need step 06 (data/06_cross_video/<RUN>/aggregate.json).

Open index.html in a browser. Each page is a single file with no external resource and
the pages link to each other with relative links, so the folder can be copied as it is to
any static host (GitHub Pages: give --out the folder the site is served from, e.g. docs/).
--no-transcript leaves the transcript text out of the pages (smaller files, and only the
quotes of the claims are republished).
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "03_extraction"))
sys.path.insert(0, str(ROOT / "04_enrichment_and_checks"))
sys.path.insert(0, str(ROOT / "05_canonical_names"))
from hidden import scrub  # noqa: E402  (names never shown)
import enrich  # noqa: E402  (transcript loading and time helpers)

SLOTS = 8  # speakers beyond the eighth share one neutral colour
E = html.escape

CSS = """
:root { color-scheme: light dark;
  --surface: #ffffff; --surface-2: #f6f6f6; --text: #191919; --text-2: #666666; --line: #e7e7e7;
  --s1: #257de0; --s2: #f47230; --s3: #00b894; --s4: #f2a600; --s5: #ee7fac; --s6: #008a17; --s7: #6a4ce2; --s8: #ec4647;
  --s0: #9a9a9a; --warn: #fbb315; --link: #1a5fb4; --pos: #257de0; --neg: #ec4647; --neg2: #f6b1b1; --mid: #dcdcdc; }
@media (prefers-color-scheme: dark) { :root {
  --surface: #191919; --surface-2: #232323; --text: #efefef; --text-2: #9c9c9c; --line: #303030;
  --s1: #338ced; --s2: #e76624; --s3: #00a888; --s4: #d28e05; --s5: #e24d8b; --s6: #0aac23; --s7: #9887ef; --s8: #eb6263;
  --s0: #777777; --link: #7ab3f5; --pos: #338ced; --neg: #eb6263; --neg2: #8f4a4b; --mid: #4a4a4a; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--surface); color: var(--text); font: 15px/1.5 system-ui, sans-serif; }
main { max-width: 1040px; margin: 0 auto; padding: 24px 20px 80px; }
a { color: var(--link); text-decoration: none; } a:hover { text-decoration: underline; }
h1 { font-size: 22px; line-height: 1.3; margin: 0 0 6px; } h2 { font-size: 17px; margin: 36px 0 12px; }
.meta, .small { color: var(--text-2); font-size: 13px; }
nav { position: sticky; top: 0; background: var(--surface); border-bottom: 1px solid var(--line); padding: 8px 0; margin: 14px 0 0; z-index: 2; font-size: 13px; }
nav a { margin-right: 16px; padding: 4px 0; }
.js nav a { color: var(--text-2); border-bottom: 2px solid transparent; }
.js nav a.on { color: var(--text); font-weight: 600; border-bottom-color: var(--text); }
.js .tab { display: none; } .js .tab.on { display: block; } .js .tab > h2:first-child { display: none; }
.js .tab { padding-top: 18px; } .intro { color: var(--text-2); font-size: 13.5px; max-width: 78ch; margin: 0 0 16px; } :target { scroll-margin-top: 48px; }
table { border-collapse: collapse; width: 100%; font-size: 13.5px; }
th { text-align: left; font-weight: 600; color: var(--text-2); font-size: 12px; }
th, td { padding: 5px 10px 5px 0; border-bottom: 1px solid var(--line); vertical-align: top; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; vertical-align: baseline; }
.seg { border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; margin: 0 0 14px; }
.seg h3 { font-size: 15px; margin: 0; display: inline; }
.fn { display: inline-block; font-size: 11.5px; padding: 1px 8px; border: 1px solid var(--line); border-radius: 10px; color: var(--text-2); margin: 0 8px; }
.bar { display: flex; gap: 2px; height: 8px; margin: 10px 0 6px; }
.bar span { display: block; height: 8px; border-radius: 4px; min-width: 2px; }
.who { font-size: 13px; color: var(--text-2); } .who span { margin-right: 14px; white-space: nowrap; }
.claims { list-style: none; padding: 0; margin: 12px 0 0; }
.claims > li { padding: 7px 0; border-top: 1px solid var(--line); }
.t { font-variant-numeric: tabular-nums; font-size: 12.5px; margin-right: 8px; }
.sp { font-weight: 600; margin-right: 6px; }
details { margin-top: 4px; } summary { cursor: pointer; color: var(--text-2); font-size: 12.5px; }
.detail { background: var(--surface-2); border-radius: 6px; padding: 8px 12px; margin-top: 6px; font-size: 13.5px; }
.detail p { margin: 4px 0; } .k { color: var(--text-2); font-size: 12px; margin-right: 6px; }
blockquote { margin: 6px 0; padding-left: 10px; border-left: 3px solid var(--line); font-style: italic; }
.chips { margin-top: 10px; font-size: 12.5px; } .chip { display: inline-block; border: 1px solid var(--line); border-radius: 10px; padding: 0 8px; margin: 0 6px 4px 0; color: var(--text); }
.warn { font-size: 12.5px; margin-top: 4px; } .warn b { color: var(--text); }
.warn::before { content: "\\26A0"; color: var(--warn); margin-right: 6px; }
.tr p { margin: 3px 0; } .tr .t { color: var(--text-2); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-top: 14px; }
.top { display: flex; gap: 22px; border-bottom: 1px solid var(--line); margin: 0 0 14px; font-size: 15px; }
.top a { color: var(--text-2); padding: 0 0 8px; border-bottom: 2px solid transparent; margin-bottom: -1px; }
.top a.on { color: var(--text); font-weight: 600; border-bottom-color: var(--text); } .top a:hover { text-decoration: none; color: var(--text); }
.card { border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; margin: 0 0 14px; } .card h3 { font-size: 15.5px; margin: 0 0 2px; }
.chart { margin: 4px 0 10px; } .hrow { display: grid; grid-template-columns: 110px 1fr 130px; gap: 12px; align-items: center; padding: 7px 0; }
.hname { font-weight: 600; white-space: nowrap; } .hval { font-size: 13px; color: var(--text-2); font-variant-numeric: tabular-nums; } .hval b { color: var(--text); font-size: 15px; }
.htrack { display: block; } .hbar { display: block; height: 14px; border-radius: 0 4px 4px 0; min-width: 2px; }
.units { display: flex; flex-wrap: wrap; gap: 4px; } .u { width: 14px; height: 14px; border-radius: 50%; border: 2px solid; box-sizing: border-box; opacity: .45; }
.u.on { border: 0; opacity: 1; } .u:hover { outline: 2px solid var(--text); outline-offset: 1px; } .units.axis { justify-content: space-between; color: var(--text-2); }
.legend { font-size: 13px; color: var(--text-2); margin: 0 0 12px; } .legend span { margin-right: 16px; } .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }
.verdict { margin: 6px 0 0; font-size: 14px; } .verdict span { margin-right: 22px; white-space: nowrap; }
.bar.mood { height: 12px; margin: 0 0 6px; } .bar.mood span { height: 12px; border-radius: 6px; }
.dv { display: grid; grid-template-columns: 220px 1fr 1fr 260px; align-items: center; padding: 5px 0; border-top: 1px solid var(--line); font-size: 13.5px; }
.dv.head { border: 0; margin-top: 14px; color: var(--text-2); padding-bottom: 2px; } .dv.head .dvl { text-align: right; padding-right: 8px; } .dv.head .dvr { padding-left: 8px; }
.dvn { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding-right: 10px; font-size: 13px; }
.dvl, .dvr { display: flex; height: 22px; align-items: center; } .dvl { justify-content: flex-end; border-right: 1px solid var(--text-2); padding-right: 1px; } .dvr { padding-left: 1px; }
.dvl i, .dvr i { display: block; height: 12px; } .dvl { gap: 2px; } .dvl i { background: var(--neg); border-radius: 4px 0 0 4px; } .dvl i.soft { background: var(--neg2); border-radius: 0; } .dvl i.soft:first-child { border-radius: 4px 0 0 4px; } .dvr i { background: var(--pos); border-radius: 0 4px 4px 0; }
.dvt { color: var(--text-2); font-size: 12.5px; padding-left: 12px; white-space: nowrap; font-variant-numeric: tabular-nums; }
h3.sub { font-size: 13.5px; font-weight: 600; color: var(--text-2); margin: 16px 0 0; }
.hrow.wide { grid-template-columns: 110px 1fr 200px; } .hrow.wide .bar { align-self: center; }
.dp { display: grid; grid-template-columns: 220px 1fr 250px; align-items: center; padding: 6px 0 2px; border-top: 1px solid var(--line); font-size: 13.5px; }
.dp.head { border: 0; color: var(--text-2); } .dp.head .dpt { display: flex; justify-content: space-between; height: auto; background: none; }
.dpt { position: relative; height: 22px; margin: 0 8px; background: linear-gradient(var(--line), var(--line)) center / 100% 2px no-repeat; }
.dpt i { position: absolute; top: 4px; width: 14px; height: 14px; margin-left: -7px; border-radius: 50%; border: 2px solid var(--surface); box-sizing: border-box; }
.dpd { margin: 0 0 8px 220px; }
.dpd details.sub { margin: 4px 0 4px 16px; } .dpd details.sub summary { cursor: pointer; color: var(--text-2); }
#ranking .dv { grid-template-columns: 230px 1fr 1fr 340px; }
.hrow.ent { grid-template-columns: 250px 1fr 190px; padding: 5px 0; }
.hrow.vid { grid-template-columns: 380px 1fr 70px; padding: 3px 0; } .hrow.vid .bar.mood { height: 10px; } .hrow.vid .bar.mood span { height: 10px; border-radius: 3px; }
.hrow.vid.own { grid-template-columns: 380px 1fr 100px; padding: 5px 0; }
.mg { margin: 6px 0; } .mgr { display: grid; grid-template-columns: 220px 1fr 190px; gap: 12px; align-items: center; padding: 2px 0; }
.mg { overflow-x: auto; } .mgr { min-width: max-content; }
.mgc { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(16px, 1fr); gap: 2px; text-align: center; } .mg.wide .mgc { grid-auto-columns: minmax(30px, 1fr); } .mg.wide .mgr > :first-child { position: sticky; left: 0; z-index: 1; background: var(--surface); align-self: stretch; display: flex; align-items: center; }
.mgr.small > span:first-child { align-self: end; padding-bottom: 4px; font-size: 11px; }
.mgr.small .mgc span { line-height: 1.3; padding-bottom: 4px; white-space: nowrap; font-size: 11px; overflow: hidden; } .mgr.small .mgc span b { color: var(--text); }
.mgr.small .mgc span.yr { box-shadow: -2px 0 0 -1px var(--line); } .mgr .hval { white-space: nowrap; }
.mgc .cell { position: relative; height: 24px; line-height: 24px; border-radius: 3px; background: var(--surface-2); font-size: 12px; color: var(--text); }
.mgc .cell i { position: absolute; inset: 0; border-radius: 3px; background: var(--s1); } .mgc .cell b { position: relative; font-weight: 400; }
.mgc .cell.mark { outline: 2px solid var(--text); outline-offset: -2px; }
.mgc .cell b.few { color: var(--text-2); } .card .mgr { grid-template-columns: 180px 1fr 130px; }
.mx { margin: 6px 0; } .mxr { display: grid; grid-template-columns: 220px 1fr 130px; gap: 12px; align-items: center; padding: 2px 0; }
.mxc { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 2px; } .mxc a, .mxc i { display: block; height: 18px; border-radius: 3px; background: var(--surface-2); }
.mxc i.h { height: 4px; background: none; } .mxc a.on { background: var(--s1); } .mxc a:hover { outline: 2px solid var(--text); outline-offset: 1px; }
.mxc.axis { display: flex; justify-content: space-between; color: var(--text-2); }
.gloss { margin: 0 0 10px 262px; font-size: 13.5px; max-width: 70ch; } .mxc a.on { opacity: .4; } .mxc a.on.taught { opacity: 1; }
h3.letter { font-size: 15px; color: var(--text-2); margin: 20px 0 8px; border-bottom: 1px solid var(--line); }
input.search { font: inherit; width: 320px; max-width: 100%; padding: 6px 10px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--text); }
[hidden] { display: none !important; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 5px; }
tr.hl td { background: var(--surface-2); } tr.hl td:first-child { padding-left: 8px; } tr.hl td:last-child { padding-right: 8px; }
.filter { margin: 0 0 12px; } .filter button { font: inherit; font-size: 13px; background: none; color: var(--text-2); border: 1px solid var(--line); border-radius: 12px; padding: 2px 10px; margin: 0 6px 4px 0; cursor: pointer; }
.filter button.on { color: var(--text); border-color: var(--text); font-weight: 600; }
.mapbox { position: relative; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; } .mapbox svg { display: block; width: 100%; height: auto; cursor: grab; touch-action: none; user-select: none; }
.mapbox svg.drag { cursor: grabbing; } .mapbox circle { stroke: var(--surface); stroke-width: 1; vector-effect: non-scaling-stroke; cursor: pointer; } .mapbox circle:hover { stroke: var(--text); stroke-width: 2; }
.mapbox .labs text { font-size: 12px; fill: var(--text); pointer-events: none; paint-order: stroke; stroke: var(--surface); stroke-width: 3px; }
.maplegend i { border-radius: 50% !important; } .maptip { position: absolute; z-index: 2; max-width: 320px; padding: 8px 10px; background: var(--surface); border: 1px solid var(--line); border-radius: 6px; box-shadow: 0 2px 10px rgba(0,0,0,.18); font-size: 13px; pointer-events: none; }
.maptip b, .maptip span { display: block; } .maptip span { color: var(--text-2); font-size: 12px; } .maptip p { margin: 4px 0 0; }
.mapzoom { position: absolute; right: 8px; top: 8px; display: flex; flex-direction: column; gap: 4px; } .mapzoom button { width: 28px; height: 28px; font: inherit; line-height: 1; background: var(--surface); color: var(--text); border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
input.mapsearch { font: inherit; width: 320px; max-width: 100%; padding: 6px 10px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--text); }
.plot { width: 100%; height: auto; margin: 4px 0; } .plot .grid { stroke: var(--line); } .plot .axis { stroke: var(--text-2); stroke-width: 1; }
.plot .tick { fill: var(--text-2); font-size: 13px; } .plot .lab { fill: var(--text); font-size: 13px; } .plot circle { stroke: var(--surface); stroke-width: 2; }
.plot a:hover circle { stroke: var(--text); } .plot a:hover { text-decoration: none; }
.dot.hollow { background: none; border: 1.5px solid var(--text-2); box-sizing: border-box; }
.fc > li { padding: 10px 0; } .fc .what { font-size: 15px; } .fc .ev { margin: 5px 0 0; padding: 6px 10px; background: var(--surface-2); border-radius: 6px; font-size: 13.5px; max-width: 90ch; }
.fc .vd { font-weight: 600; color: var(--text); } .fc .q { margin-top: 4px; font-style: italic; } .grp h3 { margin: 22px 0 0; font-size: 15px; }
.frow { display: grid; grid-template-columns: 130px 1fr 330px; gap: 12px; align-items: center; padding: 4px 0; font-size: 13.5px; } .frow .bar.mood { margin: 0; }
@media (max-width: 700px) { .frow { grid-template-columns: 90px 1fr; } .frow .hval { grid-column: 1 / -1; } }
.top { position: relative; } .top a.info { position: absolute; right: 0; top: calc(50% - 5px); transform: translateY(-50%); margin: 0; padding: 4px; border: 0; color: var(--text-2); line-height: 0; } .top a.info:hover { color: var(--text); }
footer { border-top: 1px solid var(--line); margin-top: 40px; padding: 12px 0 4px; font-size: 12px; }
.cookies { background: var(--surface); border-top: 1px solid var(--line); padding: 14px 20px 12px; font-size: 14px; } .cookies .in2 { max-width: 860px; margin: 0 auto; }
.cookies h2 { font-size: 16px; margin: 0 0 10px; text-align: center; } .cookies p { margin: 7px 0; } .cookies .choice { display: none; flex-wrap: wrap; justify-content: center; gap: 12px 40px; margin: 16px 0 6px; }
.cookies.slide { position: fixed; left: 0; right: 0; bottom: 0; z-index: 30; max-height: 80vh; overflow: auto; box-sizing: border-box; box-shadow: 0 -6px 24px rgba(0,0,0,.14); transform: translateY(105%); visibility: hidden; transition: transform .35s ease-out, visibility 0s .35s; }
.cookies.slide.in { transform: none; visibility: visible; transition: transform .35s ease-out; } .cookies.slide .choice { display: flex; }
.cookies button { font: inherit; font-size: 13.5px; font-weight: 600; padding: 6px 14px; border-radius: 6px; border: 1px solid var(--text); background: var(--text); color: var(--surface); cursor: pointer; } .cookies button + button { background: none; color: var(--text); }
@media (prefers-reduced-motion: reduce) { .cookies.slide, .cookies.slide.in { transition: none; } } footer { border-top: 1px solid var(--line); margin-top: 40px; padding: 12px 0 4px; font-size: 12px; }
.todo li { margin: 4px 0; } .todo { color: var(--text-2); font-size: 13.5px; }
.moodcell { min-width: 140px; } .moodcell .bar.mood { margin: 6px 0 0; height: 8px; } .moodcell .bar.mood span { height: 8px; border-radius: 4px; } .st span { margin-right: 12px; white-space: nowrap; }
.tile { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; } .tile b { display: block; font-size: 20px; }
"""


# Shows one chapter at a time. A link to an item (#k12, #e3) opens the tab that holds it.
TABS_JS = """<script>
(function () {
  var tabs = [].slice.call(document.querySelectorAll('.tab'));
  var links = [].slice.call(document.querySelectorAll('nav a'));
  if (!tabs.length) return;
  document.documentElement.classList.add('js');
  function show() {
    var id = decodeURIComponent(location.hash.slice(1));
    var el = id ? document.getElementById(id) : null;
    var tab = el ? el.closest('.tab') : null;
    var name = tab ? tab.dataset.tab : tabs[0].dataset.tab;
    tabs.forEach(function (t) { t.classList.toggle('on', t.dataset.tab === name); });
    links.forEach(function (a) {
      var on = a.getAttribute('href') === '#' + name;
      a.classList.toggle('on', on);
      if (on) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
    if (el && el.tagName !== 'H2') el.scrollIntoView(); else window.scrollTo(0, 0);
  }
  window.addEventListener('hashchange', show);
  show();
})();
// Search box: <input class="search" data-for="ID">; hides the [data-name] items of #ID whose name does not contain the text.
// A <p class="filter" data-pick="ID"> beside it narrows the same items to those whose data-src is the button's data-f.
[].forEach.call(document.querySelectorAll('input.search'), function (box) {
  var scope = document.getElementById(box.dataset.for);
  if (!scope) return;
  var bar = document.querySelector('.filter[data-pick="' + box.dataset.for + '"]');
  var pick = '';
  var plain = function (s) { return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); };
  var apply = function () {
    var q = plain(box.value.trim()), shown = false, heads = [];
    [].forEach.call(scope.children, function (el) {
      if (el.dataset.name === undefined) { heads.push([el, false]); return; }
      el.hidden = (q !== '' && plain(el.dataset.name).indexOf(q) < 0) || (pick !== '' && el.dataset.src !== pick);
      if (!el.hidden && heads.length) heads[heads.length - 1][1] = true;
    });
    heads.forEach(function (h) { h[0].hidden = !h[1]; });  // a letter with no entry left
  };
  box.addEventListener('input', apply);
  if (bar) bar.addEventListener('click', function (ev) {
    var b = ev.target.closest('button');
    if (!b) return;
    [].forEach.call(bar.querySelectorAll('button'), function (x) { x.classList.toggle('on', x === b); });
    pick = b.dataset.f;
    apply();
  });
});
// Filter buttons: <p class="filter" data-for="ID"> with <button data-f="value">; hides the [data-k] items of #ID that differ.
// Several bars can filter the same list: a bar with data-key="who" compares data-who instead of data-k. A .grp left empty is hidden.
(function () {
  var bars = [].slice.call(document.querySelectorAll('.filter[data-for]'));
  bars.forEach(function (bar) {
    var scope = document.getElementById(bar.dataset.for);
    if (!scope) return;
    bar.addEventListener('click', function (ev) {
      var b = ev.target.closest('button');
      if (!b) return;
      [].forEach.call(bar.querySelectorAll('button'), function (x) { x.classList.toggle('on', x === b); });
      var mine = bars.filter(function (x) { return x.dataset.for === bar.dataset.for; });
      [].forEach.call(scope.querySelectorAll('[data-k]'), function (el) {
        el.hidden = mine.some(function (x) {
          var on = x.querySelector('button.on'), v = on ? on.dataset.f : '';
          return v !== '' && el.dataset[x.dataset.key || 'k'] !== v;
        });
      });
      [].forEach.call(scope.querySelectorAll('.grp'), function (g) { g.hidden = !g.querySelector('[data-k]:not([hidden])'); });
    });
  });
})();
</script>"""


# A few words at the top of each tab of a video page: what the data is and how to read it.
INTRO = {
    "speakers": "Les personnes entendues dans la vidéo, par opposition à celles dont on parle seulement. Les voix sont reconnues "
                "automatiquement ; le temps de parole, les tours et les mots sont mesurés sur la transcription. « Présence » dit si la "
                "personne anime la vidéo (host), y est invitée (guest) ou est entendue dans un extrait diffusé (clip). Un tour de parole "
                "est une prise de parole d’au moins quatre mots ; en dessous, c’est une interjection.",
    "segments": "La vidéo découpée en parties successives, du début à la fin. Pour chacune : sa fonction (ouverture, commentaire d’un "
                "extrait, développement d’une analyse, promotion…), qui parle et dans quelle proportion, puis les affirmations relevées, "
                "avec leur auteur. Cliquer sur la ligne grise sous une affirmation montre l’argument, la citation qui l’appuie et ce sur "
                "quoi elle porte, avec la position de l’auteur (support, oppose, neutral, ambivalent). Chaque horodatage ouvre la vidéo à "
                "ce moment sur YouTube.",
    "entities": "Les personnes, partis, organisations, médias, lieux et œuvres qui comptent dans la discussion, classés par nombre "
                "d’affirmations à leur sujet. « Fois nommé » compte les apparitions du nom dans la transcription. Le nom mène à la page "
                "qui regroupe ce qui est dit de cette entité dans toutes les vidéos.",
    "events": "Les événements réels commentés ou évoqués, sous leur nom d’usage, avec ce que la vidéo en dit. La date est aussi précise "
              "que la vidéo le permet. Le nom mène à la chronologie de toutes les vidéos.",
    "concepts": "Les idées, notions théoriques, étiquettes, expressions récurrentes et blagues de la chaîne utilisées ici. La définition "
                "vient de la vidéo quand elle explique le concept ; sinon c’est une définition générale donnée par le modèle, ou rien "
                "quand il s’agit d’une expression propre à la chaîne. « Usage » dit à quoi le concept sert dans cette vidéo. Le nom mène "
                "à la page du concept.",
    "references": "Les moments où les animateurs renvoient à quelque chose d’extérieur à la vidéo : une de leurs vidéos précédentes, un "
                  "livre, un article, un épisode passé d’une affaire. C’est là qu’un nouveau venu trouve le contexte qui lui manque.",
    "forecasts": "Ce que les animateurs annoncent pour la suite : qui se présentera, gagnera ou perdra, ce que fera un parti, comment "
                 "tournera un vote. « Engagement » dit si le pronostic est donné comme certain (affirmé), probable (prudent), sous "
                 "condition (conditionnel) ou par plaisanterie (ironique). Ce que chaque pronostic est devenu se lit dans le menu Pronostics.",
    "checks": "Des contrôles automatiques de ce que le modèle a produit, sans jugement sur le fond. Chaque citation est recherchée mot "
              "pour mot dans la transcription, près du moment indiqué et sur une ligne de la personne à qui l’affirmation est attribuée ; "
              "chaque horodatage doit être un repère réel de la transcription. Les écarts sont listés ci-dessous et signalés sur les "
              "affirmations concernées. Les messages sont en anglais.",
}


def clock(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    if m >= 60:
        return f"{m // 60} h {m % 60:02d}"
    return f"{m} min {s:02d}" if m else f"{s} s"


# Three parts: the channel as a whole, its team, and the data as extracted (everything built so far).
# The panel at the bottom of every page: why the site exists, that it is not the channel's, and a joke on cookie banners
# (the site uses no cookie; it only remembers in localStorage that the panel was closed). It slides up at the first visit,
# either button closes it, and the info icon at the right of the menu brings it back. Without JavaScript it is a plain box
# at the end of the page.
ABOUT_JS = """<script>
(function () {
  var bar = document.getElementById('apropos'), icon = document.querySelector('.top a.info');
  if (!bar) return;
  var seen = false;
  try { seen = localStorage.getItem('apropos-vu') === '1'; } catch (e) {}
  // Opened from the disk (file://), a browser may give every page its own storage: the choice then follows the links instead.
  var local = location.protocol === 'file:';
  if (local && /[?&]vu\\b/.test(location.search)) seen = true;
  function carry() {
    if (!local) return;
    [].forEach.call(document.querySelectorAll('a[href]'), function (a) {
      var h = a.getAttribute('href');
      if (/^[a-z]+:/i.test(h) || h.charAt(0) === '#' || h.indexOf('?') >= 0 || !/\\.html(#|$)/.test(h)) return;
      a.setAttribute('href', h.replace(/\\.html/, '.html?vu'));
    });
  }
  if (seen) carry();
  bar.classList.add('slide');
  function set(open) {
    bar.classList.toggle('in', open);
    bar.setAttribute('aria-hidden', open ? 'false' : 'true');
    if (icon) icon.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (!open) { try { localStorage.setItem('apropos-vu', '1'); } catch (e) {} carry(); }
  }
  bar.addEventListener('click', function (ev) { if (ev.target.closest('button')) set(false); });
  document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') set(false); });
  if (icon) icon.addEventListener('click', function (ev) { ev.preventDefault(); set(!bar.classList.contains('in')); });
  if (!seen) requestAnimationFrame(function () { requestAnimationFrame(function () { set(true); }); });
})();
</script>"""

SECTIONS = (("channel", "index.html", "La Chaîne"), ("team", "equipe.html", "L’équipe"), ("entities", "entites.html", "Entités"),
            ("concepts", "concepts.html", "Concepts"), ("forecasts", "pronostics.html", "Pronostics"),
            ("works", "references.html", "Œuvres et références"),
            ("data", "donnees.html", "Données"))


def placed(name: str) -> str:
    """Where a page goes in the site: the pages are named flat in this script (entity_<id>.html, concept_<id>.html,
    <date>_<video id>.html) and filed in a folder per kind when written."""
    for pattern, folder in ((r"entity_(.+\.html)", "entite"), (r"concept_(.+\.html)", "concept"), (r"(\d{8}_.+\.html)", "video")):
        m = re.fullmatch(pattern, name)
        if m:
            return f"{folder}/{m.group(1)}"
    return name


WRITTEN: set[str] = set()  # pages written by this run, to remove those of things that no longer exist


def emit(out_dir: Path, name: str, html_text: str, encoding: str = "utf-8") -> None:
    """Write a page at its place, with its links to the other pages rewritten for that place."""
    target = placed(name)
    up = "../" * target.count("/")
    html_text = re.sub(r'href="(?![a-z]+:)([^"#]+\.html)(#[^"]*)?"',
                       lambda m: f'href="{up}{placed(html.unescape(m.group(1))) if "/" not in m.group(1) else m.group(1)}{m.group(2) or ""}"', html_text)
    (out_dir / target).parent.mkdir(parents=True, exist_ok=True)
    (out_dir / target).write_text(scrub(html_text), encoding=encoding)  # last net: whatever the source, a hidden name is not written
    WRITTEN.add(target)


def page(title: str, body: str, section: str = "data") -> str:
    top = '<div class="top">' + "".join(
        f'<a href="{href}"{" class=\"on\" aria-current=\"true\"" if key == section else ""}>{label}</a>'
        for key, href, label in SECTIONS) + ('<a class="info" href="#apropos" title="À propos de ce site : afficher ou masquer" aria-label="À propos de ce site">'
                                             '<svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><circle cx="10" cy="10" r="8.2" fill="none" stroke="currentColor" stroke-width="1.6"/>'
                                             '<circle cx="10" cy="6.2" r="1.1" fill="currentColor"/><rect x="9.1" y="8.6" width="1.8" height="6" rx=".9" fill="currentColor"/></svg></a></div>')
    made = datetime.date.today()
    about = Path(__file__).resolve().parent / "about.fr.html"  # written by hand
    panel = ('<div class="cookies" id="apropos" role="region" aria-label="À propos de ce site"><div class="in2"><h2>Ce site n’utilise pas de cookies.</h2>'
             + (about.read_text(encoding="utf-8") if about.exists() else "")
             + '<p class="small">Ce site n’est ni réalisé, ni validé, ni soutenu par PaduTeam, et n’a aucun lien avec la chaîne ou ses animateurs. '
             'Tout ce qu’il affiche (résumés, affirmations, positions, définitions, verdicts) est produit automatiquement par un modèle de langage à '
             'partir des transcriptions des vidéos publiques, sans relecture systématique : chaque élément renvoie au moment de la vidéo d’où il vient, '
             f'pour pouvoir le vérifier. En cas de doute, la vidéo fait foi. Page générée le {made.day} {MONTHS[made.month - 1]} {made.year}.</p>'
             '<p class="choice"><button type="button">Accepter l’anarchisme collectiviste</button><button type="button">Refuser le capitalisme</button></p>'
             '</div></div>' + ABOUT_JS)
    body = top + body
    return (f"<!doctype html><html lang=\"fr\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{E(title)}</title><style>{CSS}</style></head><body><main>{body}<footer class=\"small\">Site indépendant, sans aucun lien avec PaduTeam ni ses animateurs. Contenu produit automatiquement, il peut contenir des erreurs.</footer></main>{panel}</body></html>")


def day(date: str) -> str:
    return f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else date


def claim_rows(rows: list[dict], titles: dict, own: str = "") -> str:
    """Claims from several videos, newest first, each linked to its place in its video page and on YouTube."""
    out = ['<ul class="claims">']
    for r in sorted(rows, key=lambda r: (r["date"], r["start"]), reverse=True):
        t = enrich.seconds_of(r["start"]) or 0
        who = (f'<a class="sp" href="entity_{E(r["speaker_entity"])}.html">{E(r["speaker"])}</a>' if r["speaker_entity"]
               else f'<span class="sp">{E(r["speaker"] or "?")}</span>')
        about = "".join(f'<a class="chip" href="{a["kind"][:-1].replace("entitie", "entity") + "_" + E(a["id"]) + ".html" if a["kind"] != "events" else "donnees.html#ev-" + E(a["id"])}">{E(a["name"])} · {E(a["position"])}</a>'
                        for a in r["about"] if a["id"] != own)
        out.append(f'<li data-k="{E(r.get("position", ""))}"><a class="t" href="https://www.youtube.com/watch?v={E(r["video"])}&t={t}s" target="_blank" rel="noopener">'
                   f'{E(day(r["date"]))} {E(r["start"])}</a>{who}{E(r["claim"])}'
                   f'<div class="small">{E(r["speaker_kind"])}{" · " + E(r["position"]) if r.get("position") else ""} · {E(r["tone"])} · '
                   f'<a href="{E(r["file"])}.html#{E(r["claim_id"])}">{E(titles.get(r["video"], r["video"]))}</a></div>'
                   + (f'<div class="chips" style="margin-top:4px">{about}</div>' if about else "") + "</li>")
    out.append("</ul>")
    return "".join(out)


def stance_line(counts: dict) -> str:
    order = ("support", "criticism", "oppose", "ambivalent", "neutral")
    return '<span class="st">' + "".join(f"<span>{E(k)} {counts[k]}</span>" for k in order if counts.get(k)) + "</span>"


ZERO = {"support": 0, "criticism": 0, "oppose": 0, "neutral": 0, "ambivalent": 0}
POSITIONS = (("", "Tout"), ("support", "Soutien"), ("criticism", "Critique d’allié"), ("oppose", "Rejet"),
             ("neutral", "Neutre"), ("ambivalent", "Partagé"))
MOOD = (("neg", "oppose", "rejet"), ("neg2", "criticism", "critique d’allié"), ("mid", "other", "neutres ou partagées"), ("pos", "support", "pour"))
LEGEND = ('<p class="legend"><span><i style="background:var(--neg)"></i>rejet d’un adversaire</span>'
          '<span><i style="background:var(--neg2)"></i>critique d’un allié</span><span><i style="background:var(--mid)"></i>neutre ou partagé</span>'
          '<span><i style="background:var(--pos)"></i>pour</span></p>')


def tally(rows: list[dict]) -> dict:
    """Counts of positions in claims, with `other` (neutral + ambivalent), `n` and `net` in [-1, 1]:
    a support weighs +1, a rejection -1, a criticism of an ally -0.5."""
    c = dict(ZERO)
    for r in rows:
        c[r["position"]] += 1
    c["other"] = c["neutral"] + c["ambivalent"]
    c["n"] = len(rows)
    c["net"] = (c["support"] - c["oppose"] - 0.5 * c["criticism"]) / c["n"] if rows else 0.0
    return c


def hosts(e: dict) -> list[dict]:
    """The claims of the team (all hosts together) about an entity."""
    return [r for r in e["claims_about"] if r["speaker_kind"] == "hosts"]


def mood_bar(c: dict, label: str) -> str:
    n = c["n"] or 1
    return (f'<div class="bar mood" role="img" aria-label="{E(label)}">'
            + "".join(f'<span style="flex:{c[k]};background:var(--{v})" title="{c[k]} {name}, {c[k] / n:.0%}"></span>' for v, k, name in MOOD if c[k])
            + '</div><div class="who">' + "".join(f"<span>{c[k] / n:.0%} {name}</span>" for _, k, name in MOOD if c[k]) + "</div>")


def scale_row(name: str, c: dict, biggest: int, extra: str = "", attrs: str = "") -> str:
    """One line of the for/against scale: rejections and criticisms to the left, supports to the right."""
    tip = f'{c["support"]} pour, {c["criticism"]} critiques d’allié, {c["oppose"]} rejets, {c["other"]} neutres ou partagées'
    return (f'<div class="dv" {attrs} title="{E(tip)}">{name}<span class="dvl">'
            + (f'<i style="width:{100 * c["oppose"] / biggest:.1f}%"></i>' if c["oppose"] else "")
            + (f'<i class="soft" style="width:{100 * c["criticism"] / biggest:.1f}%"></i>' if c["criticism"] else "")
            + '</span><span class="dvr">' + (f'<i style="width:{100 * c["support"] / biggest:.1f}%"></i>' if c["support"] else "")
            + f'</span><span class="dvt">{c["oppose"]} rejets · {c["criticism"]} critiques · {c["support"]} pour'
            + (f' · {c["other"]} autres' if c["other"] else "") + extra + "</span></div>")


SCALE_HEAD = '<div class="dv head small"><span></span><span class="dvl">← contre</span><span class="dvr">pour →</span><span></span></div>'


def filter_bar(target: str, options) -> str:
    return (f'<p class="filter" data-for="{E(target)}">'
            + "".join(f'<button type="button" data-f="{E(value)}"{" class=\"on\"" if n == 0 else ""}>{E(label)}</button>'
                      for n, (value, label) in enumerate(options)) + "</p>")


def fiche_head(e: dict, files: dict, titles: dict) -> str:
    """Top of an entity's page: how the team treats it, video by video, and what it is associated with."""
    mine = hosts(e)
    if not mine:
        return '<p class="small">L’équipe ne fait aucune affirmation à son sujet dans l’échantillon.</p>'
    c = tally(mine)
    out = ['<div class="card"><p class="small" style="margin:0 0 4px">Ce qu’en dit l’équipe, sur '
           f'{c["n"]} affirmation(s) des animateurs</p>', mood_bar(c, "Position de l’équipe")]
    per_video = {}
    for r in mine:
        per_video.setdefault(r["video"], []).append(r)
    dots = ""
    for v in sorted(e["videos"], key=lambda v: v["date_of_video"]):
        rows = per_video.get(v["video"], [])
        k = tally(rows)
        kind = ("" if not rows else "pos" if k["net"] > 0.2 else "neg2" if k["net"] < -0.2 and k["criticism"] > k["oppose"]
                else "neg" if k["net"] < -0.2 else "mid")
        what = {"": "aucune affirmation de l’équipe", "pos": "plutôt pour", "neg": "plutôt contre", "neg2": "critique d’allié",
                "mid": "neutre ou partagé"}[kind]
        style = f"background:var(--{kind})" if kind else "border-color:var(--text-2)"
        dots += (f'<a class="u{" on" if kind else ""}" href="{E(files[v["video"]])}.html" style="{style}" '
                 f'title="{E(day(v["date_of_video"]))} · {E(titles[v["video"]])} · {len(rows)} affirmation(s), {what}"></a>')
    out.append('<p class="small" style="margin:14px 0 4px">Vidéo par vidéo, de la plus ancienne à la plus récente : la position dominante '
               f'de l’équipe</p><div class="units">{dots}</div>')
    near = {}
    for r in mine:
        for a in r["about"]:
            if a["id"] != e["id"]:
                key = (a["kind"], a["id"], a["name"])
                near[key] = near.get(key, 0) + 1
    for kind, label, href in (("entities", "Souvent cité avec", "entity_{}.html"), ("concepts", "Concepts associés", "concept_{}.html")):
        chips = "".join(f'<a class="chip" href="{E(href.format(i))}">{E(name)} ×{n}</a>'
                        for (k, i, name), n in sorted(near.items(), key=lambda kv: -kv[1]) if k == kind and n >= 2)
        if chips:
            out.append(f'<p class="small" style="margin:14px 0 4px">{label}</p><div class="chips" style="margin:0">{chips}</div>')
    return "".join(out) + "</div>"


def build_entities(agg: dict | None, out_dir: Path) -> None:
    """The "Entités" part: how the team as a whole treats the people and organisations it talks about."""
    body = ["<h1>Entités</h1>"]
    if not agg:
        emit(out_dir, "entites.html", page("Entités", "".join(body) + "<p>Non construit : lancer d’abord les étapes 05 et 06.</p>",
                                                  "entities"), encoding="utf-8")
        return
    link = lambda e: f'<a class="dvn" href="entity_{E(e["id"])}.html">{E(e["name"])}</a>'
    ents = []
    for e in agg["entities"]:
        if e["category"] != "channel_team" and e["name"] != "PaduTeam":  # the team and its channel are the speaker here, not a subject
            rows = hosts(e)
            if rows:
                ents.append((e, rows, tally(rows)))
    ents.sort(key=lambda x: -x[2]["n"])
    n_videos = len(agg["videos"])
    body.append(f'<p>Comment l’équipe, prise comme un tout, parle des personnes et des organisations : {sum(x[2]["n"] for x in ents)} '
                f'affirmations des animateurs sur {len(ents)} entités, dans {n_videos} vidéos.</p>')
    types = (("person", "Personnes"), ("party", "Partis"), ("media", "Médias"), ("organisation", "Organisations"),
             ("work", "Œuvres"), ("place", "Lieux"), ("other", "Autres"))

    # --- 1. ranking
    by_size = sorted(ents, key=lambda x: -x[2]["n"])
    shown = [x for x in by_size if x[2]["n"] >= 3][:100]
    biggest = max([1] + [max(c["support"], c["oppose"] + c["criticism"]) for _, _, c in shown])
    top = (filter_bar("ranking", [("", "Tout")] + [(k, label) for k, label in types if any(e["type"] == k for e, _, _ in shown)])
           + LEGEND + '<div id="ranking">' + SCALE_HEAD
           + "".join(scale_row(link(e), c, biggest, f' · {e["videos_count"]} vidéo(s)', f'data-k="{E(e["type"])}"') for e, _, c in shown) + "</div>")

    # --- 2. friends and enemies
    pts = [x for x in by_size if x[2]["n"] >= 4][:70]
    W, H, L, R, T, B = 1000, 620, 56, 24, 24, 46
    top_n = max(c["n"] for _, _, c in pts) if pts else 1
    px = lambda s: L + (s + 1) / 2 * (W - L - R)
    # the scale starts at the smallest entity plotted and is logarithmic, so that the many small ones spread out
    low = max(4, min([c["n"] for _, _, c in pts] + [top_n]) * 0.9)
    py = lambda n: H - B - 14 - (math.log(n) - math.log(low)) / max(math.log(top_n) - math.log(low), 1e-9) * (H - T - B - 14)
    groups = (("person", "Personnes", "var(--s1)"), ("party", "Partis", "var(--s2)"), ("media", "Médias", "var(--s3)"), ("", "Organisations et autres", "var(--s4)"))
    colour_of = lambda e: next((c for k, _, c in groups if k == e["type"]), "var(--s4)")
    svg = [f'<svg class="plot" viewBox="0 0 {W} {H}" role="img" aria-label="Chaque entité selon la position de l’équipe et le nombre d’affirmations">']
    for n in [x for x in (5, 10, 25, 50, 100, 200, 500, 1000, 2000) if low <= x <= top_n]:
        svg.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{py(n):.1f}" y2="{py(n):.1f}"/><text class="tick" x="{L - 8}" y="{py(n) + 4:.1f}" text-anchor="end">{n}</text>')
    svg.append(f'<line class="axis" x1="{px(0):.1f}" x2="{px(0):.1f}" y1="{T}" y2="{H - B}"/><line class="axis" x1="{L}" x2="{W - R}" y1="{H - B}" y2="{H - B}"/>'
               f'<text class="tick" x="{px(-1):.1f}" y="{H - B + 20}">contre</text><text class="tick" x="{px(0):.1f}" y="{H - B + 20}" text-anchor="middle">partagé ou neutre</text>'
               f'<text class="tick" x="{px(1):.1f}" y="{H - B + 20}" text-anchor="end">pour</text>'
               f'<text class="tick" x="{L - 8}" y="{T + 2}" text-anchor="end">affirm.</text>')
    # boxes of the points and of the labels already drawn, to leave out a name rather than print it over something
    placed = [(px(c["net"]) - 8, py(c["n"]) - 8, px(c["net"]) + 8, py(c["n"]) + 8) for _, _, c in pts]
    for rank, (e, _, c) in enumerate(pts):
        x, y = px(c["net"]), py(c["n"])
        tip = f'{e["name"]} : {c["n"]} affirmations, {c["support"]} pour, {c["criticism"]} critiques d’allié, {c["oppose"]} rejets, {c["other"]} autres'
        label = ""
        width = 7.4 * len(e["name"])
        for right in ((True, False) if c["net"] < 0.4 else (False, True)):  # the most discussed first; others only where there is room
            box = (x + 10, y - 9, x + 10 + width, y + 9) if right else (x - 10 - width, y - 9, x - 10, y + 9)
            own = (x - 8, y - 8, x + 8, y + 8)
            if box[0] < L or box[2] > W - 2 or any(b != own and box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in placed):
                continue
            placed.append(box)
            label = f'<text class="lab" x="{x + (10 if right else -10):.1f}" y="{y + 4:.1f}" text-anchor="{"start" if right else "end"}">{E(e["name"])}</text>'
            break
        svg.append(f'<a href="entity_{E(e["id"])}.html"><circle cx="{x:.1f}" cy="{y:.1f}" r="7" style="fill:{colour_of(e)}"><title>{E(tip)}</title></circle>{label}</a>')
    svg.append("</svg>")
    amis = ('<p class="legend">' + "".join(f'<span><i style="background:{c};border-radius:50%"></i>{label}</span>' for _, label, c in groups) + "</p>"
            + "".join(svg) + '<p class="small">Une entité est nommée sur la carte quand la place le permet, les plus commentées d’abord ; survoler un '
            'point donne les autres, et tous les chiffres sont dans l’onglet Palmarès. Seules les ' + str(len(pts)) + ' entités les plus commentées y figurent.</p>')

    # --- 3. by category
    cats = (("politician", "Politiques"), ("journalist_media", "Journalistes et figures des médias"), ("influencer_creator", "Influenceurs et créateurs"),
            ("activist_union", "Militants et syndicalistes"), ("expert_academic", "Experts et universitaires"), ("other", "Autres personnes"),
            ("unknown", "Personnes non classées"))
    families = [(label, [x for x in ents if x[0]["type"] == "person" and x[0]["category"] == k]) for k, label in cats]
    families += [(label, [x for x in ents if x[0]["type"] == k]) for k, label in types if k != "person"]
    par_cat = [LEGEND]
    for label, members in families:
        if not members:
            continue
        c = tally([r for _, rows, _ in members for r in rows])
        chips = "".join(f'<a class="chip" href="entity_{E(e["id"])}.html" title="{k["n"]} affirmations, {k["support"]} pour, {k["criticism"]} critiques, {k["oppose"]} rejets">'
                        f'{E(e["name"])} {k["net"]:+.1f}</a>' for e, _, k in members[:10])
        par_cat.append(f'<div class="card"><h3>{E(label)}</h3><p class="meta" style="margin:0 0 8px">{len(members)} entité(s) · {c["n"]} affirmations</p>'
                       + mood_bar(c, f"Position de l’équipe envers : {label}")
                       + f'<p class="small" style="margin:12px 0 4px">Les plus commentés, avec leur score de −1 (contre) à +1 (pour)</p>'
                       f'<div class="chips" style="margin:0">{chips}</div></div>')

    # --- 4. nature of the claims
    enough = min(50, max(8, len(agg["videos"]) // 6))  # a share means little on a handful of claims: the floor grows with the run
    def ranked(title: str, intro: str, key, text) -> str:
        rows = sorted((x for x in ents if x[2]["n"] >= enough), key=lambda x: -key(x[1]))[:10]
        best = max([key(r) for _, r, _ in rows] + [0.0001])
        return (f'<h2>{title}</h2><p class="intro">{intro}</p><div class="chart">' + "".join(
            f'<div class="hrow ent"><a class="dvn" href="entity_{E(e["id"])}.html">{E(e["name"])}</a><span class="htrack"><span class="hbar" '
            f'style="width:{100 * key(r) / best:.1f}%;background:var(--s1)" title="{E(e["name"])} : {E(text(r))}"></span></span>'
            f'<span class="hval">{text(r)}</span></div>' for e, r, _ in rows) + "</div>")
    share = lambda rows, f: sum(1 for r in rows if f(r)) / len(rows)
    nature = (ranked("Les plus moqués", "La part des affirmations de l’équipe dites sur le ton de la moquerie, parmi les entités avec au "
                     f"moins {enough} affirmations.", lambda r: share(r, lambda x: x["tone"] == "mocking"),
                     lambda r: f'<b>{share(r, lambda x: x["tone"] == "mocking"):.0%}</b> de {len(r)}')
              + ranked("Les plus argumentés", "La part des affirmations appuyées sur un raisonnement développé : ceux que l’équipe prend la peine "
                       "de réfuter ou de défendre avec des arguments.", lambda r: share(r, lambda x: x["justification"] == "developed"),
                       lambda r: f'<b>{share(r, lambda x: x["justification"] == "developed"):.0%}</b> de {len(r)}')
              + ranked("Ceux dont on parle hors extrait", "La part des affirmations faites dans un développement propre de l’équipe, et non en "
                       "réaction à un extrait : les sujets que l’équipe amène d’elle-même.", lambda r: share(r, lambda x: x["function"] == "development"),
                       lambda r: f'<b>{share(r, lambda x: x["function"] == "development"):.0%}</b> de {len(r)}'))

    # --- 5. heard or only talked about
    heard = sorted((x for x in ents if x[0]["heard_seconds"] > 0), key=lambda x: -x[0]["heard_seconds"])[:20]
    longest = max([x[0]["heard_seconds"] for x in heard] + [1])
    never = [x for x in ents if x[0]["type"] == "person" and not x[0]["heard_seconds"]][:14]
    entendus = ('<h2>Ceux qu’on entend</h2><p class="intro">Les personnes entendues dans un extrait ou comme invitées, par temps de parole cumulé. '
                'À droite : leurs propres affirmations relevées, puis celles de l’équipe à leur sujet.</p><div class="chart">'
                + "".join(f'<div class="hrow ent"><a class="dvn" href="entity_{E(e["id"])}.html">{E(e["name"])}</a><span class="htrack"><span class="hbar" '
                          f'style="width:{100 * e["heard_seconds"] / longest:.1f}%;background:var(--s1)" title="{E(e["name"])} : entendu {clock(e["heard_seconds"])}"></span></span>'
                          f'<span class="hval"><b>{clock(e["heard_seconds"])}</b> · {len(e["claims_by"])} dites · {c["n"]} reçues</span></div>'
                          for e, _, c in heard)
                + '</div><h2>Ceux dont on parle sans les entendre</h2><p class="intro">Les personnes les plus commentées par l’équipe qui ne sont '
                'entendues dans aucune vidéo de l’échantillon.</p><div class="chips">'
                + "".join(f'<a class="chip" href="entity_{E(e["id"])}.html">{E(e["name"])} · {c["n"]} affirmations</a>' for e, _, c in never) + "</div>")

    chapters = [
        ("tab-top", "Palmarès", "De qui l’équipe parle le plus, toutes voix confondues. Chaque ligne compte ses affirmations sur une entité : à "
         "droite les favorables, à gauche les défavorables, en distinguant le rejet d’un adversaire de la critique adressée à un allié. Les "
         "boutons filtrent par type ; seules les cent entités les plus commentées sont listées. Le nom mène à la fiche de l’entité.", top),
        ("tab-map", "Amis et ennemis", "Chaque point est une entité. De gauche à droite : de « contre » à « pour », la moyenne des affirmations "
         "de l’équipe (un soutien vaut +1, un rejet −1, une critique d’allié −0,5, le reste 0). De bas en haut : le nombre d’affirmations, sur "
         "une échelle logarithmique. En haut à gauche, les adversaires principaux ; en haut à droite, les alliés ; au centre, les cas "
         "partagés ou surtout décrits.", amis),
        ("tab-cat", "Par catégorie", "Comment l’équipe traite chaque famille : les personnes selon ce pour quoi elles sont connues, puis les "
         "autres types d’entités. La barre donne la répartition de toutes les affirmations de l’équipe sur la famille.", "".join(par_cat)),
        ("tab-nature", "Nature des affirmations", "Non plus la position, mais la manière : le ton, le degré d’argumentation et le contexte, tels "
         "que le modèle les a relevés. Trois classements, chacun limité aux dix premiers.", nature),
        ("tab-heard", "Entendus ou évoqués", "Qui la chaîne fait entendre, et qui elle commente sans lui donner la parole.", entendus),
    ]
    emit(out_dir, "entites.html", page("Entités", "".join(body) + tabbed(chapters), "entities"), encoding="utf-8")


THEMES = {
    "economie_politique": ("Économie politique", "La critique marxiste de l’économie : valeur, capital, profit, salaire, exploitation, crises, dette."),
    "classes_sociales": ("Classes sociales", "Les classes, leurs intérêts et leurs alliances ; qui vote pour qui."),
    "strategie_electorale": ("Stratégie électorale", "Élections, candidatures, alliances, sondages, pronostics, tactiques de campagne."),
    "courants_politiques": ("Courants politiques", "Les familles et étiquettes idéologiques : social-démocratie, fascisme, libéralisme, communisme, réformisme…"),
    "etat_institutions": ("État et institutions", "L’État, les institutions, les politiques et services publics : Sécurité sociale, planification, budget, police."),
    "medias_discours": ("Médias et discours", "Les médias, la communication, la rhétorique, la façon dont on parle de politique."),
    "international": ("International", "Géopolitique, impérialisme, guerres, relations entre pays."),
    "luttes_organisation": ("Luttes et organisation", "Mouvements sociaux, syndicats, militantisme, manière de s’organiser."),
    "vie_de_la_chaine": ("Vie de la chaîne", "La chaîne elle-même : ses rubriques, ses blagues, sa communauté, ses projets."),
    "autre": ("Autres", "Ce qui n’entre dans aucun des thèmes précédents."),
}
NATURES = {
    "outil_de_la_chaine": ("Outils de la chaîne", "Les grilles d’analyse et méthodes fabriquées par la chaîne et utilisées sérieusement : un graphique, une typologie, une méthode de pronostic. À connaître en premier pour suivre une vidéo."),
    "etiquette_polemique": ("Étiquettes polémiques", "Les surnoms, labels et formules qui servent à qualifier ou à moquer un adversaire ou un comportement."),
    "blague_recurrente": ("Blagues récurrentes", "Les running gags de la chaîne, sans prétention analytique."),
    "notion_theorique": ("Notions théoriques", "Les notions établies venues de Marx, de la sociologie, de l’économie, de la science politique ou de l’histoire."),
    "expression_courante": ("Vocabulaire politique courant", "Le vocabulaire ordinaire du débat politique et médiatique, ni propre à la chaîne ni théorique."),
    "autre": ("Autres", "Ce qui n’entre dans aucune des natures précédentes."),
}


def build_references(agg: dict | None, out_dir: Path) -> None:
    """The "Œuvres et références" part: the books, channels, accounts, media and articles the videos discuss or point to."""
    body = ["<h1>Œuvres et références</h1>"]
    if not agg:
        emit(out_dir, "references.html", page("Œuvres et références", "".join(body) + "<p>Non construit : lancer d’abord les étapes 05 et 06.</p>",
                                                     "works"), encoding="utf-8")
        return
    files = {v["id"]: v["file"] for v in agg["videos"]}
    titles = {v["id"]: v["title"] or v["id"] for v in agg["videos"]}
    refs = agg.get("references", [])

    def entity_block(es: list[dict], what: str) -> str:
        """The for/against scale of those the team makes claims about, then a table of all of them."""
        es = sorted(es, key=lambda e: (-e["videos_count"], -len(hosts(e)), -e["heard_seconds"], e["name"]))
        if not es:
            return "<p>—</p>"
        judged = sorted(((e, tally(hosts(e))) for e in es if len(hosts(e)) >= 3), key=lambda x: -x[1]["n"])[:25]
        out = []
        if judged:
            biggest = max(max(c["oppose"] + c["criticism"], c["support"]) for _, c in judged) or 1
            out.append(f'<h2>Ce qu’en dit l’équipe</h2><p class="intro">Pour {E(what)} les plus commentés par l’équipe (vingt-cinq au plus, avec au moins trois affirmations).</p>'
                       + LEGEND + '<div id="ranking">' + SCALE_HEAD
                       + "".join(scale_row(f'<a class="dvn" href="entity_{E(e["id"])}.html" title="{E(e["name"])}">{E(e["name"])}</a>', c, biggest,
                                           f' · {e["videos_count"]} vidéo(s)') for e, c in judged) + "</div>")
        rows = []
        for e in es:
            last = max(e["videos"], key=lambda v: v["date_of_video"])
            others = len(e["videos"]) - 1
            rows.append(f'<tr><td><a href="entity_{E(e["id"])}.html">{E(e["name"])}</a></td><td>{E(last["role"])}'
                        f'<div class="small">dans <a href="{E(files[last["video"]])}.html">{E(titles[last["video"]])}</a> ({E(day(last["date_of_video"]))})'
                        + (f' et {others} autre(s) vidéo(s)' if others else "") + '</div></td>'
                        f'<td class="num">{e["videos_count"]}</td><td class="num">{len(hosts(e)) or ""}</td>'
                        f'<td class="num">{clock(e["heard_seconds"]) if e["heard_seconds"] else ""}</td></tr>')
        out.append(f'<h2>Liste complète ({len(es)})</h2><table><tr><th>Nom</th><th>Ce que c’est, d’après la vidéo la plus récente</th>'
                   '<th class="num">Vidéos</th><th class="num">Affirm. de l’équipe</th><th class="num">Entendu</th></tr>' + "".join(rows) + "</table>")
        return "".join(out)

    def reference_block(kinds: tuple, title: str, intro: str) -> str:
        mine = sorted((r for r in refs if r["kind"] in kinds), key=lambda r: (r["date"], r["start"]), reverse=True)
        if not mine:
            return ""
        rows = "".join(
            f'<tr><td><b>{E(r["target"])}</b></td><td>{E(r["note"])}</td><td><a href="{E(r["file"])}.html#tab-references">{E(titles[r["video"]])}</a>'
            f'<div class="small">{E(day(r["date"]))} à <a href="https://www.youtube.com/watch?v={E(r["video"])}&t={enrich.seconds_of(r["start"]) or 0}s" '
            f'target="_blank" rel="noopener">{E(r["start"])}</a></div></td></tr>' for r in mine)
        return (f'<h2>{E(title)} ({len(mine)})</h2><p class="intro">{E(intro)}</p>'
                '<table><tr><th>Référence</th><th>Ce qui en est dit</th><th>Vidéo</th></tr>' + rows + "</table>")

    def own_block() -> str:
        """The references to the channel's own videos, with the video each one seems to mean, and the videos most pointed to."""
        mine = sorted((r for r in refs if r["kind"] == "own_video"), key=lambda r: (r["date"], r["start"]), reverse=True)
        linked = {(x["video"], x["start"], x["target"]): x for x in agg.get("own_video_links", []) if x.get("to")}
        sure = {"high": "confiance élevée", "medium": "confiance moyenne", "low": "confiance faible"}

        def to_video(x: dict) -> str:
            here = files.get(x["to"])  # the video meant is itself in the run: link to its page
            href = f'{E(here)}.html' if here else f'https://www.youtube.com/watch?v={E(x["to"])}'
            return (f'<a href="{href}"' + ("" if here else ' target="_blank" rel="noopener"') + f'>{E(x["to_title"])}</a>'
                    f'<div class="small">{E(day(x["to_date"]))}' + ("" if here else " · sur YouTube, vidéo pas encore analysée") + "</div>")
        out = []
        if not agg.get("own_video_links"):
            out.append('<p class="small">Renvois non reliés à leur vidéo : lancer <code>06_cross_video/link_own_videos.py</code>.</p>')
        else:
            pointed = {}
            for r in mine:
                x = linked.get((r["video"], r["start"], r["target"]))
                if x:
                    pointed.setdefault(x["to"], {"x": x, "from": []})["from"].append(r)
            ranked = sorted(pointed.values(), key=lambda p: (-len({r["video"] for r in p["from"]}), -len(p["from"]), p["x"]["to_date"]))
            most = max([len(p["from"]) for p in ranked] + [1])
            out.append(f'<h2>Les vidéos les plus référencées</h2><p class="intro">{len(linked)} renvois sur {len(mine)} ont pu être reliés à '
                       f'une vidéo, soit {len(ranked)} vidéos différentes. Les autres sont trop vagues (« nos analyses précédentes ») ou '
                       'ne correspondent à aucun titre.</p><div class="chart">'
                       + "".join(f'<div class="hrow vid own"><span class="dvn" title="{E(p["x"]["to_title"])}">{to_video(p["x"])}</span>'
                                 f'<span class="htrack"><span class="hbar" style="width:{100 * len(p["from"]) / most:.1f}%;background:var(--s1)"></span></span>'
                                 f'<span class="hval"><b>{len(p["from"])}</b> renvoi(s)</span></div>' for p in ranked) + "</div>")
        rows = []
        for r in mine:
            x = linked.get((r["video"], r["start"], r["target"]))
            rows.append(f'<tr><td><b>{E(r["target"])}</b><div class="small">{E(r["note"])}</div></td>'
                        f'<td>{to_video(x) + "<div class=small>" + sure[x["confidence"]] + "</div>" if x else "<span class=small>non reliée</span>"}</td>'
                        f'<td><a href="{E(r["file"])}.html#tab-references">{E(titles[r["video"]])}</a><div class="small">{E(day(r["date"]))} à '
                        f'<a href="https://www.youtube.com/watch?v={E(r["video"])}&t={enrich.seconds_of(r["start"]) or 0}s" target="_blank" rel="noopener">{E(r["start"])}</a></div></td></tr>')
        out.append(f'<h2>Tous les renvois ({len(mine)})</h2><p class="intro">Du plus récent au plus ancien.</p>'
                   '<table><tr><th>Ce à quoi les animateurs renvoient</th><th>Vidéo visée (hypothèse)</th><th>Dit dans</th></tr>' + "".join(rows) + "</table>")
        return "".join(out)

    ents = [e for e in agg["entities"] if e["category"] != "channel_team" and e["name"] != "PaduTeam"]
    works = [e for e in ents if e["type"] == "work"]
    creators = [e for e in ents if e["category"] == "influencer_creator"]
    media = [e for e in ents if e["type"] == "media" or e["category"] == "journalist_media"]
    authors = [e for e in ents if e["category"] == "expert_academic"]
    own = [r for r in refs if r["kind"] == "own_video"]
    body.append(f'<p>Ce que la chaîne lit, regarde et cite : {len(works)} œuvres, {len(creators)} créateurs de contenu, {len(media)} médias et '
                f'journalistes, {len(authors)} auteurs et experts, et {len(refs)} renvois relevés au fil des vidéos, dont {len(own)} à ses propres vidéos.</p>')
    passing = ("Relevés au moment où un animateur les mentionne, sous le nom que la vidéo leur donne : la même référence peut donc apparaître "
               "sous plusieurs formes.")
    chapters = [
        ("tab-works", f"Livres et œuvres ({len(works)})", "Les livres, films, séries, documentaires et programmes qui comptent dans une "
         "discussion, puis les livres simplement cités au passage. Le nom mène à la fiche de l’œuvre, avec tout ce qui en est dit.",
         entity_block(works, "les œuvres") + reference_block(("book",), "Livres cités au passage", passing)),
        ("tab-creators", f"Créateurs ({len(creators)})", "Les vidéastes, streamers, influenceurs et comptes que la chaîne commente, "
         "cite ou auxquels elle répond. « Entendu » indique le temps pendant lequel on entend leur voix en extrait.",
         entity_block(creators, "les créateurs")),
        ("tab-media", f"Médias ({len(media)})", "Les journaux, chaînes, émissions, revues et journalistes, puis les émissions "
         "et vidéos citées au passage.",
         entity_block(media, "les médias et journalistes") + reference_block(("media",), "Émissions et vidéos citées au passage", passing)),
        ("tab-authors", f"Auteurs ({len(authors)})", "Les théoriciens, universitaires, économistes et experts sur lesquels la "
         "chaîne s’appuie ou qu’elle conteste.", entity_block(authors, "les auteurs et experts")),
        ("tab-articles", f'Articles ({sum(1 for r in refs if r["kind"] in ("article", "other"))})', "Les articles de presse, "
         "puis les autres documents cités : sondages, rapports, publications sur les réseaux, discours.",
         reference_block(("article",), "Articles", passing) + reference_block(("other",), "Autres documents", passing)),
        ("tab-own", f"Vidéos de la chaîne ({len(own)})", "Les moments où les animateurs renvoient à une de leurs vidéos "
         "précédentes. C’est le fil à suivre pour un nouveau venu : ce que la chaîne suppose déjà vu. Les animateurs donnent rarement "
         "le titre de la vidéo visée ; un modèle l’a cherchée parmi les titres de la chaîne, et le lien proposé est une hypothèse, "
         "avec son degré de confiance.", own_block()),
    ]
    emit(out_dir, "references.html", page("Œuvres et références", "".join(body) + tabbed(chapters), "works"), encoding="utf-8")


# How much a video explains a concept, from least to most (field `explanation` of the extraction), with the opacity of its mark.
VERDICTS = {"confirmed": ("Confirmé", "var(--pos)"), "partly": ("En partie", "var(--mid)"), "refuted": ("Réfuté", "var(--neg)"),
            "void": ("Sans objet", ""), "open": ("En attente", ""), "unknown": ("Sans verdict", "")}
SETTLED = ("confirmed", "partly", "refuted", "void")
COMMITMENTS = {"firm": "affirmé", "hedged": "prudent", "conditional": "conditionnel", "ironic": "ironique"}
STATES = {"overdue": "Échu, sans verdict", "ahead": "À venir", "undated": "Sans échéance"}


def due_text(due: str) -> str:
    """'2027-04-11' -> '11 avr. 2027', '2027-04' -> 'avr. 2027', '2027' -> '2027'."""
    parts = due.split("-")
    if len(parts) == 1 or not parts[1].isdigit() or not 1 <= int(parts[1]) <= 12:
        return due
    return (f"{int(parts[2])} " if len(parts) == 3 else "") + f"{MONTHS[int(parts[1]) - 1]} {parts[0]}"


def span_text(days: int) -> str:
    """A number of days in words: '12 jours', '3 mois', '1 an et 2 mois'."""
    if days < 2:
        return "1 jour" if days == 1 else "le jour même"
    if days < 60:
        return f"{days} jours"
    months = round(days / 30.44)
    if months < 12:
        return f"{months} mois"
    years, rest = divmod(months, 12)
    return f"{years} an{'s' if years > 1 else ''}" + (f" et {rest} mois" if rest else "")


def judged(f: dict, kept: dict, today: str) -> dict:
    """Where a forecast stands: the channel's later videos first, then the web search; `state` is settled, overdue
    (its date is passed and nothing settles it), ahead, or undated."""
    v = kept.get(f"{f['video']}:{f['forecast_id']}", {})
    ch, web = v.get("channel", {}), v.get("web", {})
    if ch.get("verdict") in SETTLED:
        verdict, by, src = ch["verdict"], "channel", ch
    elif web.get("verdict") in SETTLED:
        verdict, by, src = web["verdict"], "web", web
    else:
        verdict = "open" if "open" in (ch.get("verdict"), web.get("verdict")) else "unknown"
        by, src = "", (web if web.get("evidence") else ch)
    passed = (f["due"] + "-99-99"[len(f["due"]) - 4:]) < today if f["due"] else None
    state = ("settled" if verdict in SETTLED else "overdue" if passed else "ahead" if passed is False or verdict == "open" else "undated")
    return {"verdict": verdict, "by": by, "state": state, "evidence": src.get("evidence", ""), "videos": ch.get("videos", []) if by != "web" else [],
            "sources": web.get("sources", []) if by == "web" else [], "checked_on": web.get("checked_on", ""), "searched": bool(web)}


def verdict_mark(j: dict) -> str:
    label, colour = VERDICTS[j["verdict"]] if j["state"] in ("settled",) else (STATES[j["state"]], "")
    dot = f'<i class="dot" style="background:{colour}"></i>' if colour else '<i class="dot hollow"></i>'
    return f'{dot}<span class="vd">{E(label)}</span>'


def evidence_html(j: dict, files: dict, titles: dict) -> str:
    """What the verdict rests on: the later videos of the channel, or the pages found by the web search."""
    if not j["evidence"]:
        return ""
    if j["by"] == "web" or (not j["by"] and j["searched"]):
        links = " · ".join(f'<a href="{E(s["url"])}" target="_blank" rel="noopener nofollow" title="{E(s["title"])}">{E(re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", s["url"]))}</a>'
                           for s in j["sources"] if s["url"].startswith(("http://", "https://")))
        source = f'Recherche en ligne du {E(j["checked_on"])}' + (f" : {links}" if links else "")
    else:
        links = " · ".join(f'<a href="{E(files[i])}.html">{E(titles[i])}</a>' for i in j["videos"] if i in files)
        source = "D’après les vidéos suivantes de la chaîne" + (f" : {links}" if links else "")
    return f'<div class="ev">{E(j["evidence"])}<div class="small">{source}</div></div>'


def build_forecasts(agg: dict | None, out_dir: Path) -> None:
    """The "Pronostics" part: what the hosts announce, which forecasts are due, which are still ahead, and what became of them."""
    body = ["<h1>Pronostics</h1>"]
    forecasts = (agg or {}).get("forecasts") or []
    if not forecasts:
        emit(out_dir, "pronostics.html", page("Pronostics", "".join(body) + "<p>Aucun pronostic dans ce run : il a été extrait avant l’ajout "
                                              "des pronostics au schéma (étape 03), ou les étapes 05 et 06 n’ont pas tourné.</p>", "forecasts"))
        return
    kept, today = agg.get("forecast_verdicts", {}), datetime.date.today().isoformat()
    files = {v["id"]: v["file"] for v in agg["videos"]}
    titles = {v["id"]: v["title"] or v["id"] for v in agg["videos"]}
    dates = {v["id"]: v["date"] for v in agg["videos"]}
    team = {e["id"]: e["name"] for e in agg["entities"] if e["category"] == "channel_team"}
    rows = [{**f, "j": judged(f, kept, today), "who": team.get(f["speaker_entity"], "Invités")} for f in forecasts]
    members = [m for m, _ in Counter(r["who"] for r in rows if r["who"] != "Invités").most_common()] + (["Invités"] if any(r["who"] == "Invités" for r in rows) else [])
    state = lambda s: [r for r in rows if r["j"]["state"] == s]  # noqa: E731

    def item(r: dict) -> str:
        j, t = r["j"], enrich.seconds_of(r["start"]) or 0
        who = (f'<a class="sp" href="entity_{E(r["speaker_entity"])}.html">{E(r["speaker"])}</a>' if r["speaker_entity"]
               else f'<span class="sp">{E(r["speaker"] or "?")}</span>')
        about = "".join(f'<a class="chip" href="{"entity_" + E(a["id"]) + ".html" if a["kind"] == "entities" else "donnees.html#ev-" + E(a["id"])}">{E(a["name"])}</a>'
                        for a in r["about"])
        horizon = (r["horizon"] or "sans échéance") + (f' ({due_text(r["due"])})' if r["due"] else "")
        made = datetime.date.fromisoformat(day(r["date"]))
        age = (datetime.date.fromisoformat(today) - made).days
        when = "fait aujourd’hui" if age < 1 else f"fait il y a {span_text(age)}"
        later = [dates[i] for i in j["videos"] if i in dates]
        if j["state"] == "settled" and later:  # how long the forecast stayed open, by the first video reporting the outcome
            gap = (datetime.date.fromisoformat(day(min(later))) - made).days
            when += ", issue connue " + ("le jour même" if gap < 1 else f"{span_text(gap)} plus tard")
        return (f'<li data-k="{E(j["verdict"] if j["state"] == "settled" else j["state"])}" data-who="{E(r["who"])}">'
                f'<a class="t" href="https://www.youtube.com/watch?v={E(r["video"])}&t={t}s" target="_blank" rel="noopener">{E(day(r["date"]))} {E(r["start"])}</a>'
                f'{who}<span class="what">{E(r["forecast"])}</span>'
                f'<div class="small">{verdict_mark(j)} · {E(when)} · {E(COMMITMENTS[r["commitment"]])} · échéance : {E(horizon)} · '
                f'<a href="{E(r["file"])}.html#{E(r["forecast_id"])}">{E(titles.get(r["video"], r["video"]))}</a></div>'
                + evidence_html(j, files, titles)
                + (f'<div class="small q">« {E(r["quote"])} »</div>' if r["quote"] and r["quote_verbatim"] else "")
                + (f'<div class="chips" style="margin-top:4px">{about}</div>' if about else "") + "</li>")

    def who_bar(target: str, mine: list[dict]) -> str:
        present = [m for m in members if any(r["who"] == m for r in mine)]
        if len(present) < 2:
            return ""
        return (f'<p class="filter" data-for="{E(target)}" data-key="who"><button type="button" data-f="" class="on">Toute l’équipe</button>'
                + "".join(f'<button type="button" data-f="{E(m)}">{E(m)} ({sum(1 for r in mine if r["who"] == m)})</button>' for m in present) + "</p>")

    def listing(target: str, mine: list[dict], options: list[tuple[str, str]] = ()) -> str:
        if not mine:
            return '<p class="small">Aucun pour l’instant.</p>'
        keys = Counter(r["j"]["verdict"] if r["j"]["state"] == "settled" else r["j"]["state"] for r in mine)
        options = [("", f"Tout ({len(mine)})")] + [(k, f"{label} ({keys[k]})") for k, label in options if keys[k]]
        return ((filter_bar(target, options) if len(options) > 2 else "") + who_bar(target, mine)
                + f'<ul class="claims fc" id="{E(target)}">' + "".join(item(r) for r in mine) + "</ul>")

    # --- the record: among the settled forecasts meant seriously, how many held
    scored = [r for r in rows if r["j"]["verdict"] in ("confirmed", "partly", "refuted") and r["commitment"] != "ironic"]

    def record(label: str, mine: list[dict], most: int) -> str:
        n = Counter(r["j"]["verdict"] for r in mine)
        parts = [(k, n[k]) for k in ("confirmed", "partly", "refuted") if n[k]]
        bar = "".join(f'<span style="width:{100 * v / most:.1f}%;background:{VERDICTS[k][1]}" title="{E(label)} : {v} {E(VERDICTS[k][0].lower())}"></span>' for k, v in parts)
        text = " · ".join(f"{v} {VERDICTS[k][0].lower()}" for k, v in parts) or "aucun pronostic tranché"
        return (f'<div class="frow"><span><b>{E(label)}</b></span><span class="bar mood">{bar}</span>'
                f'<span class="hval">{E(text)}' + (f" sur {len(mine)}" if mine else "") + "</span></div>")

    def records(groups: list[tuple[str, list[dict]]]) -> str:
        most = max([len(g) for _, g in groups] + [1])
        return '<div class="chart">' + "".join(record(label, g, most) for label, g in groups) + "</div>"
    legend = ('<p class="legend">' + "".join(f'<span><i style="background:{VERDICTS[k][1]}"></i>{E(VERDICTS[k][0].lower())}</span>' for k in ("confirmed", "partly", "refuted")) + "</p>")
    settled, overdue, ahead, undated = state("settled"), state("overdue"), state("ahead"), state("undated")
    by_web = sum(1 for r in settled if r["j"]["by"] == "web")
    body.append(f'<p>Ce que les animateurs annoncent pour la suite, et ce qu’il en est advenu : {len(rows)} pronostics relevés dans '
                f'{len({r["video"] for r in rows})} vidéos. Situation au {E(due_text(today))}.</p>')
    tiles = [(len(rows), "pronostics relevés"), (len(settled), f"tranchés, dont {by_web} par une recherche en ligne"),
             (len(overdue), "échus sans verdict"), (len(ahead), "à venir"), (len(undated), "sans échéance")]
    body.append('<div class="grid">' + "".join(f'<div class="tile"><b>{E(str(n))}</b>{E(label)}</div>' for n, label in tiles) + "</div>")
    score = (f'<h3>Par membre</h3><p class="intro">Les {len(scored)} pronostics tranchés par les faits, sans les pronostics ironiques ni les '
             'pronostics conditionnels dont la condition ne s’est pas réalisée. La longueur de la barre suit leur nombre.</p>' + legend
             + records([("Toute l’équipe", scored)] + [(m, [r for r in scored if r["who"] == m]) for m in members])
             + '<h3>Selon le degré d’engagement</h3><p class="intro">Un pronostic « affirmé » est donné comme certain, « prudent » comme probable ou '
             'possible, « conditionnel » sous une condition énoncée.</p>'
             + records([(COMMITMENTS[k].capitalize(), [r for r in scored if r["commitment"] == k]) for k in ("firm", "hedged", "conditional")])
             + '<p class="small">Les verdicts sont donnés par un modèle, à partir des vidéos suivantes de la chaîne puis d’une recherche en ligne ; '
             'aucun n’a été vérifié à la main. Chaque pronostic affiche le fait retenu et ses sources, pour pouvoir en juger. Un bilan sur peu de '
             'pronostics tranchés ne dit pas grand-chose : la plupart portent sur des échéances encore à venir.</p>')

    def by_due(mine: list[dict]) -> str:
        if not mine:
            return '<p class="small">Aucun pour l’instant.</p>'
        groups: dict[str, list[dict]] = {}
        for r in sorted(mine, key=lambda r: (r["due"] == "", r["due"][:7], r["date"], r["start"])):
            groups.setdefault(r["due"][:7], []).append(r)
        return (who_bar("fc-ahead", mine) + '<div id="fc-ahead">'
                + "".join(f'<div class="grp"><h3>{E(due_text(k).capitalize() if k else "Date inconnue")} ({len(g)})</h3>'
                          f'<ul class="claims fc">{"".join(item(r) for r in g)}</ul></div>' for k, g in groups.items()) + "</div>")
    newest = lambda mine: sorted(mine, key=lambda r: (r["date"], r["start"]), reverse=True)  # noqa: E731
    chapters = [
        ("tab-record", "Bilan", "Parmi les pronostics que les faits ont tranchés, combien se sont réalisés.", score),
        ("tab-due", f"Échus ({len(settled) + len(overdue)})", "Les pronostics dont l’issue est connue, et ceux dont l’échéance est passée sans "
         "qu’un verdict ait pu être établi. Du plus récent au plus ancien. Sous chaque pronostic : le fait retenu, et d’où il vient.",
         listing("fc-due", newest(settled + overdue), [(k, VERDICTS[k][0]) for k in SETTLED] + [("overdue", STATES["overdue"])])),
        ("tab-ahead", f"À venir ({len(ahead)})", "Les pronostics dont l’échéance n’est pas encore atteinte, rangés par échéance, de la plus "
         "proche à la plus lointaine. La date est celle que le modèle a pu donner à l’échéance.", by_due(ahead)),
        ("tab-undated", f"Sans échéance ({len(undated)})", "Les pronostics sans date d’échéance, que rien ne tranche pour l’instant.",
         listing("fc-undated", newest(undated))),
    ]
    emit(out_dir, "pronostics.html", page("Pronostics", "".join(body) + tabbed(chapters), "forecasts"))


DEPTHS = {"brief": ("en bref", 0.35), "developed": ("développée", 0.65), "extended": ("approfondie", 1.0)}
DEPTH_RANK = {"none": 0, "brief": 1, "developed": 2, "extended": 3}


def depth_of(x: dict) -> str:
    """The depth of an explanation; extractions made before the field existed only know that the video explains the concept."""
    return x.get("explanation") or ("brief" if x.get("definition_source") == "video" else "none")


def lasting(seconds: float) -> str:
    return "" if not seconds else (f"{seconds / 60:.0f} min" if seconds >= 90 else f"{max(seconds, 1):.0f} s")


def best_explanation(c: dict) -> dict | None:
    """The video explanation to read first: the deepest, then the longest, then the earliest."""
    told = [x for x in c["explanations"] if x["definition_source"] == "video" and x["definition"]]
    return min(told, key=lambda x: (-DEPTH_RANK[depth_of(x)], -(x.get("explanation_seconds") or 0), x["date_of_video"])) if told else None


def depth_dot(depth: str) -> str:
    """The mark of an explanation of that depth; nothing when the concept is not explained."""
    return (f'<i class="dot" style="background:var(--s1);opacity:{DEPTHS[depth][1]}" title="explication {E(DEPTHS[depth][0])}"></i>'
            if depth in DEPTHS else "")


def best_depth(c: dict) -> str:
    """The deepest explanation a video gives of the concept: none, brief, developed or extended."""
    best = best_explanation(c)
    return depth_of(best) if best else "none"


DEPTH_LEGEND = ('<p class="legend">Meilleure explication donnée par une vidéo : '
                + "".join(f'<span><i style="background:var(--s1);opacity:{o}"></i>{E(label)}</span>' for label, o in reversed(list(DEPTHS.values())))
                + '<span>sans point : jamais expliqué</span></p>')


def concept_definition(c: dict) -> tuple[str, str]:
    """The best definition known for a concept and where it comes from: video, general_knowledge or none."""
    best = best_explanation(c)
    if best:
        return best["definition"], "video"
    defs = sorted((x for x in c["explanations"] if x["definition"]), key=lambda x: x["date_of_video"])
    return (defs[0]["definition"], defs[0]["definition_source"]) if defs else ("", "none")


NEAR_FROM = 0.86  # similarity from which a concept or a video is shown as near another on its page
VIDEO_NEAR: dict[str, list[dict]] = {}  # video id -> its nearest videos (entries of the aggregate), filled by main
MAP_COLOURS = {"economie_politique": "var(--s1)", "classes_sociales": "var(--s2)", "strategie_electorale": "var(--s3)",
               "courants_politiques": "var(--s4)", "etat_institutions": "var(--s5)", "medias_discours": "var(--s6)",
               "international": "var(--s7)", "luttes_organisation": "var(--s8)", "vie_de_la_chaine": "var(--text)", "autre": "var(--s0)"}
MAP_JS = """<script>
// Maps of points (.simmap): data rows are [link, name, x, y, radius, {filter: value}, {colouring: key}, line under the name, text],
// most important first. data-colours gives {colouring: {key: [label, colour]}}; buttons in [data-set] filter (a number means
// "at least") or, for data-set="colour", choose the colouring.
[].forEach.call(document.querySelectorAll('.simmap'), function (box) {
  var P = JSON.parse(box.querySelector('script[type="application/json"]').textContent);
  var C = JSON.parse(box.dataset.colours), W = 1000, H = 620, NS = 'http://www.w3.org/2000/svg';
  var svg = box.querySelector('svg'), world = svg.querySelector('.pts'), labs = svg.querySelector('.labs'), tip = box.querySelector('.maptip');
  var frame = box.querySelector('.mapbox'), legend = box.querySelector('.maplegend');
  var most = +box.dataset.names || 70, long = +box.dataset.long || 44;
  var k = 1, tx = 0, ty = 0, want = {}, paint = Object.keys(C)[0], found = null, due = false;
  [].forEach.call(box.querySelectorAll('[data-set] button.on'), function (b) {
    if (b.parentNode.dataset.set === 'colour') paint = b.dataset.v; else want[b.parentNode.dataset.set] = b.dataset.v;
  });
  var plain = function (t) { return t.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, ''); };
  var dots = P.map(function (p, i) {
    var c = document.createElementNS(NS, 'circle');
    c.setAttribute('cx', p[2]); c.setAttribute('cy', p[3]); c.dataset.i = i;
    world.insertBefore(c, world.firstChild);  // the first rows on top
    return c;
  });
  function shown(i) {
    for (var f in want) {
      var v = want[f], has = P[i][5][f];
      if (v !== '' && (typeof has === 'number' ? has < +v : has !== v)) return false;
    }
    return true;
  }
  function colours() {
    dots.forEach(function (c, i) { c.style.fill = (C[paint][P[i][6][paint]] || ['', 'var(--s0)'])[1]; });
    if (legend) {
      legend.textContent = '';
      Object.keys(C[paint]).forEach(function (key) {
        var s = document.createElement('span'), d = document.createElement('i');
        d.style.background = C[paint][key][1]; s.appendChild(d); s.appendChild(document.createTextNode(C[paint][key][0])); legend.appendChild(s);
      });
    }
  }
  function draw() {
    due = false;
    world.setAttribute('transform', 'translate(' + tx + ',' + ty + ') scale(' + k + ')');
    var grow = Math.pow(k, 0.35), boxes = [], names = [], out = '', count = 0;
    for (var i = 0; i < P.length; i++) {
      var on = shown(i);
      dots[i].style.display = on ? '' : 'none';
      if (!on) continue;
      dots[i].setAttribute('r', P[i][4] * grow / k);
      dots[i].style.opacity = !found || found[i] ? '' : 0.12;
    }
    for (var pass = 0; pass < 2 && count < most; pass++) {  // names: those searched for first, then the first rows, where there is room
      if (pass === 0 && !found) continue;
      for (var j = 0; j < P.length && count < most; j++) {
        if (!shown(j) || (found && (pass === 0) !== !!found[j])) continue;
        var name = P[j][1].length > long ? P[j][1].slice(0, long - 2) + '…' : P[j][1];
        var x = P[j][2] * k + tx, y = P[j][3] * k + ty, r = P[j][4] * grow, w = 6.4 * name.length + 4;
        if (x < 0 || x > W || y < 8 || y > H - 4) continue;
        var left = x + r + 3 + w > W, b = left ? [x - r - 3 - w, y - 8, x - r - 3, y + 8] : [x + r + 3, y - 8, x + r + 3 + w, y + 8];
        if (b[0] < 0 || boxes.some(function (o) { return b[0] < o[2] && o[0] < b[2] && b[1] < o[3] && o[1] < b[3]; })) continue;
        boxes.push(b); boxes.push([x - r, y - r, x + r, y + r]); names.push(name); count++;
        out += '<text x="' + (left ? b[2] : b[0]).toFixed(1) + '" y="' + (y + 4).toFixed(1) + '"' + (left ? ' text-anchor="end"' : '')
             + (found && !found[j] ? ' opacity=".45"' : '') + '></text>';
      }
    }
    labs.innerHTML = out;
    [].forEach.call(labs.children, function (t, n) { t.textContent = names[n]; });
  }
  function ask() { if (!due) { due = true; requestAnimationFrame(draw); } }
  function point(e) { var r = svg.getBoundingClientRect(); return [(e.clientX - r.left) * W / r.width, (e.clientY - r.top) * W / r.width]; }
  function hold() { tx = Math.min(W * 0.6, Math.max(W * 0.4 - W * k, tx)); ty = Math.min(H * 0.6, Math.max(H * 0.4 - H * k, ty)); }
  function zoom(f, at) {
    var to = Math.max(1, Math.min(40, k * f)); f = to / k;
    tx = at[0] - (at[0] - tx) * f; ty = at[1] - (at[1] - ty) * f; k = to; hold(); ask();
  }
  function fit(list) {
    var xs = list.map(function (i) { return P[i][2]; }), ys = list.map(function (i) { return P[i][3]; });
    var x0 = Math.min.apply(0, xs), x1 = Math.max.apply(0, xs), y0 = Math.min.apply(0, ys), y1 = Math.max.apply(0, ys);
    k = Math.max(1, Math.min(12, 0.7 * Math.min(W / Math.max(x1 - x0, 1), H / Math.max(y1 - y0, 1))));
    tx = W / 2 - (x0 + x1) / 2 * k; ty = H / 2 - (y0 + y1) / 2 * k; hold();
  }
  function search() {
    var q = plain(box.querySelector('input').value.trim()), list = [];
    found = null;
    if (q) { found = {}; P.forEach(function (p, i) { if (shown(i) && plain(p[1]).indexOf(q) >= 0) { found[i] = 1; list.push(i); } }); }
    box.querySelector('.mapcount').textContent = q ? list.length + ' trouvé(s)' + (list.length ? '' : ' parmi les points affichés') : '';
    return list;
  }
  svg.addEventListener('wheel', function (e) { e.preventDefault(); zoom(e.deltaY < 0 ? 1.25 : 0.8, point(e)); }, { passive: false });
  var grip = null, moved = 0;
  svg.addEventListener('pointerdown', function (e) { grip = [e.clientX, e.clientY]; moved = 0; });
  window.addEventListener('pointerup', function () { grip = null; svg.classList.remove('drag'); });
  svg.addEventListener('pointermove', function (e) {
    if (grip) {
      var f = W / svg.getBoundingClientRect().width;
      tx += (e.clientX - grip[0]) * f; ty += (e.clientY - grip[1]) * f; moved += Math.abs(e.clientX - grip[0]) + Math.abs(e.clientY - grip[1]);
      grip = [e.clientX, e.clientY]; hold(); svg.classList.add('drag'); tip.hidden = true; ask(); return;
    }
    var i = e.target.dataset && e.target.dataset.i;
    if (i === undefined) { tip.hidden = true; return; }
    var p = P[i], r2 = frame.getBoundingClientRect();
    tip.innerHTML = '<b></b><span></span><p></p>';
    tip.children[0].textContent = p[1]; tip.children[1].textContent = p[7]; tip.children[2].textContent = p[8];
    tip.hidden = false;
    var x = e.clientX - r2.left + 14, y = e.clientY - r2.top + 14;
    tip.style.left = Math.max(4, Math.min(x, r2.width - tip.offsetWidth - 4)) + 'px';
    tip.style.top = Math.max(4, y + tip.offsetHeight > r2.height ? y - tip.offsetHeight - 24 : y) + 'px';
  });
  svg.addEventListener('pointerleave', function () { tip.hidden = true; });
  svg.addEventListener('click', function (e) {
    var i = e.target.dataset && e.target.dataset.i;
    if (i !== undefined && moved < 5) location.href = P[i][0];
  });
  [].forEach.call(box.querySelectorAll('button[data-z]'), function (b) {
    b.addEventListener('click', function () {
      if (b.dataset.z === '0') { k = 1; tx = ty = 0; ask(); } else zoom(+b.dataset.z, [W / 2, H / 2]);
    });
  });
  [].forEach.call(box.querySelectorAll('[data-set] button'), function (b) {
    b.addEventListener('click', function () {
      [].forEach.call(b.parentNode.children, function (o) { if (o.tagName === 'BUTTON') o.classList.toggle('on', o === b); });
      if (b.parentNode.dataset.set === 'colour') { paint = b.dataset.v; colours(); } else { want[b.parentNode.dataset.set] = b.dataset.v; search(); }
      ask();
    });
  });
  box.querySelector('input').addEventListener('input', function () {
    var list = search();
    if (list.length && list.length <= 60) fit(list);
    ask();
  });
  colours(); draw();
});
</script>"""


def sim_map(rows: list, colours: dict, controls: str, search: str, label: str, note: str, names: int = 70, long: int = 44) -> str:
    """A zoomable map of points. rows: (link, name, x, y, radius, filters, colour keys, line, text) with x and y as computed
    by the embedding scripts, most important first; colours: {colouring: {key: (label, colour)}}; controls: the filter lines."""
    xs, ys = [r[2] for r in rows], [r[3] for r in rows]
    W, H, pad = 1000, 620, 24
    scale = min((W - 2 * pad) / max(max(xs) - min(xs), 1), (H - 2 * pad) / max(max(ys) - min(ys), 1))
    left, top = (W - (max(xs) - min(xs)) * scale) / 2, (H - (max(ys) - min(ys)) * scale) / 2
    rows = [[r[0], r[1], round(left + (r[2] - min(xs)) * scale, 1), round(top + (r[3] - min(ys)) * scale, 1), *r[4:]] for r in rows]
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return (f'<div class="simmap" data-names="{names}" data-long="{long}" data-colours="{E(json.dumps(colours, ensure_ascii=False))}">'
            f'<p style="margin:0 0 8px"><input class="mapsearch" type="search" placeholder="{E(search)}" aria-label="{E(search)}"> '
            f'<span class="small mapcount"></span></p>{controls}<p class="legend maplegend" style="margin-bottom:8px"></p>'
            f'<div class="mapbox"><svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(label)}">'
            '<g class="pts"></g><g class="labs"></g></svg><div class="maptip" hidden></div>'
            '<span class="mapzoom"><button type="button" data-z="1.6" aria-label="Zoomer">+</button>'
            '<button type="button" data-z="0.625" aria-label="Dézoomer">−</button>'
            '<button type="button" data-z="0" aria-label="Revenir à la vue d’ensemble">⟲</button></span></div>'
            f'<p class="small">Molette ou boutons pour zoomer, glisser pour se déplacer ; d’autres noms apparaissent en zoomant. {note}</p>'
            f'<script type="application/json">{data}</script></div>' + MAP_JS)


def shorten(text: str, most: int = 220) -> str:
    return text if len(text) <= most else text[:most - 3].rsplit(" ", 1)[0] + "…"


def buttons(field: str, options: list[tuple[str, str]], label: str = "") -> str:
    """A line of exclusive buttons for a map; the first is on."""
    return (f'<p class="filter" data-set="{E(field)}" style="margin-bottom:6px">' + (f'<span class="small" style="margin-right:8px">{E(label)}</span>' if label else "")
            + "".join(f'<button type="button" data-v="{E(v)}"{" class=\"on\"" if n == 0 else ""}>{E(text)}</button>' for n, (v, text) in enumerate(options)) + "</p>")


def concept_map(concepts: list[dict]) -> str:
    """The concepts as points on a plane, near when they are near in meaning (positions computed by embed_concepts.py)."""
    spots = sorted((c for c in concepts if c.get("xy")), key=lambda c: (-c["videos_count"], c["name"]))
    if not spots:
        return ('<p class="small">La carte n’a pas été calculée pour cette extraction '
                '(<code>05_canonical_names/embed_concepts.py</code>, puis <code>06_cross_video/aggregate.py</code>).</p>')
    rows = [(f'concept/{c["id"]}.html', c["name"], c["xy"][0], c["xy"][1], round(min(11, 2.2 + math.sqrt(c["videos_count"]) * 1.05), 1),
             {"least": c["videos_count"], "theme": c["theme"]}, {"theme": c["theme"]},
             f'{c["videos_count"]} vidéo{"s" if c["videos_count"] > 1 else ""} · {THEMES[c["theme"]][0]}',
             shorten(concept_definition(c)[0]) or "Pas de définition connue.") for c in spots]
    used = [k for k in THEMES if any(c["theme"] == k for c in spots)]
    at_least = lambda n: sum(1 for c in spots if c["videos_count"] >= n)
    controls = (buttons("least", [("2", f"Dans 2 vidéos ou plus ({at_least(2)})"), ("5", f"Dans 5 vidéos ou plus ({at_least(5)})"), ("1", f"Tous ({len(spots)})")])
                + buttons("theme", [("", "Tous les thèmes")] + [(k, THEMES[k][0]) for k in used]))
    return sim_map(rows, {"theme": {k: (THEMES[k][0], MAP_COLOURS[k]) for k in used}}, controls, "Chercher un concept sur la carte…",
                   "Carte des concepts, placés selon leur sens",
                   "Survoler un point donne sa définition, cliquer mène à la page du concept. La taille d’un point suit le nombre de vidéos.")


def build_concepts(agg: dict | None, out_dir: Path) -> None:
    """The "Concepts" part: the language of the channel, to explore and to learn."""
    body = ["<h1>Concepts</h1>"]
    if not agg:
        emit(out_dir, "concepts.html", page("Concepts", "".join(body) + "<p>Non construit : lancer d’abord les étapes 05 et 06.</p>",
                                                   "concepts"), encoding="utf-8")
        return
    concepts = agg["concepts"]
    files = {v["id"]: v["file"] for v in agg["videos"]}
    titles = {v["id"]: v["title"] or v["id"] for v in agg["videos"]}
    videos = sorted(agg["videos"], key=lambda v: v["date"])
    # families of words (step 06): concepts kept apart but named with the same word
    by_id = {c["id"]: c for c in concepts}
    word_families = agg.get("concept_families") or []
    families_of = {}  # concept id -> its families, the smallest (most specific) first
    for fam in sorted(word_families, key=lambda f: len(f["concepts"])):
        for i in fam["concepts"]:
            families_of.setdefault(i, []).append(fam)
    shown = [f for f in word_families if len(f["concepts"]) >= 3]
    family_tab = ('<p><input class="search" type="search" data-for="families" placeholder="Chercher un mot…" aria-label="Chercher un mot"></p>'
                  '<div id="families">' + "".join(
                      f'<div class="card" id="fam-{E(f["id"])}" data-name="{E(f["id"] + " " + f["word"])}" style="margin-bottom:10px">'
                      f'<h3 style="margin:0 0 6px">{E(f["word"])} <span class="small">· {len(f["concepts"])} concepts</span></h3><div class="chips" style="margin:0">'
                      + "".join(f'<a class="chip" href="concept_{E(i)}.html">{E(by_id[i]["name"])} · {by_id[i]["videos_count"]}</a>' for i in f["concepts"] if i in by_id)
                      + "</div></div>" for f in shown) + "</div>")
    source_label = {"video": "expliqué par la chaîne", "general_knowledge": "définition générale, donnée par le modèle", "none": "pas de définition"}
    link = lambda c, extra="": f'<a class="chip" href="concept_{E(c["id"])}.html">{depth_dot(best_depth(c))}{E(c["name"])}{extra}</a>'
    explained = sum(1 for c in concepts if concept_definition(c)[1] == "video")
    body.append(f'<p>Le langage de la chaîne : {len(concepts)} concepts, notions et expressions relevés dans {len(videos)} vidéos, dont {explained} '
                'que la chaîne explique elle-même. Chaque nom mène à la page du concept : sa définition, ses usages et ce qui en est dit.</p>')

    # --- 1. most used
    used = sorted(concepts, key=lambda c: (-c["videos_count"], -len(c["claims_about"]), c["name"]))[:30]
    most = max([c["videos_count"] for c in used] + [1])
    top = '<div class="chart">'
    for c in used:
        definition, source = concept_definition(c)
        top += (f'<div class="hrow ent"><a class="dvn" href="concept_{E(c["id"])}.html" title="{E(c["name"])}">{depth_dot(best_depth(c))}{E(c["name"])}</a><span class="htrack"><span class="hbar" '
                f'style="width:{100 * c["videos_count"] / most:.1f}%;background:var(--s1)" title="{E(c["name"])} : {c["videos_count"]} vidéos, {len(c["claims_about"])} affirmations"></span></span>'
                f'<span class="hval"><b>{c["videos_count"]}</b> vidéos · {len(c["claims_about"])} affirm.</span></div>'
                f'<p class="gloss">{E(definition) if definition else "Pas de définition connue : expression propre à la chaîne, non expliquée dans l’échantillon."}'
                f' <span class="small">({source_label[source]})</span></p>')
    top += "</div>"

    # --- videos that teach: those that spend the most time explaining concepts
    lessons = {}
    for c in concepts:
        for x in c["explanations"]:
            if x["definition_source"] == "video" and x["definition"]:
                lessons.setdefault(x["video"], []).append((c, x))
    video_of = {v["id"]: v for v in agg["videos"]}

    def taught_seconds(items: list) -> float:
        """Time spent on developed or extended explanations, counted once where two of them overlap."""
        spans = sorted((enrich.seconds_of(x["start"]) or 0, (enrich.seconds_of(x["start"]) or 0) + (x.get("explanation_seconds") or 0))
                       for _, x in items if DEPTH_RANK[depth_of(x)] >= 2)
        total, reached = 0.0, 0.0
        for first, last in spans:
            total += max(0.0, last - max(first, reached))
            reached = max(reached, last)
        return total
    count = lambda items, d: sum(1 for _, x in items if depth_of(x) == d)
    graded = any(x.get("explanation_seconds") for items in lessons.values() for _, x in items)  # false for runs before the field
    ranked_videos = sorted(lessons.items(), key=lambda kv: (-taught_seconds(kv[1]), -count(kv[1], "extended"), -count(kv[1], "developed"), -len(kv[1])))
    most_lessons = max([len(v) for v in lessons.values()] + [1])
    shade = lambda d: f"background:var(--s1);opacity:{DEPTHS[d][1]}"
    deep = ['<p class="legend">' + "".join(f'<span><i style="{shade(d)}"></i>explication {E(DEPTHS[d][0])}</span>' for d in ("extended", "developed", "brief")) + "</p>"]
    # over time: per month, the share of the videos' running time spent on developed or extended explanations
    lengths = agg.get("durations", {})
    per_month = {}
    for v in agg["videos"]:
        if graded and lengths.get(v["file"]):
            m = per_month.setdefault(v["date"][:6], [0, 0.0, 0.0])
            m[0] += 1
            m[1] += taught_seconds(lessons.get(v["id"], []))
            m[2] += lengths[v["file"]]
    apart = lambda a, b: (int(b[:4]) - int(a[:4])) * 12 + int(b[4:]) - int(a[4:])
    known = sorted(per_month)
    early = 0  # videos long before the rest (more than six empty months) would flatten the chart: left out, and said
    for a, b in zip(known, known[1:]):
        if apart(a, b) > 6 and sum(per_month[k][0] for k in known if k <= a) <= 5:
            early = sum(per_month[k][0] for k in known if k <= a)
            for k in [k for k in known if k <= a]:
                del per_month[k]
    percent = lambda s: f"{s * 100:.1f}".replace(".", ",") + " %"
    if len(per_month) >= 3:
        first, last = min(per_month), max(per_month)
        keys = []
        y, mo = int(first[:4]), int(first[4:])
        while f"{y}{mo:02d}" <= last:  # months without a video keep their place, empty
            keys.append(f"{y}{mo:02d}")
            y, mo = (y, mo + 1) if mo < 12 else (y + 1, 1)
        share = {k: per_month[k][1] / per_month[k][2] for k in per_month}
        ceiling = max(0.05, math.ceil(max(share.values()) * 20) / 20)
        W, H, L, R, T, B = 1000, 220, 44, 8, 12, 34
        step = (W - L - R) / len(keys)
        wide = max(2.0, min(22.0, step - 2))
        py = lambda s: H - B - s / ceiling * (H - T - B)
        svg = [f'<svg class="plot" viewBox="0 0 {W} {H}" role="img" aria-label="Part du temps des vidéos passée en explications, mois par mois">']
        ticks = [ceiling * i / 4 for i in range(5)] if round(ceiling * 100) % 4 == 0 else [ceiling * i / 5 for i in range(6)]
        for t in ticks:
            svg.append(f'<line class="{"axis" if not t else "grid"}" x1="{L}" x2="{W - R}" y1="{py(t):.1f}" y2="{py(t):.1f}"/>'
                       f'<text class="tick" x="{L - 8}" y="{py(t) + 4:.1f}" text-anchor="end">{t * 100:.0f} %</text>')
        for i, k in enumerate(keys):
            x = L + step * i + (step - wide) / 2
            if k[4:] == "01" or i == 0:
                svg.append(f'<text class="tick" x="{L + step * i:.1f}" y="{H - 4}">{k[:4]}</text>')
            if k[4:] == "01" and i:
                svg.append(f'<line class="grid" x1="{L + step * i:.1f}" x2="{L + step * i:.1f}" y1="{H - B}" y2="{H - B + 18}"/>')
            if k[4:] in ("04", "07", "10") and step * 3 > 40:
                svg.append(f'<text class="tick" x="{L + step * (i + .5):.1f}" y="{H - B + 15}" text-anchor="middle" style="font-size:11px">{MONTHS[int(k[4:]) - 1]}</text>')
            if k not in per_month:
                continue
            n, taught, whole = per_month[k]
            tip = (f"{MONTHS[int(k[4:]) - 1]} {k[:4]} : {percent(share[k])} du temps en explications développées ou approfondies "
                   f"({clock(taught)} sur {clock(whole)}, {n} vidéo(s))")
            h = max(1.0, H - B - py(share[k]))
            r = min(4.0, wide / 2, h)
            svg.append(f'<path d="M{x:.1f},{H - B} v{-(h - r):.1f} q0,{-r:.1f} {r:.1f},{-r:.1f} h{wide - 2 * r:.1f} q{r:.1f},0 {r:.1f},{r:.1f} v{h - r:.1f} z" '
                       f'style="fill:var(--s1)"><title>{E(tip)}</title></path>'
                       f'<rect x="{L + step * i:.1f}" y="{T}" width="{step:.1f}" height="{H - T - B}" fill="transparent"><title>{E(tip)}</title></rect>')
        svg.append("</svg>")
        whole_time = sum(m[2] for m in per_month.values())
        deep.insert(0, '<h3 style="margin:4px 0 2px">Au fil du temps</h3><p class="small" style="margin:0">Part du temps des vidéos de chaque mois passée en explications '
                    f'développées ou approfondies. Sur l’ensemble : {percent(sum(m[1] for m in per_month.values()) / whole_time)} de {clock(whole_time)} '
                    f'dans {sum(m[0] for m in per_month.values())} vidéos. Un mois sans barre n’a pas de vidéo analysée ; survoler une barre donne le détail.'
                    + ((" Une vidéo bien plus ancienne ne figure pas sur le graphique." if early == 1 else f" {early} vidéos bien plus anciennes ne figurent pas sur le graphique.") if early else "") + '</p>'
                    + "".join(svg) + '<h3 style="margin:14px 0 2px">Les vidéos qui expliquent le plus</h3>')
    for vid, items in ranked_videos[:40]:
        v = video_of[vid]
        items = sorted(items, key=lambda cx: (-DEPTH_RANK[depth_of(cx[1])], cx[1]["start"]))
        chips = "".join(
            f'<a class="chip" href="concept_{E(c["id"])}.html" title="{E(x["definition"])}"><i class="dot" style="{shade(depth_of(x))}"></i>{E(c["name"])} · {E(x["start"])}'
            + (f' · {lasting(x.get("explanation_seconds") or 0)}' if DEPTH_RANK[depth_of(x)] >= 2 and x.get("explanation_seconds") else "") + "</a>" for c, x in items)
        seconds = taught_seconds(items)
        whole = agg.get("durations", {}).get(v["file"])
        part = f' · {seconds / whole:.0%} d’une vidéo de {clock(whole)}' if graded and whole else ""
        deep.append(f'<div class="card" style="margin:10px 0"><div class="hrow vid own" style="padding:0 0 8px;grid-template-columns:1fr 260px 150px">'
                    f'<a class="dvn" style="font-size:14px;font-weight:600" href="{E(v["file"])}.html#concepts" title="{E(v["title"] or vid)}">{E(day(v["date"]))} · {E(v["title"] or vid)}</a>'
                    f'<span class="htrack"><span class="bar mood" style="margin:0;width:{100 * len(items) / most_lessons:.1f}%">'
                    + "".join(f'<span style="flex:{count(items, d)};{shade(d)}" title="{count(items, d)} explication(s) {E(DEPTHS[d][0])}"></span>'
                              for d in ("extended", "developed", "brief") if count(items, d))
                    + '</span></span><span class="hval">' + (f'<b>{clock(seconds)}</b> d’explications' if graded else f'<b>{len(items)}</b> expliqués') + '</span></div>'
                    f'<p class="small" style="margin:0 0 6px">{len(items)} concept(s) expliqué(s) : {count(items, "extended")} en profondeur, '
                    f'{count(items, "developed")} développé(s), {count(items, "brief")} en bref{part}</p><div class="chips" style="margin:0">{chips}</div></div>')
    if len(lessons) > 40:
        deep.append(f'<p class="small">{len(lessons)} vidéos sur {len(videos)} expliquent au moins un concept ; les quarante premières sont montrées.</p>')

    # --- 2 and 3. by theme, by nature
    def families(field: str, names: dict) -> str:
        out = [DEPTH_LEGEND]
        groups = sorted(names, key=lambda k: (k == "autre", -sum(1 for c in concepts if c[field] == k)))
        biggest = max([sum(1 for c in concepts if c[field] == k) for k in names] + [1])
        out.append('<div class="chart">' + "".join(
            f'<div class="hrow ent"><a class="dvn" href="#{field}-{k}">{E(names[k][0])}</a><span class="htrack"><span class="hbar" '
            f'style="width:{100 * sum(1 for c in concepts if c[field] == k) / biggest:.1f}%;background:var(--s1)"></span></span>'
            f'<span class="hval"><b>{sum(1 for c in concepts if c[field] == k)}</b> concepts · '
            f'{len({x["video"] for c in concepts if c[field] == k for x in c["explanations"]})} vidéos</span></div>'
            for k in groups if any(c[field] == k for c in concepts)) + "</div>")
        for k in groups:
            members = sorted((c for c in concepts if c[field] == k), key=lambda c: (-c["videos_count"], c["name"]))
            if members:
                out.append(f'<div class="card" id="{field}-{k}"><h3>{E(names[k][0])}</h3><p class="meta" style="margin:2px 0 8px">{E(names[k][1])} '
                           f'{sum(1 for c in members if DEPTH_RANK[best_depth(c)] >= 2)} des {len(members)} concepts ont une explication développée ou approfondie.</p>'
                           '<div class="chips" style="margin:0">'
                           + "".join(link(c, f" ×{c['videos_count']}" if c["videos_count"] > 1 else "") for c in members) + "</div></div>")
        return "".join(out)

    # --- 4. when
    months = {}
    for v in videos:
        months[v["date"][:6]] = months.get(v["date"][:6], 0) + 1
    rows = []
    for c in [c for c in used if c["videos_count"] > 1][:25]:
        cells = {}
        for m in months:
            mine = {x["video"]: x for x in c["explanations"] if x["date_of_video"][:6] == m}
            cells[m] = (len(mine), len(mine), any(x["definition_source"] == "video" for x in mine.values()))
        first = min(x["date_of_video"] for x in c["explanations"])
        rows.append((f'<a class="dvn" href="concept_{E(c["id"])}.html" title="{E(c["name"])}">{E(c["name"])}</a>', cells,
                     f'<b>{c["videos_count"]}</b> vidéos · dès {MONTHS[int(first[4:6]) - 1]} {first[2:4]}'))
    grid = [month_grid(months, rows, "vidéo(s) qui l’utilisent"),
            '<p class="legend"><span><i style="background:none;outline:2px solid var(--text)"></i>au moins une vidéo du mois explique le concept</span></p>'
            '<p class="small">Le nombre est celui des vidéos du mois qui utilisent le concept ; la couleur le rapporte au nombre de vidéos '
            'du mois. Seuls les mois qui ont des vidéos analysées sont montrés. Les vidéos elles-mêmes sont listées dans la page du concept.</p>']

    # --- 5. linked to what
    linked = []
    for c in sorted(concepts, key=lambda c: -len(c["claims_about"]))[:25]:
        near = {}
        for r in c["claims_about"]:
            for a in r["about"]:
                if a["id"] != c["id"]:
                    key = (a["kind"], a["id"], a["name"])
                    near[key] = near.get(key, 0) + 1
        ranked = sorted(near.items(), key=lambda kv: -kv[1])
        ents = "".join(f'<a class="chip" href="entity_{E(i)}.html">{E(n)} ×{k}</a>' for (kind, i, n), k in [x for x in ranked if x[0][0] == "entities"][:6])
        cons = "".join(f'<a class="chip" href="concept_{E(i)}.html">{E(n)} ×{k}</a>' for (kind, i, n), k in [x for x in ranked if x[0][0] == "concepts"][:5])
        if ents or cons:
            linked.append(f'<tr><td><a href="concept_{E(c["id"])}.html">{E(c["name"])}</a><div class="small">{len(c["claims_about"])} affirmations</div></td>'
                          f'<td>{ents or "—"}</td><td>{cons or "—"}</td></tr>')
    links = ('<table><tr><th>Concept</th><th>Personnes et organisations associées</th><th>Concepts associés</th></tr>' + "".join(linked) + "</table>")

    # --- one page per concept: every definition, the usage in each video, the claims
    def concept_page(c: dict) -> None:
        definition, source = concept_definition(c)
        head = [f'<h1>{E(c["name"])}</h1><p class="meta">{E(THEMES[c["theme"]][0])} · {E(NATURES[c["nature"]][0])} · dans {c["videos_count"]} vidéo(s) · '
                f'{len(c["claims_about"])} affirmation(s) · <a href="concepts.html#{E(c["id"])}">dans le lexique</a></p>']
        others = [v["name"] for v in c["variants"] if v["name"] != c["name"]]
        if others:
            head.append(f'<p class="meta">Aussi écrit : {E(", ".join(others))}</p>')
        for fam in families_of.get(c["id"], [])[:3]:
            kin = [by_id[i] for i in fam["concepts"] if i != c["id"] and i in by_id]
            more = f' <a href="concepts.html#fam-{E(fam["id"])}">et {len(kin) - 10} autres</a>' if len(kin) > 10 and len(fam["concepts"]) >= 3 else ""
            head.append(f'<p class="meta" style="margin:4px 0">De la même famille (« {E(fam["word"])} ») : </p><div class="chips" style="margin:0 0 6px">'
                        + "".join(f'<a class="chip" href="concept_{E(k["id"])}.html">{E(k["name"])} · {k["videos_count"]}</a>' for k in kin[:10]) + more + "</div>")
        close = [(by_id[i], s) for i, s in c.get("near") or [] if i in by_id and s >= NEAR_FROM][:8]
        if close:
            head.append('<p class="meta" style="margin:4px 0" title="D’après le nom et la définition, comparés par un modèle de langue. '
                        'Proche ne veut pas dire identique.">Proches par le sens : </p><div class="chips" style="margin:0 0 6px">'
                        + "".join(f'<a class="chip" href="concept_{E(k["id"])}.html">{E(k["name"])} · {k["videos_count"]}</a>' for k, _ in close) + "</div>")
        card = ['<div class="card">']
        if definition:
            card.append(f'<p style="margin:0"><b>Définition.</b> {E(definition)} <span class="small">({source_label[source]})</span></p>')
        else:
            card.append('<p class="small" style="margin:0">Pas de définition : aucune vidéo analysée n’explique ce concept.</p>')
        best = best_explanation(c)
        if best:
            start = enrich.seconds_of(best["start"]) or 0
            card.append(f'<p class="small" style="margin:10px 0 0"><b>Où l’apprendre.</b> Explication {E(DEPTHS[depth_of(best)][0])}'
                        + (f' ({lasting(best.get("explanation_seconds") or 0)})' if best.get("explanation_seconds") else "")
                        + f' dans <a href="{E(files[best["video"]])}.html">{E(titles[best["video"]])}</a> ({E(day(best["date_of_video"]))}), à '
                        f'<a href="https://www.youtube.com/watch?v={E(best["video"])}&t={start}s" target="_blank" rel="noopener">{E(best["start"])}</a>.</p>')
        near = {}
        for r in c["claims_about"]:
            for a in r["about"]:
                if a["id"] != c["id"] and a["kind"] != "events":
                    near[(a["kind"], a["id"], a["name"])] = near.get((a["kind"], a["id"], a["name"]), 0) + 1
        for kind, label, href in (("entities", "Souvent cité avec", "entity_{}.html"), ("concepts", "Concepts associés", "concept_{}.html")):
            ranked = sorted(((n, k) for k, n in near.items() if k[0] == kind and n >= 2), key=lambda x: -x[0])[:12]
            if ranked:
                card.append(f'<p class="small" style="margin:12px 0 4px">{label}</p><div class="chips" style="margin:0">'
                            + "".join(f'<a class="chip" href="{href.format(E(i))}">{E(name)} ×{n}</a>' for n, (_, i, name) in ranked) + "</div>")
        card.append("</div>")
        uses = []
        for x in sorted(c["explanations"], key=lambda x: x["date_of_video"], reverse=True):
            at = enrich.seconds_of(x["start"]) or 0
            taught = x["definition_source"] == "video"
            uses.append(f'<tr{" class=\"hl\"" if DEPTH_RANK[depth_of(x)] >= 2 else ""}><td class="num">{E(day(x["date_of_video"]))}</td>'
                        f'<td>{depth_dot(depth_of(x)) if taught else ""}<a href="{E(files[x["video"]])}.html">{E(titles[x["video"]])}</a>'
                        f'<div class="small">à <a href="https://www.youtube.com/watch?v={E(x["video"])}&t={at}s" target="_blank" rel="noopener">{E(x["start"])}</a>'
                        + (f' · explication {E(DEPTHS[depth_of(x)][0])}' + (f' ({lasting(x.get("explanation_seconds") or 0)})' if x.get("explanation_seconds") else "") if taught else "")
                        + '</div></td>'
                        f'<td>{E(x["usage"])}' + (f'<div class="small"><b>Explication donnée.</b> {E(x["definition"])}</div>' if taught and x["definition"] else "") + "</td></tr>")
        chapters = [("tab-videos", f'Dans les vidéos ({c["videos_count"]})', "Les vidéos qui utilisent ce concept, de la plus récente à la plus "
                     "ancienne, avec ce à quoi il y sert. Quand une vidéo l’explique, son explication est reprise ; les lignes surlignées "
                     "sont celles où l’explication est développée ou approfondie.", DEPTH_LEGEND.replace("Meilleure explication donnée par une vidéo", "Explication donnée par la vidéo").replace("jamais expliqué", "concept utilisé sans explication") +
                     '<table><tr><th class="num">Date</th><th>Vidéo</th><th>Usage</th></tr>' + "".join(uses) + "</table>")]
        if c["claims_about"]:
            chapters.append(("tab-about", f'Ce qui en est dit ({len(c["claims_about"])})', "Les affirmations qui portent sur ce concept, les plus "
                             "récentes d’abord, avec la position de leur auteur envers lui. Le titre de la vidéo mène à l’affirmation dans sa "
                             "page, l’horodatage à YouTube.", filter_bar("about-list", POSITIONS) + '<div id="about-list">'
                             + claim_rows(c["claims_about"], titles, c["id"]) + "</div>"))
        emit(out_dir, f'concept_{c["id"]}.html', page(c["name"], "".join(head) + "".join(card) + tabbed(chapters), "concepts"), encoding="utf-8")

    # --- 6. lexicon
    plain = lambda s: enrich_plain(s)
    entries, letter = [], ""
    for c in sorted(concepts, key=lambda c: plain(c["name"])):
        initial = plain(c["name"])[:1].upper()
        initial = initial if initial.isalpha() else "#"
        if initial != letter:
            letter = initial
            entries.append(f'<h3 class="letter">{E(letter)}</h3>')
        definition, source = concept_definition(c)
        entry = [f'<section class="seg" id="{E(c["id"])}" data-name="{E(c["name"])}" data-src="{source}"><h3>{depth_dot(best_depth(c))}<a href="concept_{E(c["id"])}.html">{E(c["name"])}</a></h3>'
                 f'<span class="fn">{E(THEMES[c["theme"]][0])}</span><span class="fn" style="margin-left:0">{E(NATURES[c["nature"]][0])}</span>'
                 f'<span class="small">{c["videos_count"]} vidéo(s) · {len(c["claims_about"])} affirmation(s)</span>']
        if definition:
            entry.append(f'<p style="margin:8px 0 0"><b>Définition.</b> {E(definition)} <span class="small">({source_label[source]})</span></p>')
        else:
            entry.append('<p class="small" style="margin:8px 0 0">Pas de définition : aucune vidéo de l’échantillon n’explique ce concept.</p>')
        concept_page(c)
        entries.append("".join(entry) + "</section>")
    lexicon = ('<p><input class="search" type="search" data-for="lexicon" placeholder="Chercher un concept…" aria-label="Chercher un concept"></p>'
               '<p class="filter" data-pick="lexicon">'
               + "".join(f'<button type="button" data-f="{k}"{" class=\"on\"" if not k else ""}>{E(label)} ({n})</button>' for k, label, n in (
                   ("", "Tous", len(concepts)),
                   ("video", "Expliqués par la chaîne", sum(1 for c in concepts if concept_definition(c)[1] == "video")),
                   ("general_knowledge", "Définition générale", sum(1 for c in concepts if concept_definition(c)[1] == "general_knowledge")),
                   ("none", "Sans définition", sum(1 for c in concepts if concept_definition(c)[1] == "none")))) + "</p>"
               + '<div id="lexicon">' + "".join(entries) + "</div>")

    chapters = [
        ("tab-top", "Les plus utilisés", "Les trente concepts présents dans le plus de vidéos, avec leur définition. Le nom mène à la page "
         "du concept : usages vidéo par vidéo et affirmations.", top),
        ("tab-deep", "Vidéos de fond", "Les vidéos qui prennent le temps d’expliquer, rangées par temps passé sur des explications développées ou approfondies "
         "(compté une seule fois quand deux explications se recouvrent). Une explication est « en bref » quand elle tient en une "
         "phrase ou deux, « développée » quand elle donne un raisonnement ou un exemple, « approfondie » quand les animateurs "
         "s’arrêtent pour enseigner le concept pendant une minute ou plus. Chaque étiquette donne le concept, le moment et la durée "
         "de l’explication ; survoler affiche ce que la vidéo en dit, cliquer mène à la page du concept. Le titre mène à la vidéo. "
         "La profondeur et la durée sont relevées par le modèle.",
         "".join(deep)),
        ("tab-theme", "Par thème", "Les concepts regroupés selon ce dont ils parlent. Le classement a été fait par un modèle à partir de la "
         "définition et de l’usage de chaque concept ; il sert à explorer, pas à trancher. Le nombre après un nom indique dans combien de "
         "vidéos il apparaît.", families("theme", THEMES)),
        ("tab-nature", "Par nature", "Les mêmes concepts regroupés selon ce qu’ils sont : un outil d’analyse de la chaîne, une notion "
         "théorique, une étiquette polémique, une blague. Classement fait par un modèle.", families("nature", NATURES)),
        ("tab-families", "Familles", f"Les concepts que la chaîne nomme avec un même mot : ils restent distincts, mais se lisent ensemble. "
         f"{len(shown)} mots réunissent au moins trois concepts. Les mots trop courants (« politique », « classe ») ne forment pas de famille. "
         "Le regroupement se fait sur le nom seul, sans modèle : deux concepts d’une même famille peuvent n’avoir en commun que ce mot. "
         "Le nombre après un nom indique dans combien de vidéos il apparaît.", family_tab),
        ("tab-map", "Carte", "Chaque point est un concept. Deux points voisins sont proches par le sens : un modèle de langue, exécuté sur "
         "place, compare le nom et la définition de chaque concept, et la carte en est une mise à plat. Seul le voisinage se lit : "
         "ni les axes, ni la distance entre deux groupes éloignés n’ont de signification, et la carte se redessine quand des vidéos "
         "s’ajoutent. La couleur donne le thème.", concept_map(concepts)),
        ("tab-when", "Quand", "Les vingt-cinq concepts présents dans le plus de vidéos, mois par mois : ceux qui font partie du fond de la chaîne et "
         "ceux qui apparaissent à un moment. Une case encadrée signale un mois où une vidéo explique le concept. Le nom mène à "
         "la page du concept.", "".join(grid)),
        ("tab-links", "En lien avec quoi", "Pour les concepts sur lesquels portent le plus d’affirmations : les personnes, organisations et "
         "autres concepts cités dans les mêmes affirmations.", links),
        ("tab-lexicon", "Lexique", "Tous les concepts par ordre alphabétique : la définition quand elle est connue et d’où elle vient. Le nom mène à la page du "
         "concept, avec son usage dans chaque vidéo et les affirmations à son sujet. La case de recherche filtre la liste, et les boutons la limitent selon l’origine de la "
         "définition : expliquée par la chaîne, ou définition générale donnée par le modèle (non vérifiée, elle peut différer du sens que la "
         "chaîne donne au mot), ou absente.", lexicon),
    ]
    emit(out_dir, "concepts.html", page("Concepts", "".join(body) + tabbed(chapters), "concepts"), encoding="utf-8")


def enrich_plain(text: str) -> str:
    """Lower case without accents, for sorting names."""
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(ch)).lstrip("«“\"' ")


MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")


def month_head(months: dict) -> str:
    """The header line of a month grid. Columns are narrow when there are many months, so each one shows three short
    lines: the year (where it changes only), the initial of the month, the number of videos."""
    keys = sorted(months)
    cells = "".join(
        f'<span title="{E(MONTHS[int(m[4:]) - 1])} {m[:4]} : {months[m]} vidéo(s)"{" class=\"yr\"" if i and m[:4] != keys[i - 1][:4] else ""}>'
        f'<b>{m[2:4] if not i or m[:4] != keys[i - 1][:4] else "&nbsp;"}</b><br>{"JFMAMJJASOND"[int(m[4:]) - 1]}<br>{months[m]}</span>'
        for i, m in enumerate(keys))
    return f'<div class="mgr small"><span class="small">année · mois · vidéos</span><span class="mgc">{cells}</span><span></span></div>'


def month_grid(months: dict, rows: list[tuple[str, dict, str]], unit: str) -> str:
    """A grid with one line per thing and one column per month that has videos.

    months: {"YYYYMM": number of videos of that month}, rows: (name cell, {"YYYYMM": (count, videos concerned, marked)},
    figures at the end of the line). A cell shows the count; its colour says how much of the month it takes
    (count per video of the month, against the highest of the grid); a marked cell is outlined."""
    keys = sorted(months)
    label = lambda m: f"{MONTHS[int(m[4:]) - 1]} {m[2:4]}"
    full = lambda m: f"{MONTHS[int(m[4:]) - 1]} {m[:4]}"
    peak = max([c[0] / months[m] for _, cells, _ in rows for m, c in cells.items() if c[0]] + [1e-9])
    out = ['<div class="mg">' + month_head(months)]
    for name, cells, figures in rows:
        line = ""
        for m in keys:
            count, seen, marked = cells.get(m, (0, 0, False))
            tip = f"{full(m)} : {count} {unit} dans {seen} des {months[m]} vidéo(s) du mois" if count else f"{full(m)} : rien dans les {months[m]} vidéo(s) du mois"
            line += (f'<span class="cell{" mark" if marked else ""}" title="{E(tip)}">'
                     + (f'<i style="opacity:{0.12 + 0.5 * (count / months[m]) / peak:.2f}"></i><b>{count}</b>' if count else "") + "</span>")
        out.append(f'<div class="mgr">{name}<span class="mgc">{line}</span><span class="hval">{figures}</span></div>')
    return "".join(out) + "</div>"


def mood_grid(months: dict, rows: list[tuple[str, dict, str]]) -> str:
    """Like month_grid, for positions: a cell is coloured by the average position of the month's claims, from against (red)
    to for (blue) through grey, and shows that score. rows: (name cell, {"YYYYMM": tally of the month's claims}, figures).
    A month with fewer than three claims is left empty: too little to give a score."""
    keys = sorted(months)
    label = lambda m: f"{MONTHS[int(m[4:]) - 1]} {m[2:4]}"
    full = lambda m: f"{MONTHS[int(m[4:]) - 1]} {m[:4]}"
    out = ['<div class="mg wide">' + month_head(months)]
    for name, cells, figures in rows:
        line = ""
        for m in keys:
            c = cells.get(m)
            if not c or not c["n"]:
                line += f'<span class="cell" title="{E(full(m))} : aucune affirmation"></span>'
                continue
            detail = f'{c["n"]} affirmation(s) : {c["oppose"]} rejets, {c["criticism"]} critiques d’allié, {c["support"]} pour, {c["other"]} neutres ou partagées'
            if c["n"] < 3:
                line += f'<span class="cell" title="{E(full(m))} : {E(detail)} ; trop peu pour un score"><b class="few">·</b></span>'
                continue
            tone = "pos" if c["net"] > 0.15 else "neg" if c["net"] < -0.15 else "mid"
            score = f'{c["net"]:+.1f}'.replace(".", ",").replace("-", "−")
            line += (f'<span class="cell" title="{E(full(m))} : score {score} sur {E(detail)}">'
                     f'<i style="background:var(--{tone});opacity:{0.2 + 0.55 * abs(c["net"]) if tone != "mid" else 0.7:.2f}"></i><b>{score}</b></span>')
        out.append(f'<div class="mgr">{name}<span class="mgc">{line}</span><span class="hval">{figures}</span></div>')
    return ("".join(out) + '</div><p class="legend"><span><i style="background:var(--neg)"></i>contre</span>'
            '<span><i style="background:var(--mid)"></i>partagé ou neutre</span><span><i style="background:var(--pos)"></i>pour</span>'
            '<span>· : moins de trois affirmations</span></p>')


def tabbed(chapters: list[tuple[str, str, str, str]]) -> str:
    """Tabs for a page: chapters are (key, label, introduction, html). Same behaviour as the tabs of a video page."""
    nav = "<nav>" + "".join(f'<a href="#{E(key)}">{E(label)}</a>' for key, label, _, _ in chapters) + "</nav>"
    return nav + "".join(f'<section class="tab" data-tab="{E(key)}"><h2 id="{E(key)}">{E(label)}</h2>'
                         f'<p class="intro">{E(intro)}</p>{content}</section>' for key, label, intro, content in chapters) + TABS_JS


def data_head(run: str, videos: int) -> str:
    return ('<h1>Données</h1><p>Les données telles qu’elles sont extraites, avant tout regroupement : les vidéos, les personnes et organisations, '
            f'et les événements. Tout le reste du site en est tiré.</p><p class="meta">{videos} vidéo(s)</p>')


def build_cross(agg: dict, out_dir: Path, run: str, videos_table: str) -> None:
    """The page of each entity, and the "Données" page: the videos, entities and events as extracted, one tab each."""
    titles = {v["id"]: v["title"] or v["id"] for v in agg["videos"]}
    files = {v["id"]: v["file"] for v in agg["videos"]}
    note = ('<p class="small">Regroupé automatiquement à partir des vidéos de l’échantillon. La position (stance) est celle de l’intervenant envers '
            'chaque chose dont parle l’affirmation, telle que le modèle l’a relevée.</p>')

    # --- entities: one page each, and their table
    labels = {"person": "Personne", "party": "Parti", "organisation": "Organisation", "media": "Média", "work": "Œuvre",
              "place": "Lieu", "other": "Autre"}
    plural = {"person": "Personnes", "party": "Partis", "organisation": "Organisations", "media": "Médias", "work": "Œuvres", "place": "Lieux", "other": "Autres"}
    rows = {}
    for e in agg["entities"]:
        cat = "" if e["category"] == "not_applicable" else e["category"].replace("_", " ")
        c = tally(hosts(e))
        bar = ('<div class="bar mood" title="' + E(f'{c["support"]} pour, {c["criticism"]} critiques d’allié, {c["oppose"]} rejets, {c["other"]} neutres ou partagées')
               + '">' + "".join(f'<span style="flex:{c[k]};background:var(--{v})"></span>' for v, k, _ in MOOD if c[k]) + "</div>") if c["n"] else ""
        rows.setdefault(e["type"], []).append(
            f'<tr data-k="{E(e["type"])}"><td><a href="entity_{E(e["id"])}.html">{E(e["name"])}</a></td><td>{E(labels.get(e["type"], e["type"]))}</td><td>{E(cat)}</td>'
            f'<td class="num">{e["videos_count"]}</td><td class="num">{len(e["claims_about"])}</td>'
            f'<td class="num">{len(e["claims_by"]) or ""}</td><td class="moodcell">{bar}</td></tr>')
        body = [f'<h1>{E(e["name"])}</h1><p class="meta">{E(e["type"])}{" · " + E(cat) if cat else ""} · dans {e["videos_count"]} vidéo(s) · '
                f'nommé {e["mentions"]} fois' + (f' · entendu {clock(e["heard_seconds"])}' if e["heard_seconds"] else "") + "</p>"]
        if len(e["variants"]) > 1:
            body.append(f'<p class="small">Aussi écrit : {E(", ".join(v["name"] for v in e["variants"][1:]))}</p>')
        body.append(fiche_head(e, files, titles))
        chapters = [("tab-videos", f'Dans les vidéos ({e["videos_count"]})',
                     "Les vidéos où cette entité compte dans la discussion, de la plus récente à la plus ancienne, avec le rôle que la "
                     "vidéo lui donne. « Entendu » indique si on l’y entend : host, guest ou clip.",
                     '<table><tr><th class="num">Date</th><th>Vidéo</th><th>Rôle dans cette vidéo</th><th>Entendu</th></tr>'
                    + "".join(f'<tr><td class="num">{E(day(v["date_of_video"]))}</td><td><a href="{E(files[v["video"]])}.html">{E(titles[v["video"]])}</a></td>'
                              f'<td>{E(v["role"])}</td><td>{E(v["presence"])}</td></tr>' for v in reversed(e["videos"])) + "</table>")]
        if e["claims_about"]:
            chapters.append(("tab-about", f'Ce qui est dit à son sujet ({len(e["claims_about"])})',
                             "Les affirmations qui portent sur cette entité, toutes vidéos confondues, les plus récentes d’abord. La position "
                             "indiquée (support, oppose, neutral, ambivalent) est celle de l’auteur de l’affirmation envers cette entité, telle "
                             "que le modèle l’a relevée. Le titre de la vidéo mène à l’affirmation dans sa page, l’horodatage à YouTube.",
                             f'<p class="small">Par les animateurs : {stance_line(e["stances_of_hosts"])}</p>'
                             + filter_bar("about-list", POSITIONS) + '<div id="about-list">'
                             + claim_rows(e["claims_about"], titles, e["id"]) + "</div>"))
        if e["claims_by"]:
            chapters.append(("tab-by", f'Ce qu’il ou elle dit ({len(e["claims_by"])})',
                             "Les affirmations faites par cette personne dans les vidéos où on l’entend, avec ce sur quoi elles portent et "
                             "sa position envers chaque cible.",
                             claim_rows(e["claims_by"], titles, e["id"])))
        body.append(tabbed(chapters))
        emit(out_dir, f'entity_{e["id"]}.html', page(e["name"], "".join(body), "entities"), encoding="utf-8")
    total = sum(len(v) for v in rows.values())
    entities_tab = (filter_bar("data-ents", [("", f"Tout ({total})")] + [(k, f"{plural[k]} ({len(rows[k])})") for k in plural if k in rows]) + LEGEND
                    + '<table id="data-ents"><tr><th>Nom</th><th>Type</th><th>Catégorie</th><th class="num">Vidéos</th>'
                    '<th class="num">Affirmations à son sujet</th><th class="num">Affirmations faites</th><th>Position des animateurs</th></tr>'
                    + "".join(r for k in plural for r in rows.get(k, [])) + "</table>")

    # --- timeline
    periods = {"tab-recent": [], "tab-middle": [], "tab-old": [], "tab-undated": []}
    for ev in agg["events"]:
        year = ev["date"][:4]
        body = periods["tab-undated" if not year.isdigit() else "tab-recent" if year >= "2025" else "tab-middle" if year >= "2000" else "tab-old"]
        d = ev["descriptions"][-1]
        vids = ", ".join(f'<a href="{E(files[x["video"]])}.html" title="{E(titles[x["video"]])}">{E(day(x["date_of_video"]))}</a>' for x in ev["descriptions"])
        body.append(f'<tr id="ev-{E(ev["id"])}" data-k="{"tab-undated" if not year.isdigit() else "tab-recent" if year >= "2025" else "tab-middle" if year >= "2000" else "tab-old"}"><td class="num" style="text-align:left">{E(ev["date"]) or "?"}</td><td>{E(ev["name"])}</td>'
                    f'<td>{E(d["description"])}</td><td>{vids}</td><td class="num">{len(ev["claims_about"]) or ""}</td></tr>')
    spans = (("tab-recent", "Depuis 2025"), ("tab-middle", "2000 à 2024"), ("tab-old", "Avant 2000"), ("tab-undated", "Sans date"))
    events_tab = (filter_bar("data-events", [("", f"Tout ({len(agg['events'])})")] + [(k, f"{label} ({len(periods[k])})") for k, label in spans if periods[k]])
                  + '<table id="data-events"><tr><th>Date</th><th>Événement</th><th>Description</th><th>Vidéos</th><th class="num">Affirmations</th></tr>'
                  + "".join(r for k, _ in spans for r in periods[k]) + "</table>")
    emit(out_dir, "donnees.html", page("Données", data_head(run, len(agg["videos"])) + tabbed([
        ("tab-videos", f"Vidéos ({len(agg['videos'])})", "Les vidéos analysées, de la plus récente à la plus ancienne. Le titre mène à la page de la vidéo : "
         "intervenants, segments, affirmations, entités, concepts, références. Les trois dernières colonnes sont des contrôles automatiques : citations "
         "retrouvées mot pour mot dans la transcription, et nombre d’écarts signalés.", videos_table),
        ("tab-entities", f"Personnes et organisations ({total})", "Toutes les entités qui comptent dans au moins une vidéo, par type puis par nombre de "
         "vidéos. La catégorie dit pour quoi une personne est surtout connue. La barre donne la répartition des affirmations des animateurs à son "
         "sujet ; le nom mène à la fiche de l’entité.", entities_tab),
        ("tab-events", f"Chronologie ({len(agg['events'])})", "Les événements auxquels les vidéos font référence, par date. La colonne Vidéos donne les dates "
         "des vidéos qui en parlent. Un même événement peut encore apparaître sous plusieurs formulations.", events_tab),
    ]), "data"))
    print(f"cross-video pages: {len(agg['entities'])} entities, timeline")


def build_channel(agg: dict | None, cards: list[dict], out_dir: Path) -> None:
    """The page about the channel as a whole: what a video is made of, who and what it talks about."""
    cards = sorted(cards, key=lambda c: c["date"])
    seconds = sum(c["duration"] for c in cards)
    body = ["<h1>La Chaîne</h1>",
            '<p>PaduTeam est une chaîne YouTube française de commentaire politique : ses animateurs réagissent à l’actualité et à des extraits '
            'd’autres médias. Cette page donne une vue d’ensemble de ce que disent ses vidéos.</p>']
    tiles = [(len(cards), "vidéos analysées"), (clock(seconds), "de vidéo"), (clock(seconds / max(len(cards), 1)), "par vidéo en moyenne"),
             (sum(c["claims"] for c in cards), "affirmations relevées")]
    if agg:
        tiles += [(sum(1 for e in agg["entities"] if e["type"] == "person"), "personnes citées"),
                  (len(agg["concepts"]), "concepts"), (len(agg["events"]), "événements")]
    body.append('<div class="grid">' + "".join(f'<div class="tile"><b>{E(str(n))}</b>{E(label)}</div>' for n, label in tiles) + "</div>")

    # --- 1. what a video is made of
    kinds = (("commentary", "commentaire d’extraits", "var(--s1)"), ("development", "analyse propre", "var(--s2)"),
             ("promo", "promotion de la chaîne", "var(--s3)"), ("other", "ouverture, clôture, apartés", "var(--s4)"))

    def spent(functions: dict) -> dict:
        s = {k: functions.get(k, 0) for k in ("commentary", "development", "promo")}
        s["other"] = sum(functions.values()) - sum(s.values())
        return s

    def use_bar(s: dict, who: str, cls: str = "bar mood") -> str:
        whole = sum(s.values()) or 1
        return (f'<span class="{cls}" style="margin:0">'
                + "".join(f'<span style="flex:{s[k]:.0f};background:{c}" title="{E(who)} : {E(label)}, {clock(s[k])}, {s[k] / whole:.0%}"></span>'
                          for k, label, c in kinds if s[k] >= 1) + "</span>")
    total = {}
    for c in cards:
        for k, v in c["functions"].items():
            total[k] = total.get(k, 0) + v
    whole = spent(total)
    all_time = sum(whole.values()) or 1
    anatomy = ['<p class="legend">' + "".join(f'<span><i style="background:{c}"></i>{E(label)}</span>' for _, label, c in kinds) + "</p>",
               "<h2>Sur l’ensemble des vidéos</h2>", '<div class="chart">', use_bar(whole, "Toutes les vidéos"),
               '<div class="who">' + "".join(f"<span>{whole[k] / all_time:.0%} {E(label)} ({clock(whole[k])})</span>" for k, label, _ in kinds) + "</div></div>",
               '<h2>Vidéo par vidéo</h2><p class="intro">Une ligne par vidéo, de la plus récente à la plus ancienne. La longueur de la barre '
               'suit la durée de la vidéo ; le titre mène à sa page.</p><div class="chart">']
    longest = max([c["duration"] for c in cards] + [1])
    for c in reversed(cards):
        s = spent(c["functions"])
        anatomy.append(f'<div class="hrow vid"><a class="dvn" href="{E(c["file"])}.html" title="{E(c["title"])}">{E(day(c["date"]))} · {E(c["title"])}</a>'
                       f'<span class="htrack"><span style="display:block;width:{100 * c["duration"] / longest:.1f}%">{use_bar(s, c["title"])}</span></span>'
                       f'<span class="hval">{clock(c["duration"])}</span></div>')
    anatomy.append("</div>")
    chapters = [("tab-anatomy", "Anatomie d’une vidéo", "À quoi le temps des vidéos est consacré : réagir à un extrait diffusé, développer une "
                 "analyse propre, promouvoir la chaîne (livre, dons, local), ou le reste (ouverture, clôture, apartés, vie de la communauté). "
                 "Le découpage en parties et leur fonction sont relevés par le modèle.", "".join(anatomy))]

    if agg:
        files = {v["id"]: v["file"] for v in agg["videos"]}
        titles = {v["id"]: v["title"] or v["id"] for v in agg["videos"]}
        order = [c["file"] for c in cards]
        by_file = {c["file"]: c for c in cards}
        # --- 2. who is talked about, month by month
        months = {}
        for c in cards:
            months[c["date"][:6]] = months.get(c["date"][:6], 0) + 1
        month_of = {c["file"]: c["date"][:6] for c in cards}
        tops = sorted(((e, hosts(e)) for e in agg["entities"] if e["category"] != "channel_team"), key=lambda x: -len(x[1]))[:20]
        rows = []
        for e, claims in tops:
            cells = {}
            for m in months:
                mine = [r for r in claims if month_of.get(r["file"]) == m]
                cells[m] = (len(mine), len({r["file"] for r in mine}), False)
            rows.append((f'<a class="dvn" href="entity_{E(e["id"])}.html" title="{E(e["name"])}">{E(e["name"])}</a>', cells,
                         f'<b>{len(claims)}</b> · {len({r["file"] for r in claims})} vidéos'))
        grid = (month_grid(months, rows, "affirmation(s) de l’équipe")
                + '<p class="small">Le nombre est celui des affirmations de l’équipe sur l’entité pendant le mois. La couleur le rapporte au '
                'nombre de vidéos du mois : une case foncée signale un mois où l’entité occupe beaucoup la chaîne, même s’il compte peu de '
                'vidéos. Seuls les mois qui ont des vidéos analysées sont montrés ; survoler une case donne le détail.</p>')
        chapters.append(("tab-who", "De qui on parle, et quand", "Les vingt entités sur lesquelles l’équipe fait le plus d’affirmations, mois "
                         "par mois. On y voit les sujets permanents de la chaîne, ceux qui montent et ceux qui n’occupent qu’un moment. "
                         "Le nom mène à la fiche de l’entité.", grid))
        rows = []
        for e, claims in tops:
            rows.append((f'<a class="dvn" href="entity_{E(e["id"])}.html" title="{E(e["name"])}">{E(e["name"])}</a>',
                         {m: tally([r for r in claims if month_of.get(r["file"]) == m]) for m in months},
                         "score " + f'<b>{tally(claims)["net"]:+.1f}</b>'.replace(".", ",").replace("-", "−")))
        chapters.append(("tab-mood", "Positions dans le temps", "Les mêmes vingt entités, mais selon ce que l’équipe en dit : chaque case donne "
                         "le score du mois, de −1 (toutes les affirmations sont des rejets) à +1 (toutes des soutiens), une critique "
                         "d’allié comptant −0,5 et le reste 0. On y cherche les changements de ton : un allié qu’on se met à critiquer, un "
                         "adversaire qu’on ménage. Un score mensuel repose parfois sur peu d’affirmations : survoler la case donne le détail.",
                         mood_grid(months, rows)))
        # --- 3. clips: who and what the channel watches
        heard = sorted((e for e in agg["entities"] if e["category"] != "channel_team" and e["heard_seconds"] > 0), key=lambda e: -e["heard_seconds"])
        longest_clip = max([e["heard_seconds"] for e in heard] + [1])
        by_cat = {}
        for e in heard:
            by_cat[e["category"]] = by_cat.get(e["category"], 0) + e["heard_seconds"]
        cat_names = {"politician": "politiques", "journalist_media": "journalistes et médias", "influencer_creator": "influenceurs et créateurs",
                     "activist_union": "militants et syndicalistes", "expert_academic": "experts et universitaires", "other": "autres",
                     "unknown": "non classés", "not_applicable": "non classés"}
        top_cat = max(list(by_cat.values()) + [1])
        medias = sorted((e for e in agg["entities"] if e["type"] == "media" and e["name"] != "PaduTeam"), key=lambda e: (-e["videos_count"], -e["mentions"]))[:14]
        clips = ('<h2>Quel genre de voix</h2><p class="intro">Le temps de parole des personnes entendues en extrait ou comme invitées, par catégorie.</p><div class="chart">'
                 + "".join(f'<div class="hrow ent"><span class="dvn">{E(cat_names.get(k, k))}</span><span class="htrack"><span class="hbar" style="width:{100 * v / top_cat:.1f}%;background:var(--s1)" '
                           f'title="{E(cat_names.get(k, k))} : {clock(v)}"></span></span><span class="hval"><b>{clock(v)}</b></span></div>'
                           for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]))
                 + '</div><h2>Les voix les plus entendues</h2><p class="intro">Les quinze personnes hors équipe dont on entend le plus la voix.</p><div class="chart">'
                 + "".join(f'<div class="hrow ent"><a class="dvn" href="entity_{E(e["id"])}.html">{E(e["name"])}</a><span class="htrack"><span class="hbar" '
                           f'style="width:{100 * e["heard_seconds"] / longest_clip:.1f}%;background:var(--s1)" title="{E(e["name"])} : {clock(e["heard_seconds"])}"></span></span>'
                           f'<span class="hval"><b>{clock(e["heard_seconds"])}</b> · {sum(1 for v in e["videos"] if v["presence"])} vidéo(s)</span></div>' for e in heard[:15])
                 + '</div><h2>Les médias et émissions cités</h2><p class="intro">Les médias, émissions et autres chaînes qui comptent dans le plus de vidéos.</p>'
                 '<div class="chips">' + "".join(f'<a class="chip" href="entity_{E(e["id"])}.html">{E(e["name"])} · {e["videos_count"]} vidéo(s)</a>' for e in medias) + "</div>")
        chapters.append(("tab-clips", "Ce que la chaîne regarde", "La chaîne commente des extraits : interviews, débats, vidéos d’autres créateurs. "
                         "Voici qui elle fait entendre. Les voix sont reconnues automatiquement, et le nom d’une personne entendue en extrait "
                         "est déduit de ce que disent les animateurs autour.", clips))
        # --- 4. vocabulary and references
        def chip(c: dict) -> str:
            return f'<a class="chip" href="concept_{E(c["id"])}.html">{E(c["name"])} ×{c["videos_count"]}</a>'
        own = [c for c in agg["concepts"] if c["videos_count"] > 1 and not any(x["definition_source"] == "general_knowledge" for x in c["explanations"])]
        theory = [c for c in agg["concepts"] if c["videos_count"] > 1 and c not in own][:40]
        own = own[:40]
        events = sorted((ev for ev in agg["events"] if ev["videos_count"] > 1), key=lambda ev: -ev["videos_count"])[:14]
        top_ev = max([ev["videos_count"] for ev in events] + [1])
        words = ('<h2>Le vocabulaire maison</h2><p class="intro">Les expressions et concepts propres à la chaîne, ou qu’elle explique elle-même, '
                 'présents dans le plus de vidéos (quarante au plus ; tous sont dans le menu Concepts).</p><div class="chips">' + ("".join(chip(c) for c in own) or "—")
                 + '</div><h2>Les notions théoriques</h2><p class="intro">Les notions établies (économie, théorie politique, histoire) que la chaîne '
                 'mobilise dans le plus de vidéos, souvent sans les expliquer (quarante au plus).</p><div class="chips">' + ("".join(chip(c) for c in theory) or "—")
                 + '</div><h2>Les événements de référence</h2><p class="intro">Les événements auxquels le plus de vidéos renvoient.</p><div class="chart">'
                 + "".join(f'<div class="hrow ent"><a class="dvn" href="donnees.html#ev-{E(ev["id"])}" title="{E(ev["name"])}">{E(ev["date"][:4] or "?")} · {E(ev["name"])}</a>'
                           f'<span class="htrack"><span class="hbar" style="width:{100 * ev["videos_count"] / top_ev:.1f}%;background:var(--s1)" '
                           f'title="{E(ev["name"])} : {ev["videos_count"]} vidéos"></span></span><span class="hval"><b>{ev["videos_count"]}</b> vidéos</span></div>'
                           for ev in events) + "</div>")
        chapters.append(("tab-words", "Vocabulaire et références", "Ce qu’un nouveau venu doit connaître pour suivre : les mots de la chaîne, les "
                         "notions qu’elle suppose acquises, et les événements auxquels elle revient. Le nombre indique dans combien de vidéos "
                         "le terme apparaît ; le lien mène à la page du concept ou à la chronologie.", words))
    vm_spots = (agg or {}).get("video_map") or {}
    vm_placed_cards = [c for c in cards if c["file"][9:] in vm_spots]
    if len(vm_placed_cards) >= 20:
        vm_tally = {}  # video id -> themes of its concepts, to colour it by the theme that comes most
        for concept in agg["concepts"]:
            for x in concept["explanations"]:
                vm_tally.setdefault(x["video"], Counter())[concept["theme"]] += 1
        def vm_main_theme(vm_vid: str) -> str:
            vm_real = [(n, k) for k, n in vm_tally.get(vm_vid, {}).items() if k not in ("autre", "vie_de_la_chaine")]
            return max(vm_real, key=lambda nk: (nk[0], -list(THEMES).index(nk[1])))[1] if vm_real else "autre"
        vm_years = sorted({c["date"][:4] for c in vm_placed_cards})
        vm_shade = lambda n: "var(--s1)" if len(vm_years) == 1 else f"color-mix(in oklab, var(--s1) {20 + round(80 * n / (len(vm_years) - 1))}%, var(--surface))"
        vm_rows = []
        for c in sorted(vm_placed_cards, key=lambda c: -c["duration"]):
            vm_vid, vm_theme = c["file"][9:], vm_main_theme(c["file"][9:])
            vm_rows.append((f'video/{c["file"]}.html', c["title"], vm_spots[vm_vid]["x"], vm_spots[vm_vid]["y"], round(min(9, 2.5 + math.sqrt(c["duration"] / 60) * 0.55), 1),
                         {"year": c["date"][:4], "theme": vm_theme}, {"theme": vm_theme, "year": c["date"][:4]},
                         f'{day(c["date"])} · {clock(c["duration"])} · {THEMES[vm_theme][0]}', shorten(c["summary"], 280)))
        vm_used = [k for k in THEMES if any(r[5]["theme"] == k for r in vm_rows)]
        vm_controls = (buttons("colour", [("theme", "le thème dominant"), ("year", "l’année")], "Couleur selon")
                    + buttons("year", [("", "Toutes les années")] + [(y, f"{y} ({sum(1 for c in vm_placed_cards if c['date'][:4] == y)})") for y in vm_years])
                    + buttons("theme", [("", "Tous les thèmes")] + [(k, THEMES[k][0]) for k in vm_used]))
        chapters.insert(1, ("tab-vmap", "Carte des vidéos", "Chaque point est une vidéo. Deux points voisins traitent de sujets proches : un modèle de langue, "
                            "exécuté sur place, compare le titre, le résumé, les titres des segments et les concepts de chaque vidéo, et la carte en est une "
                            "mise à plat. Seul le voisinage se lit : ni les axes, ni la distance entre deux groupes éloignés n’ont de signification, et la "
                            "carte se redessine quand des vidéos s’ajoutent. Le thème dominant d’une vidéo est celui du plus grand nombre de ses concepts ; "
                            "colorer selon l’année montre si les sujets se sont déplacés dans le temps.",
                            sim_map(vm_rows, {"theme": {k: (THEMES[k][0], MAP_COLOURS[k]) for k in vm_used}, "year": {y: (y, vm_shade(n)) for n, y in enumerate(vm_years)}},
                                    vm_controls, "Chercher dans les titres…", "Carte des vidéos, placées selon leur sujet",
                                    "Survoler un point donne le résumé, cliquer mène à la page de la vidéo. La taille d’un point suit la durée.", 28, 34)))
    todo = ('<h2>À venir</h2><ul class="todo">'
            '<li>Carte des relations : qui est associé à qui dans les affirmations.</li></ul>')
    emit(out_dir, "index.html", page("La Chaîne", "".join(body) + tabbed(chapters) + todo, "channel"), encoding="utf-8")


def build_team(agg: dict | None, out_dir: Path) -> None:
    """The page about the members of the channel: presence, speaking time, likes and dislikes."""
    body = ["<h1>L’équipe</h1>"]
    # a member heard in a single video (a one-time appearance) would get a line and a colour in every chart: left out
    team = sorted((e for e in (agg or {}).get("entities", []) if e["category"] == "channel_team" and e["heard_seconds"]
                   and sum(1 for v in e["videos"] if v["presence"]) >= 2), key=lambda e: -e["heard_seconds"])
    if not team:
        body.append("<p>Non construit : lancer d’abord les étapes 05 et 06.</p>")
        emit(out_dir, "equipe.html", page("L’équipe", "".join(body), "team"), encoding="utf-8")
        return
    videos = sorted(agg["videos"], key=lambda v: v["date"])
    colour = {e["id"]: f"var(--s{n + 1})" for n, e in enumerate(team)}  # colour follows the member on the whole page
    dot = lambda e: f'<span class="dot" style="background:{colour[e["id"]]}"></span>'

    mark = lambda key: f"\x00{key}\x00"  # start of a tab; the page is cut on these at the end

    def bars(values: dict, text, tip) -> str:
        """One horizontal bar per member, in the member's colour. values: member id -> number."""
        top = max(values.values()) or 1
        return '<div class="chart">' + "".join(
            f'<div class="hrow"><span class="hname">{dot(e)}{E(e["name"])}</span><span class="htrack"><span class="hbar" '
            f'style="width:{100 * values[e["id"]] / top:.1f}%;background:{colour[e["id"]]}" title="{E(e["name"])} : {E(tip(e))}"></span>'
            f'</span><span class="hval">{text(e)}</span></div>' for e in team) + "</div>"

    body.append(mark("tab-presence"))
    # --- who talks, who is there
    longest = max(e["heard_seconds"] for e in team)
    total = sum(e["heard_seconds"] for e in team)
    body.append('<h2>Qui tient le micro ?</h2><p class="intro">Le temps de parole cumulé de chaque membre sur les '
                f'{len(videos)} vidéos de l’échantillon.</p><div class="chart" role="img" aria-label="Temps de parole par membre">')
    for e in team:
        body.append(f'<div class="hrow"><span class="hname">{dot(e)}{E(e["name"])}</span><span class="htrack">'
                    f'<span class="hbar" style="width:{100 * e["heard_seconds"] / longest:.1f}%;background:{colour[e["id"]]}" '
                    f'title="{E(e["name"])} : {clock(e["heard_seconds"])} de parole, {e["heard_seconds"] / total:.0%} du temps de l’équipe"></span>'
                    f'</span><span class="hval"><b>{clock(e["heard_seconds"])}</b> · {e["heard_seconds"] / total:.0%}</span></div>')
    body.append("</div>")
    body.append('<h2>Qui est là ?</h2><p class="intro">Un point par vidéo, de la plus ancienne à gauche à la plus récente à droite. '
                'Le point est plein quand le membre y est entendu, vide quand il n’y est pas. Chaque point mène à la vidéo.</p>'
                '<div class="chart">')
    for e in team:
        there = {v["video"] for v in e["videos"] if v["presence"]}
        dots = "".join(
            f'<a class="u{" on" if v["id"] in there else ""}" href="{E(v["file"])}.html" '
            f'style="{"background" if v["id"] in there else "border-color"}:{colour[e["id"]]}" '
            f'title="{E(day(v["date"]))} · {E(v["title"] or v["id"])} · {E(e["name"])} {"présent" if v["id"] in there else "absent"}"></a>'
            for v in videos)
        body.append(f'<div class="hrow"><span class="hname">{dot(e)}{E(e["name"])}</span><span class="units">{dots}</span>'
                    f'<span class="hval"><b>{len(there)}</b> sur {len(videos)}</span></div>')
    body.append(f'<div class="hrow small"><span class="hname"></span><span class="units axis"><span>{E(day(videos[0]["date"]))}</span>'
                f'<span>{E(day(videos[-1]["date"]))}</span></span><span class="hval"></span></div></div>')
    # --- how they talk
    sp = {e["id"]: e["speech"] for e in team}
    per_turn = {i: s["words"] / max(s["turns"], 1) for i, s in sp.items()}
    pace = {e["id"]: sp[e["id"]]["words"] / max(e["heard_seconds"] / 60, 1) for e in team}
    cuts = {i: 100 * s["interjections"] / max(s["turns"], 1) for i, s in sp.items()}
    body.append('<h2>Comment ils parlent</h2><p class="intro">Trois mesures tirées de la transcription. Une prise de parole est une '
                'suite d’au moins quatre mots par la même personne ; en dessous, c’est une interjection (« ouais », « exactement », un rire '
                'transcrit). De longues prises de parole signalent quelqu’un qui développe ; beaucoup d’interjections, quelqu’un qui '
                'relance ou ponctue.</p>'
                '<h3 class="sub">Longueur moyenne d’une prise de parole</h3>'
                + bars(per_turn, lambda e: f'<b>{per_turn[e["id"]]:.0f}</b> mots', lambda e: f'{per_turn[e["id"]]:.0f} mots par prise de parole')
                + '<h3 class="sub">Débit</h3>'
                + bars(pace, lambda e: f'<b>{pace[e["id"]]:.0f}</b> mots / min', lambda e: f'{pace[e["id"]]:.0f} mots par minute de parole')
                + '<h3 class="sub">Interjections pour 100 prises de parole</h3>'
                + bars(cuts, lambda e: f'<b>{cuts[e["id"]]:.0f}</b>', lambda e: f'{cuts[e["id"]]:.0f} interjections pour 100 prises de parole'))
    # --- what their speaking time is spent on
    kinds = (("commentary", "commentaire d’extraits", "var(--s4)"), ("development", "analyse propre", "var(--s5)"),
             ("promo", "promotion de la chaîne", "var(--s6)"), ("other", "ouverture, clôture, apartés", "var(--s7)"))
    body.append('<h2>À quoi sert leur temps de parole</h2><p class="intro">Le temps de parole de chacun, réparti selon la fonction du '
                'passage : réagir à un extrait diffusé, développer une analyse propre, promouvoir la chaîne (livre, dons, local), ou le '
                'reste.</p><p class="legend">'
                + "".join(f'<span><i style="background:{c}"></i>{E(label)}</span>' for _, label, c in kinds) + '</p><div class="chart">')
    for e in team:
        f = e["speech"]["seconds_by_function"]
        spent = {"commentary": f.get("commentary", 0), "development": f.get("development", 0), "promo": f.get("promo", 0)}
        spent["other"] = sum(f.values()) - sum(spent.values())
        whole = sum(spent.values()) or 1
        body.append(f'<div class="hrow wide"><span class="hname">{dot(e)}{E(e["name"])}</span><span class="bar mood" style="margin:0">'
                    + "".join(f'<span style="flex:{spent[k]:.0f};background:{c}" title="{E(e["name"])} : {E(label)}, {clock(spent[k])}, {spent[k] / whole:.0%}"></span>'
                              for k, label, c in kinds if spent[k] >= 1)
                    + '</span><span class="hval">' + " · ".join(f"{spent[k] / whole:.0%}" for k, _, _ in kinds) + "</span></div>")
    body.append('</div><p class="small">Les pourcentages à droite suivent l’ordre de la légende.</p>')
    body.append('<details><summary>Voir les chiffres</summary><table><tr><th>Membre</th><th class="num">Vidéos</th>'
                '<th class="num">Temps de parole</th><th class="num">Part du temps de l’équipe</th><th class="num">Affirmations</th></tr>'
                + "".join(f'<tr><td><a href="entity_{E(e["id"])}.html">{E(e["name"])}</a></td>'
                          f'<td class="num">{sum(1 for v in e["videos"] if v["presence"])}</td><td class="num">{clock(e["heard_seconds"])}</td>'
                          f'<td class="num">{e["heard_seconds"] / total:.0%}</td><td class="num">{len(e["claims_by"])}</td></tr>' for e in team)
                + "</table></details>")

    # --- who hosts with whom
    present = {}
    for v in videos:
        here = {e["id"]: e.get("heard_by_video", {}).get(v["id"], 0) for e in team}
        here = {i: s for i, s in here.items() if s >= 60}  # under a minute, a member is not hosting
        if here:
            present.setdefault(tuple(e["id"] for e in team if e["id"] in here), []).append(here)
    if any(e.get("heard_by_video") for e in team):
        name_of = {e["id"]: e["name"] for e in team}
        most_combo = max(len(v) for v in present.values())
        body.append('<h2>Qui anime avec qui</h2><p class="intro">Les formations de l’équipe, de la plus fréquente à la plus rare, et comment '
                    'la parole s’y partage en moyenne. Un membre compte comme présent quand on l’entend au moins une minute dans la vidéo.</p><div class="chart">')
        for combo, shows in sorted(present.items(), key=lambda kv: -len(kv[1])):
            share = {i: sum(s[i] / sum(s.values()) for s in shows) / len(shows) for i in combo}
            body.append(f'<div class="hrow ent" style="grid-template-columns:200px 90px 1fr"><span class="dvn">{E(" + ".join(name_of[i] for i in combo))}</span>'
                        f'<span class="hval" style="text-align:left"><b>{len(shows)}</b> vidéo(s)</span>'
                        f'<span><span class="bar mood" style="margin:0;width:{max(100 * len(shows) / most_combo, 12):.1f}%">'
                        + "".join(f'<span style="flex:{share[i]:.3f};background:{colour[i]}" title="{E(name_of[i])} : {share[i]:.0%} de la parole de l’équipe"></span>' for i in combo)
                        + '</span><span class="who">' + "".join(f"<span>{E(name_of[i])} {share[i]:.0%}</span>" for i in combo) + "</span></span></div>")
        body.append('</div><p class="small">La longueur de la barre suit le nombre de vidéos ; ses segments, la part de parole de chacun, '
                    'calculée sur le temps de parole des seuls membres présents.</p>')

    body.append(mark("tab-love"))
    # --- likes and dislikes
    cards, biggest = [], 1
    for e in team:
        zero = {"support": 0, "criticism": 0, "oppose": 0, "neutral": 0, "ambivalent": 0}
        targets, mood = {}, dict(zero)
        for claim in e["claims_by"]:
            for a in claim["about"]:
                if a["kind"] == "entities" and a["id"] != e["id"]:
                    x = targets.setdefault(a["id"], {"id": a["id"], "name": a["name"], **zero})
                    x[a["position"]] += 1
                    mood[a["position"]] += 1
        rows = sorted((x for x in targets.values() if x["support"] + x["criticism"] + x["oppose"] >= 3),
                      key=lambda x: -(x["support"] + x["criticism"] + x["oppose"]))[:12]
        for x in rows:
            x["n"] = sum(x[k] for k in zero)
            x["score"] = (x["support"] - x["oppose"] - 0.5 * x["criticism"]) / x["n"]  # a criticism of an ally weighs half a rejection
        rows.sort(key=lambda x: (-x["score"], -x["support"]))
        biggest = max([biggest] + [max(x["support"], x["oppose"] + x["criticism"]) for x in rows])
        cards.append((e, rows, mood))
    body.append('<p class="intro">Pour chaque membre, les personnes et organisations dont il ou elle parle le plus, '
                'rangées de la plus défendue à la plus attaquée. À droite, en bleu, les affirmations favorables. À gauche, les défavorables : '
                'en rouge vif le rejet d’un adversaire, en rouge pâle la critique adressée à quelqu’un de son propre camp (un reproche ou '
                'un conseil). Les affirmations neutres ou partagées sont comptées dans le texte. Seules les cibles avec au moins trois '
                'affirmations tranchées sont montrées. Les positions sont relevées par un modèle et peuvent être fausses.</p>'
                '<p class="legend"><span><i style="background:var(--neg)"></i>rejet d’un adversaire</span>'
                '<span><i style="background:var(--neg2)"></i>critique d’un allié</span><span><i style="background:var(--pos)"></i>pour</span></p>')
    for e, rows, mood in cards:
        said = sum(mood.values()) or 1
        middle = mood["neutral"] + mood["ambivalent"]
        fan = max(rows, key=lambda x: (x["support"] - x["oppose"], x["support"]), default=None)
        foe = max(rows, key=lambda x: (x["oppose"] - x["support"], x["oppose"]), default=None)
        verdict = ""
        if fan and fan["support"] > fan["oppose"]:
            verdict += f'<span>Chouchou : <b>{E(fan["name"])}</b> ({fan["support"]} pour, {fan["oppose"]} contre)</span>'
        if foe and foe["oppose"] > foe["support"]:
            verdict += f'<span>Tête de Turc : <b>{E(foe["name"])}</b> ({foe["oppose"]} contre, {foe["support"]} pour)</span>'
        parts = (("neg", mood["oppose"], "rejet"), ("neg2", mood["criticism"], "critique d’allié"),
                 ("mid", middle, "neutres ou partagées"), ("pos", mood["support"], "pour"))
        body.append(f'<div class="card"><h3>{dot(e)}<a href="entity_{E(e["id"])}.html">{E(e["name"])}</a></h3>'
                    f'<p class="verdict">{verdict}</p>'
                    '<p class="small" style="margin:10px 0 4px">Humeur générale, sur toutes ses affirmations</p>'
                    f'<div class="bar mood" role="img" aria-label="Humeur générale de {E(e["name"])}">'
                    + "".join(f'<span style="flex:{n};background:var(--{k})" title="{n} affirmations {label}, {n / said:.0%}"></span>'
                              for k, n, label in parts if n)
                    + '</div><div class="who">' + "".join(f"<span>{n / said:.0%} {label}</span>" for _, n, label in parts) + "</div>"
                    '<div class="dv head small"><span></span><span class="dvl">← contre</span><span class="dvr">pour →</span><span></span></div>')
        for x in rows:
            tip = (f'{x["name"]} : {x["support"]} pour, {x["criticism"]} critiques d’allié, {x["oppose"]} rejets, '
                   f'{x["neutral"] + x["ambivalent"]} neutres ou partagées')
            body.append(f'<div class="dv" title="{E(tip)}"><a class="dvn" href="entity_{E(x["id"])}.html">{E(x["name"])}</a>'
                        f'<span class="dvl">' + (f'<i style="width:{100 * x["oppose"] / biggest:.1f}%"></i>' if x["oppose"] else "")
                        + (f'<i class="soft" style="width:{100 * x["criticism"] / biggest:.1f}%"></i>' if x["criticism"] else "") + "</span>"
                        f'<span class="dvr">' + (f'<i style="width:{100 * x["support"] / biggest:.1f}%"></i>' if x["support"] else "") + "</span>"
                        f'<span class="dvt">{x["oppose"]} rejets · {x["criticism"]} critiques · {x["support"]} pour'
                        + (f' · {x["neutral"] + x["ambivalent"]} autres' if x["neutral"] + x["ambivalent"] else "") + "</span></div>")
        if not rows:
            body.append('<p class="small">Pas assez d’affirmations tranchées dans l’échantillon.</p>')
        body.append("</div>")
    # --- register: mocking or serious, argued or not
    body.append(mark("tab-time"))
    # --- what their speaking time is spent on, month by month
    first, last = videos[0]["date"][:6], videos[-1]["date"][:6]
    span, y, mo = [], int(first[:4]), int(first[4:])
    while f"{y}{mo:02d}" <= last:  # months without a video keep their place, empty
        span.append(f"{y}{mo:02d}")
        y, mo = (y, mo + 1) if mo < 12 else (y + 1, 1)
    enough = 300  # seconds a member must speak in a month for its shares to mean something
    body.append('<h2>À quoi sert leur temps de parole, mois par mois</h2><p class="intro">Pour chaque membre et chaque mois, son temps de '
                'parole réparti selon la fonction du passage. Chaque colonne fait 100 % : on y lit la part du commentaire d’extraits face à '
                'l’analyse propre, pas le volume de parole. Un mois reste vide quand le membre y parle moins de cinq minutes ; survoler une '
                'colonne donne les durées.</p><p class="legend">'
                + "".join(f'<span><i style="background:{c}"></i>{E(label)}</span>' for _, label, c in kinds) + "</p>")
    W, H, L, R, T, B = 1000, 150, 54, 8, 10, 30
    step = (W - L - R) / len(span)
    wide = max(2.0, min(22.0, step - 2))
    for e in team:
        per = e["speech"].get("seconds_by_function_by_month", {})
        svg = [f'<svg class="plot" viewBox="0 0 {W} {H}" role="img" aria-label="Répartition du temps de parole de {E(e["name"])} par fonction, mois par mois">']
        for t in (0, .5, 1):
            ty = H - B - t * (H - T - B)
            svg.append(f'<line class="{"axis" if not t else "grid"}" x1="{L}" x2="{W - R}" y1="{ty:.1f}" y2="{ty:.1f}"/>'
                       f'<text class="tick" x="{L - 8}" y="{ty + 4:.1f}" text-anchor="end">{t * 100:.0f} %</text>')
        shown = 0
        for i, k in enumerate(span):
            if k[4:] == "01" or i == 0:
                svg.append(f'<text class="tick" x="{L + step * i:.1f}" y="{H - 4}">{k[:4]}</text>')
            if k[4:] == "01" and i:
                svg.append(f'<line class="grid" x1="{L + step * i:.1f}" x2="{L + step * i:.1f}" y1="{H - B}" y2="{H - B + 16}"/>')
            f = per.get(k, {})
            spent = {"commentary": f.get("commentary", 0), "development": f.get("development", 0), "promo": f.get("promo", 0)}
            spent["other"] = sum(f.values()) - sum(spent.values())
            whole = sum(spent.values())
            month = f"{MONTHS[int(k[4:]) - 1]} {k[:4]}"
            if whole < enough:
                if whole:
                    svg.append(f'<rect x="{L + step * i:.1f}" y="{T}" width="{step:.1f}" height="{H - T - B}" fill="transparent">'
                               f'<title>{E(e["name"])}, {E(month)} : {clock(whole)} de parole, trop peu pour une répartition</title></rect>')
                continue
            shown += 1
            tip = f'{e["name"]}, {month} : ' + ", ".join(f"{label} {spent[key] / whole:.0%} ({clock(spent[key])})" for key, label, _ in kinds if spent[key] >= 1)
            x, top = L + step * i + (step - wide) / 2, H - B
            for key, label, c in kinds:
                h = spent[key] / whole * (H - T - B)
                if h >= 0.5:
                    svg.append(f'<rect x="{x:.1f}" y="{top - h + (1 if h > 3 else 0):.1f}" width="{wide:.1f}" height="{max(h - (1 if h > 3 else 0), 0.5):.1f}" style="fill:{c}"/>')
                top -= h
            svg.append(f'<rect x="{L + step * i:.1f}" y="{T}" width="{step:.1f}" height="{H - T - B}" fill="transparent"><title>{E(tip)}</title></rect>')
        svg.append("</svg>")
        if shown:
            body.append(f'<div class="card"><h3>{dot(e)}{E(e["name"])}</h3>' + "".join(svg) + "</div>")
    body.append('<h2>Qui ils défendent et attaquent, mois par mois</h2><p class="intro">Pour chaque membre, ses dix cibles les plus '
                'commentées. Chaque case donne le score du mois, de −1 (que des rejets) à +1 (que des soutiens), une critique d’allié '
                'comptant −0,5. On y cherche les changements de ton. Un mois avec moins de trois affirmations n’a pas de score ; survoler '
                'une case donne le détail.</p>')
    # --- likes and dislikes over time
    months = {}
    for v in videos:
        months[v["date"][:6]] = months.get(v["date"][:6], 0) + 1
    for e in team:
        seen = {}
        for r in e["claims_by"]:
            for a in r["about"]:
                if a["kind"] == "entities" and a["id"] != e["id"]:
                    seen.setdefault((a["id"], a["name"]), []).append({"position": a["position"], "month": r["date"][:6]})
        rows = [(f'<a class="dvn" href="entity_{E(i)}.html" title="{E(name)}">{E(name)}</a>',
                 {m: tally([x for x in claims if x["month"] == m]) for m in months},
                 f'<b>{len(claims)}</b> affirm. · ' + f'{tally(claims)["net"]:+.1f}'.replace(".", ",").replace("-", "−"))
                for (i, name), claims in sorted(seen.items(), key=lambda kv: -len(kv[1]))[:10]]
        body.append(f'<div class="card"><h3>{dot(e)}{E(e["name"])}</h3>' + mood_grid(months, rows) + "</div>")

    body.append(mark("tab-tone"))
    said = {e["id"]: e["claims_by"] for e in team}
    mock = {i: 100 * sum(r["tone"] == "mocking" for r in rows) / max(len(rows), 1) for i, rows in said.items()}
    argued = {i: 100 * sum(r["justification"] == "developed" for r in rows) / max(len(rows), 1) for i, rows in said.items()}
    bare = {i: 100 * sum(r["justification"] == "none" for r in rows) / max(len(rows), 1) for i, rows in said.items()}
    body.append('<h2>Qui se moque le plus ?</h2><p class="intro">La part des affirmations de chacun dites sur le ton de la moquerie : '
                'ironie, caricature, imitation, surnoms.</p>'
                + bars(mock, lambda e: f'<b>{mock[e["id"]]:.0f} %</b> moqueuses', lambda e: f'{mock[e["id"]]:.0f} % de ses affirmations sont moqueuses')
                + '<h2>Qui argumente le plus ?</h2><p class="intro">La part des affirmations appuyées sur un raisonnement développé : '
                'plusieurs étapes, des faits, des chiffres ou une comparaison menée jusqu’au bout. À droite, la part de celles qui sont '
                'posées sans aucune justification.</p>'
                + bars(argued, lambda e: f'<b>{argued[e["id"]]:.0f} %</b> · {bare[e["id"]]:.0f} % sans',
                       lambda e: f'{argued[e["id"]]:.0f} % développées, {bare[e["id"]]:.0f} % sans justification')
                + '<h2>De qui se moque-t-on ?</h2><p class="intro">Pour chaque membre, les cibles de ses affirmations moqueuses.</p>')
    for e in team:
        laughed, all_about = {}, {}
        for r in e["claims_by"]:
            for a in r["about"]:
                if a["kind"] == "entities" and a["id"] != e["id"]:
                    all_about[a["id"]] = all_about.get(a["id"], 0) + 1
                    if r["tone"] == "mocking":
                        laughed[a["id"]] = (laughed.get(a["id"], (0, ""))[0] + 1, a["name"])
        chips = "".join(f'<a class="chip" href="entity_{E(i)}.html" title="{n} affirmations moqueuses sur {all_about[i]}">{E(name)} ×{n}</a>'
                        for i, (n, name) in sorted(laughed.items(), key=lambda kv: -kv[1][0])[:8])
        body.append(f'<div class="hrow wide"><span class="hname">{dot(e)}{E(e["name"])}</span><span class="chips" style="margin:0">'
                    f'{chips or "—"}</span><span></span></div>')

    # --- disagreements inside the team
    body.append(mark("tab-clash"))
    views = {}  # target id -> {member id: counts}
    for e in team:
        for r in e["claims_by"]:
            for a in r["about"]:
                if a["kind"] == "entities" and a["id"] != e["id"]:
                    v = views.setdefault(a["id"], {"name": a["name"], "by": {}}).setdefault("by", {}).setdefault(e["id"], {"n": 0, "net": 0.0, "claims": []})
                    v["n"] += 1
                    v["net"] += {"support": 1, "oppose": -1, "criticism": -0.5}.get(a["position"], 0)
                    v["claims"].append((r, a["position"]))
    clash_min = min(15, max(3, len(agg["videos"]) // 20))  # claims a member must make about a target to be placed on it
    clashes = []
    for target, v in views.items():
        scores = {m: x["net"] / x["n"] for m, x in v["by"].items() if x["n"] >= clash_min}
        if len(scores) >= 2:
            clashes.append((max(scores.values()) - min(scores.values()), target, v, scores))
    clashes.sort(key=lambda c: -c[0])
    body.append('<p class="legend">' + "".join(f"<span>{dot(e)}{E(e['name'])}</span>" for e in team) + "</p>"
                '<div class="dp head small"><span></span><span class="dpt"><span>contre</span><span>partagé</span><span>pour</span></span><span></span></div>')
    names = {e["id"]: e["name"] for e in team}
    clash_groups = [("pour", ("support",)), ("critiques d’allié", ("criticism",)), ("contre", ("oppose",)),
                    ("neutres ou partagées", ())]
    for gap, target, v, scores in clashes[:14]:
        dots = "".join(f'<i style="left:{50 + 50 * s:.1f}%;background:{colour[m]}" title="{E(names[m])} : {s:+.2f} sur {v["by"][m]["n"]} affirmations"></i>'
                       for m, s in scores.items())
        text = " · ".join(f"{E(names[m])} {s:+.1f}" for m, s in sorted(scores.items(), key=lambda kv: -kv[1]))
        facing = ""
        for m in sorted(scores, key=lambda m: -scores[m]):
            mine = sorted(v["by"][m]["claims"], key=lambda c: c[0]["date"], reverse=True)
            groups = [(label, [r for r, pos in mine if (pos in kinds if kinds else pos not in ("support", "criticism", "oppose"))])
                      for label, kinds in clash_groups]
            facing += (f'<p style="margin-top:10px"><span class="dot" style="background:{colour[m]}"></span><b>{E(names[m])}</b> '
                       f'<span class="small">{len(mine)} affirmations : '
                       + ", ".join(f"{len(rows)} {label}" for label, rows in groups if rows) + "</span></p>")
            for label, rows in groups[:3]:  # the claims that take a side; the neutral ones are only counted
                if not rows:
                    continue
                lines = "".join(f'<p>{E(r["claim"])} <span class="small">(<a href="{E(r["file"])}.html#{E(r["claim_id"])}">{E(day(r["date"]))}</a>)</span></p>'
                                for r in rows)
                facing += (f'<details class="sub"{" open" if len(rows) <= 6 else ""}><summary>{E(label)} ({len(rows)})</summary>{lines}</details>')
        body.append(f'<div class="dp"><a class="dvn" href="entity_{E(target)}.html">{E(v["name"])}</a><span class="dpt">{dots}</span>'
                    f'<span class="dvt">{text}</span></div>'
                    + (f'<details class="dpd"><summary>Leurs affirmations</summary><div class="detail tr">{facing}</div></details>' if facing else ""))
    if not clashes:
        body.append('<p class="small">Pas assez de cibles communes dans l’échantillon.</p>')

    # --- concepts each member uses
    body.append(mark("tab-topics"))
    uses = {}
    for e in team:
        for r in e["claims_by"]:
            for a in r["about"]:
                if a["kind"] == "concepts":
                    by = uses.setdefault(a["id"], {"name": a["name"], "by": {}})["by"]
                    by[e["id"]] = by.get(e["id"], 0) + 1
    for e in team:
        mine = sorted(((u["by"][e["id"]], i, u) for i, u in uses.items() if e["id"] in u["by"]), key=lambda x: -x[0])
        often = "".join(f'<a class="chip" href="concept_{E(i)}.html">{E(u["name"])} ×{n}</a>' for n, i, u in mine[:12])
        alone = "".join(f'<a class="chip" href="concept_{E(i)}.html">{E(u["name"])} ×{n}</a>' for n, i, u in mine if len(u["by"]) == 1 and n >= 2)
        body.append(f'<div class="card"><h3>{dot(e)}{E(e["name"])}</h3><p class="small" style="margin:8px 0 4px">Ses concepts les plus fréquents '
                    f'({len(mine)} au total)</p><div class="chips" style="margin:0">{often or "—"}</div>'
                    f'<p class="small" style="margin:10px 0 4px">Qu’il ou elle est seul·e à mobiliser dans l’équipe (au moins deux fois)</p>'
                    f'<div class="chips" style="margin:0">{alone or "—"}</div></div>')

    head, *parts = re.split(r"\x00(tab-[a-z]+)\x00", "".join(body))
    info = {
        "tab-presence": ("Présence et parole", f"Qui parle, combien, comment et pour quoi faire, sur les {len(videos)} vidéos de l’échantillon. Tout "
                         "est mesuré sur la transcription, où les voix sont reconnues automatiquement."),
        "tab-love": ("Amour et haine", "Qui chaque membre défend, et qui il ou elle attaque."),
        "tab-time": ("Dans le temps", "Comment chaque membre évolue : d’abord à quoi sert son temps de parole (commentaire d’extraits, "
                     "analyse propre, promotion), puis qui il ou elle défend et attaque, mois par mois."),
        "tab-tone": ("Registre", "Le ton et le degré d’argumentation des affirmations de chacun, tels que le modèle les a relevés. Le ton "
                     "par défaut de la chaîne est ironique : ces parts comparent les membres entre eux plus qu’elles ne mesurent une "
                     "quantité absolue."),
        "tab-clash": ("Désaccords", f"Les personnes et organisations dont au moins deux membres parlent ({clash_min} affirmations chacun au "
                      "minimum), rangées du plus grand écart au plus petit. Chaque point place un membre entre « contre » (−1) et "
                      "« pour » (+1) : la moyenne de ses affirmations, où un soutien vaut +1, un rejet −1, une critique d’allié −0,5 et le "
                      "reste 0. Un écart peut venir d’un vrai désaccord, de vidéos différentes sur des sujets différents, ou d’une position "
                      "mal relevée par le modèle : « Leurs affirmations » donne, pour chaque membre, toutes celles qui prennent parti, "
                      "rangées par position, pour juger."),
        "tab-topics": ("Sujets", "Les concepts sur lesquels portent les affirmations de chaque membre. Le nombre indique combien "
                       "d’affirmations ; le lien mène à la page du concept."),
    }
    chapters = [(key, info[key][0], info[key][1], content) for key, content in zip(parts[0::2], parts[1::2])]
    todo = ('<h2>À venir</h2><ul class="todo">'
            '<li>Les invités et les voix récurrentes des extraits.</li></ul>')
    emit(out_dir, "equipe.html", page("L’équipe", head + tabbed(chapters) + todo, "team"), encoding="utf-8")


def build_video(doc: dict, lines: list[dict] | None, canon: dict | None = None) -> str:
    canon = canon or {}

    def cross(local: str, kind: str, label: str) -> str:
        target = canon.get(local)
        if not target:
            return E(label)
        href = f"entity_{target}.html" if kind == "entities" else (f"concept_{target}.html" if kind == "concepts" else f"donnees.html#ev-{target}")
        return f'<a href="{E(href)}">{E(label)}</a>'

    video = doc["video"]
    vid = video["id"]

    def at(stamp: str) -> str:
        t = enrich.seconds_of(stamp)
        return (f'<a class="t" href="https://www.youtube.com/watch?v={E(vid)}&t={t or 0}s" '
                f'target="_blank" rel="noopener" title="ouvrir la vidéo à ce moment">{E(stamp)}</a>')

    # colour follows the speaker, in the order of the speakers list; the same everywhere on the page
    colour = {sp["speaker"]: f"var(--s{n + 1})" if n < SLOTS else "var(--s0)" for n, sp in enumerate(doc["speakers"])}

    def dot(who: str) -> str:
        return f'<span class="dot" style="background:{colour.get(who, "var(--s0)")}"></span>'

    problems: dict[str, list[str]] = {}
    general = []
    for p in doc["checks"]["links"] + doc["checks"]["problems"]:
        m = re.match(r"(?:claim |speaker )?([a-z]\d+): (.*)", p)
        (problems.setdefault(m.group(1), []) if m else general).append(m.group(2) if m else p)
    by_id = {item["id"]: item for f in ("entities", "events", "concepts", "claims", "references") for item in doc[f]}
    q, ts = doc["checks"]["quotes"], doc["checks"]["timestamps"]
    date = video.get("upload_date") or ""
    date = f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else date

    taught = sorted((c for c in doc["concepts"] if c["definition_source"] == "video" and c["definition"]),
                    key=lambda c: (-DEPTH_RANK[depth_of(c)], c["start"]))
    explained_box = ("" if not taught else
                     f'<div class="card"><p class="small" style="margin:0 0 6px"><b>Cette vidéo explique {len(taught)} concept(s).</b> '
                     'Le nom mène à l’explication, dans l’onglet Concepts.</p><div class="chips" style="margin:0">'
                     + "".join(f'<a class="chip" href="#{E(c["id"])}" title="{E(c["definition"])}"><i class="dot" style="background:var(--s1);opacity:{DEPTHS[depth_of(c)][1]}"></i>'
                               f'{E(c["name"])} · {E(c["start"])}' + (f' · {lasting(c.get("explanation_seconds") or 0)}' if DEPTH_RANK[depth_of(c)] >= 2 and c.get("explanation_seconds") else "")
                               + "</a>" for c in taught)
                     + '</div><p class="legend" style="margin:8px 0 0">' + "".join(
                         f'<span><i style="background:var(--s1);opacity:{o}"></i>{E(label)}</span>' for label, o in reversed(list(DEPTHS.values()))) + "</p>"
                     + "</div>")
    out = [f'<h1>{E(video.get("title") or vid)}</h1>',
           f'<p class="meta">{E(date)} · {clock(video.get("duration") or 0)} · '
           f'<a href="https://www.youtube.com/watch?v={E(vid)}" target="_blank" rel="noopener">voir sur YouTube</a> · '
           f'extrait par un modèle de langage à partir de la transcription « {E(doc["transcript_source"])} »</p>',
           f'<p>{E(doc["summary"])}</p>',
           ('<p class="meta" style="margin:4px 0" title="D’après le titre, le résumé et les concepts, comparés par un modèle de langue.">Vidéos proches par le sujet : </p>'
            '<ul class="small" style="margin:0 0 10px;padding-left:18px">'
            + "".join(f'<li><a href="{E(v["file"])}.html">{E(v["title"] or v["id"])}</a> ({E(day(v["date"]))})</li>' for v in VIDEO_NEAR[vid]) + "</ul>")
           if VIDEO_NEAR.get(vid) else "",
           explained_box,
           '<nav><a href="#speakers">Intervenants</a><a href="#segments">Segments</a><a href="#entities">Entités</a>'
           '<a href="#events">Événements</a><a href="#concepts">Concepts</a><a href="#references">Références</a>'
           + ('<a href="#forecasts">Pronostics</a>' if "forecasts" in doc else "") + '<a href="#checks">Vérifications</a></nav>']

    # --- speakers
    out.append('<h2 id="speakers">Intervenants</h2><table><tr><th>Intervenant</th><th>Présence</th><th>Catégorie</th>'
               '<th class="num">Temps de parole</th><th class="num">Part</th><th class="num">Tours de parole</th>'
               '<th class="num">Interjections</th><th class="num">Mots</th></tr>')
    for sp in doc["speakers"]:
        name = sp.get("name") or sp["speaker"]
        label = E(name) + (f' <span class="small">({E(sp["speaker"])})</span>' if name != sp["speaker"] else "")
        out.append(f'<tr><td>{dot(sp["speaker"])}{label}</td><td>{E(sp.get("presence", ""))}</td>'
                   f'<td>{E(sp.get("category", "").replace("_", " "))}</td>'
                   f'<td class="num">{clock(sp.get("seconds", 0))}</td><td class="num">{sp.get("share", 0):.0%}</td>'
                   f'<td class="num">{sp.get("turns", 0)}</td><td class="num">{sp.get("interjections", 0)}</td>'
                   f'<td class="num">{sp.get("words", 0):,}</td></tr>')
    out.append("</table>")

    # --- segments
    out.append('<h2 id="segments">Segments</h2>')
    for n, seg in enumerate(doc["segments"]):
        out.append(f'<section class="seg" id="{E(seg["id"])}">{at(seg["start"])}<h3>{E(seg["title"])}</h3>'
                   f'<span class="fn">{E(seg["function"])}</span><span class="small">{clock(seg["seconds"])}</span>'
                   f'<p style="margin:8px 0 0">{E(seg["summary"])}</p>')
        for w in problems.get(seg["id"], []):
            out.append(f'<p class="warn"><b>Vérification :</b> {E(w)}</p>')
        if seg["speakers"]:
            parts = "".join(
                f'<span style="flex:{max(s["seconds"], 0.01):.2f};background:{colour.get(s["speaker"], "var(--s0)")}" '
                f'title="{E(s["speaker"])}: {clock(s["seconds"])}, {s["share"]:.0%} de la parole, {s["turns"]} tour(s)"></span>'
                for s in seg["speakers"] if s["seconds"] > 0)
            names = ", ".join(f'{s["speaker"]} {s["share"]:.0%}' for s in seg["speakers"])
            out.append(f'<div class="bar" role="img" aria-label="Part de la parole : {E(names)}">{parts}</div><div class="who">'
                       + "".join(f'<span>{dot(s["speaker"])}{E(s["speaker"])} {s["share"]:.0%} · {s["turns"]} tour(s)</span>'
                                 for s in seg["speakers"] if s["share"] >= 0.02 or s["turns"]) + "</div>")
        if seg["claims"]:
            out.append('<ul class="claims">')
            for short in seg["claims"]:
                c = by_id[short["id"]]
                tags = f'{c["speaker_kind"]} · {c["tone"]} · justification : {c["justification"]}'
                about = "".join(f'<a class="chip" href="#{E(t["id"])}">{E(nm)} · {E(t["stance"])}{" (side: " + E(t["side"]) + ")" if t.get("side", "none") != "none" else ""}</a>' for t, nm in zip(c["about"], c["about_names"]))
                warns = "".join(f'<p class="warn"><b>Vérification :</b> {E(w)}</p>' for w in problems.get(c["id"], []))
                out.append(f'<li id="{E(c["id"])}">{at(c["start"])}{dot(c["speaker"])}<span class="sp">{E(c["speaker"] or "?")}</span>'
                           f'{E(c["claim"])}{warns}<details><summary>{E(tags)}</summary><div class="detail">'
                           + (f'<p><span class="k">Argument</span>{E(c["argument"])}</p>' if c["argument"] else "")
                           + f'<blockquote>{E(c["quote"])}</blockquote><p><span class="k">Porte sur</span>{about}</p></div></details></li>')
            out.append("</ul>")
        extra = [f'<a class="chip" href="#{E(r["id"])}">réf. : {E(r["target"])}</a>' for r in seg["references"]]
        extra += [f'<a class="chip" href="#{E(c["id"])}">concept : {E(c["name"])}</a>' for c in seg["concepts"]]
        extra += [f'<a class="chip" href="#{E(e["id"])}">événement : {E(e["name"])}</a>' for e in seg["events"]]
        if extra:
            out.append(f'<div class="chips">{"".join(extra)}</div>')
        if seg["mentions"]:
            out.append('<div class="chips"><span class="small">Nommés : </span>'
                       + "".join(f'<a class="chip" href="#{E(m["id"])}">{E(m["name"])} ×{m["count"]}</a>' for m in seg["mentions"][:12])
                       + "</div>")
        if lines:
            start = enrich.seconds_of(seg["start"]) or 0
            end = (enrich.seconds_of(doc["segments"][n + 1]["start"]) if n + 1 < len(doc["segments"]) else None) or 10 ** 9
            rows = "".join(
                f'<p>{at(enrich.stamp_of(ln["start"]))}'
                + (f'{dot(ln["speaker"])}<span class="sp">{E(ln["speaker"])}</span>' if ln["speaker"] else "")
                + f'{E(ln["text"])}</p>' for ln in lines if start <= ln["start"] < end)
            out.append(f'<details><summary>Transcription de ce segment</summary><div class="detail tr">{rows}</div></details>')
        out.append("</section>")

    # --- entities
    mentions, claims_about = {}, {}
    for seg in doc["segments"]:
        for m in seg["mentions"]:
            mentions[m["id"]] = mentions.get(m["id"], 0) + m["count"]
        for d in seg["discussed"]:
            claims_about[d["id"]] = claims_about.get(d["id"], 0) + d["claims"]
    out.append('<h2 id="entities">Entités</h2><table><tr><th>Nom</th><th>Type</th><th>Catégorie</th><th>Rôle dans cette vidéo</th>'
               '<th class="num">Affirmations à son sujet</th><th class="num">Fois nommé</th></tr>')
    for ent in sorted(doc["entities"], key=lambda e: -claims_about.get(e["id"], 0)):
        cat = "" if ent["category"] == "not_applicable" else ent["category"].replace("_", " ")
        alias = f'<div class="small">dans la transcription : {E(", ".join(ent["aliases_in_transcript"]))}</div>' if ent["aliases_in_transcript"] else ""
        out.append(f'<tr id="{E(ent["id"])}"><td>{cross(ent["id"], "entities", ent["name"])}{alias}</td><td>{E(ent["type"])}</td><td>{E(cat)}</td>'
                   f'<td>{E(ent["role"])}</td><td class="num">{claims_about.get(ent["id"], 0)}</td>'
                   f'<td class="num">{mentions.get(ent["id"], 0)}</td></tr>')
    out.append("</table>")

    out.append('<h2 id="events">Événements</h2><table><tr><th>Moment dans la vidéo</th><th>Événement</th><th>Date</th><th>Description</th>'
               '<th class="num">Claims about</th></tr>')
    for ev in doc["events"]:
        out.append(f'<tr id="{E(ev["id"])}"><td>{at(ev["start"])}</td><td>{cross(ev["id"], "events", ev["name"])}</td><td>{E(ev["date"])}</td>'
                   f'<td>{E(ev["description"])}</td><td class="num">{claims_about.get(ev["id"], 0)}</td></tr>')
    out.append("</table>")

    out.append('<h2 id="concepts">Concepts</h2><table><tr><th>Moment dans la vidéo</th><th>Concept</th><th>Définition</th>'
               '<th>Usage dans cette vidéo</th><th class="num">Affirmations à son sujet</th></tr>')
    for c in doc["concepts"]:
        out.append(f'<tr id="{E(c["id"])}"><td>{at(c["start"])}</td><td>{cross(c["id"], "concepts", c["name"])}</td>'
                   f'<td>{E(c["definition"])}<div class="small">{E(("explication " + DEPTHS[depth_of(c)][0] + (", " + lasting(c.get("explanation_seconds") or 0) if c.get("explanation_seconds") else "")) if c["definition_source"] == "video" else {"general_knowledge": "définition générale, non expliqué ici", "none": "non expliqué ici"}[c["definition_source"]])}</div></td><td>{E(c["usage"])}</td>'
                   f'<td class="num">{claims_about.get(c["id"], 0)}</td></tr>')
    out.append("</table>")

    out.append('<h2 id="references">Références</h2><table><tr><th>Moment dans la vidéo</th><th>Nature</th><th>Cible</th><th>Note</th></tr>')
    for r in doc["references"]:
        out.append(f'<tr id="{E(r["id"])}"><td>{at(r["start"])}</td><td>{E(r["kind"].replace("_", " "))}</td>'
                   f'<td>{E(r["target"])}</td><td>{E(r["note"])}</td></tr>')
    out.append("</table>")

    if "forecasts" in doc:
        out.append('<h2 id="forecasts">Pronostics</h2>' + ('<table><tr><th>Moment dans la vidéo</th><th>Qui</th><th>Pronostic</th>'
                   '<th>Échéance</th><th>Engagement</th></tr>' if doc["forecasts"] else '<p class="small">Aucun pronostic relevé dans cette vidéo.</p>'))
        for f in doc["forecasts"]:
            bears = ", ".join(cross(i, "entities" if i.startswith("e") else "events", n) for i, n in zip(f["about"], f.get("about_names", [])))
            out.append(f'<tr id="{E(f["id"])}"><td>{at(f["start"])}</td><td>{dot(f["speaker"])}{E(f["speaker"])}</td>'
                       f'<td>{E(f["forecast"])}<div class="small">« {E(f["quote"])} »</div>' + (f'<div class="small">porte sur : {bears}</div>' if bears else "")
                       + f'</td><td>{E(f["horizon"])}' + (f'<div class="small">{E(due_text(f["due"]))}</div>' if f["due"] else "")
                       + f'</td><td>{E(COMMITMENTS[f["commitment"]])}</td></tr>')
        out.append("</table>" if doc["forecasts"] else "")

    # --- checks
    out.append('<h2 id="checks">Vérifications</h2><div class="grid">'
               f'<div class="tile"><b>{q["verbatim"]} / {q["total"]}</b>citations retrouvées mot pour mot{f" (dont {q['abridged']} abrégées par […])" if q.get("abridged") else ""}</div>'
               f'<div class="tile"><b>{q["on_speaker_line"]} / {q["speaker_checked"]}</b>citations sur une ligne de l’auteur de l’affirmation</div>'
               f'<div class="tile"><b>{q["at_claim_time"]} / {q["verbatim"]}</b>citations au moment de leur affirmation</div>'
               f'<div class="tile"><b>{ts["valid"]} / {ts["total"]}</b>horodatages qui sont de vrais repères</div></div>')
    listed = [(i, w) for i, ws in problems.items() for w in ws]
    if listed or general:
        out.append("<table style=\"margin-top:14px\"><tr><th>Élément</th><th>Problème</th></tr>"
                   + "".join(f'<tr><td><a href="#{E(i)}">{E(i)}</a></td><td>{E(w)}</td></tr>' for i, w in listed)
                   + "".join(f"<tr><td></td><td>{E(w)}</td></tr>" for w in general) + "</table>")
    else:
        out.append('<p class="small">Aucun problème trouvé.</p>')
    # one tab per chapter; without JavaScript the chapters simply follow each other
    head, *chapters = re.split(r'(?=<h2 id="(?:speakers|segments|entities|events|concepts|references|forecasts|checks)")', "".join(out))
    tabs = ""
    for ch in chapters:
        name = re.match(r'<h2 id="([a-z]+)"', ch).group(1)
        title, rest = ch.split("</h2>", 1)
        tabs += f'<section class="tab" data-tab="{name}">{title}</h2><p class="intro">{E(INTRO[name])}</p>{rest}</section>'
    return page(video.get("title") or vid, head + tabs + TABS_JS)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", metavar="RUN")
    ap.add_argument("video_ids", nargs="*", metavar="VIDEO_ID")
    ap.add_argument("--out", type=Path, help="folder to write the site to (default data/07_browsing_tool/RUN)")
    ap.add_argument("--no-transcript", action="store_true", help="do not include the transcript text in the pages")
    args = ap.parse_args()
    src = ROOT / "data" / "04_enrichment_and_checks" / args.run
    if not src.is_dir():
        print(f"no such run: {src.relative_to(ROOT)} (run 04_enrichment_and_checks/enrich.py first)", file=sys.stderr)
        return 1
    out_dir = (args.out or ROOT / "data" / "07_browsing_tool" / args.run).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".nojekyll").touch()  # GitHub Pages: serve the files as they are
    rows, cards = [], []
    agg_path = ROOT / "data" / "06_cross_video" / args.run / "aggregate.json"
    canon_path = ROOT / "data" / "05_canonical_names" / args.run / "canon.json"
    agg = json.loads(agg_path.read_text(encoding="utf-8")) if agg_path.exists() else None
    links_path = agg_path.with_name("own_video_links.json")  # written by 06_cross_video/link_own_videos.py
    if agg and links_path.exists():
        agg["own_video_links"] = json.loads(links_path.read_text(encoding="utf-8"))
    spots_path = agg_path.with_name("video_map.json")  # written by 06_cross_video/embed_videos.py
    if agg and spots_path.exists():
        agg["video_map"] = json.loads(spots_path.read_text(encoding="utf-8"))["videos"]
        known = {v["id"]: v for v in agg["videos"]}
        VIDEO_NEAR.update({vid: [known[i] for i, sim in spot["near"] if i in known and sim >= NEAR_FROM][:5] for vid, spot in agg["video_map"].items()})
    verdicts_path = agg_path.with_name("forecasts.json")  # written by 06_cross_video/forecasts.py
    if agg and verdicts_path.exists():
        agg["forecast_verdicts"] = json.loads(verdicts_path.read_text(encoding="utf-8"))["forecasts"]
    canon_map = json.loads(canon_path.read_text(encoding="utf-8"))["map"] if agg and canon_path.exists() else {}
    for path in sorted(src.glob("*.json"), reverse=True):
        doc = json.loads(scrub(path.read_text(encoding="utf-8")))
        vid = doc["video"]["id"]
        if not args.video_ids or vid in args.video_ids:
            raw = ROOT / "data" / "03_extraction" / "extract" / args.run / path.name
            voices = json.loads(raw.read_text(encoding="utf-8")).get("voices", {}) if raw.exists() else {}
            lines = None if args.no_transcript else enrich.load_lines(vid, doc["transcript_source"], voices)
            emit(out_dir, f"{path.stem}.html", build_video(doc, lines, canon_map.get(vid)), encoding="utf-8")
            print(f"{vid}: {out_dir / (path.stem + '.html')}")
        about = {}
        for seg in doc["segments"]:
            for d in seg["discussed"]:
                if d["id"].startswith("e"):
                    about[d["id"]] = (about.get(d["id"], (0, ""))[0] + d["claims"], d["name"])
        local = canon_map.get(vid, {})
        cards.append({"file": path.stem, "title": doc["video"].get("title") or vid, "date": doc["video"].get("upload_date") or "",
                      "duration": doc["video"].get("duration") or 0, "summary": doc["summary"], "claims": len(doc["claims"]),
                      "functions": {fn: sum(s["seconds"] for s in doc["segments"] if s["function"] == fn)
                                    for fn in {s["function"] for s in doc["segments"]}},
                      "hosts": [s.get("name") or s["speaker"] for s in doc["speakers"] if s.get("presence") in ("host", "guest")],
                      "topics": [(name, f"entity_{local[i]}.html" if i in local else f"{path.stem}.html#{i}")
                                 for i, (n, name) in sorted(about.items(), key=lambda kv: -kv[1][0])[:5]]})
        q = doc["checks"]["quotes"]
        n_problems = len(doc["checks"]["problems"]) + len(doc["checks"]["links"])
        date = doc["video"].get("upload_date") or ""
        rows.append(f'<tr><td class="num">{E(date[:4] + "-" + date[4:6] + "-" + date[6:]) if len(date) == 8 else E(date)}</td>'
                    f'<td><a href="{E(path.stem)}.html">{E(doc["video"].get("title") or vid)}</a></td>'
                    f'<td class="num">{clock(doc["video"].get("duration") or 0)}</td>'
                    f'<td>{E(", ".join(s.get("name") or s["speaker"] for s in doc["speakers"] if s.get("presence") in ("host", "guest")))}</td>'
                    f'<td class="num">{len(doc["segments"])}</td><td class="num">{len(doc["claims"])}</td>'
                    f'<td class="num">{q["verbatim"]} / {q["total"]}</td><td class="num">{n_problems}</td></tr>')
    videos_table = ("<table><tr><th class=\"num\">Date</th><th>Vidéo</th><th class=\"num\">Durée</th><th>Animateurs et invités</th>"
                    "<th class=\"num\">Segments</th><th class=\"num\">Affirmations</th><th class=\"num\">Citations mot pour mot</th>"
                    "<th class=\"num\">Problèmes</th></tr>" + "".join(rows) + "</table>")
    if agg:
        agg["durations"] = {c["file"]: c["duration"] for c in cards}  # for the share of a video spent explaining
    build_channel(agg, cards, out_dir)
    build_team(agg, out_dir)
    build_entities(agg, out_dir)
    build_references(agg, out_dir)
    build_concepts(agg, out_dir)
    build_forecasts(agg, out_dir)
    for old in out_dir.glob("*.html"):  # pages of earlier versions: old menu entries, and pages now filed in folders
        if old.name in ("videos.html", "glossary.html", "entities.html", "timeline.html") or placed(old.name) != old.name:
            old.unlink()
    if agg:
        build_cross(agg, out_dir, args.run, videos_table)
        for folder in ("entite", "concept"):  # pages of names merged into another since the last build
            for old in (out_dir / folder).glob("*.html"):
                if f"{folder}/{old.name}" not in WRITTEN:
                    old.unlink()
    else:
        emit(out_dir, "donnees.html", page("Données", data_head(args.run, len(rows)) + videos_table, "data"))
    print(f"index: {out_dir / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
