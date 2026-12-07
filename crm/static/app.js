'use strict';
/* Parlato CRM browser app. Plain JavaScript, no libraries, no build step.
   Screens are generated from the schema the server sends (see schema.py). */

const PAGE = 100;
const RANGES = { properties: ['units'] };
// Which link a quick "Log activity" / "Add task" button uses, per table.
const QUICK = {
  properties: { activities: 'activity_building', tasks: 'task_building' },
  contacts: { activities: 'activity_contact', tasks: 'task_contact' },
  pipeline: { activities: 'activity_deal', tasks: 'task_deal' },
  dealflow: { tasks: 'task_dealflow' },
};
const BUCKETS = ['Overdue', 'Today', 'This week', 'Upcoming', 'No date', 'Done'];

let META = null;
const views = {};
let drawerStack = [];
let reloadList = () => {};

// ---------------------------------------------------------------- helpers

const $ = (sel, el = document) => el.querySelector(sel);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k in el) el[k] = v;
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
  return el;
}

// Replace an element's children. Accepts nested arrays and skips empty values.
function fill(el, ...kids) {
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false));
}

async function api(method, path, body) {
  const opts = { method };
  if (method !== 'GET') {
    opts.headers = { 'Content-Type': 'application/json' };
    opts.body = JSON.stringify(body || {});
  }
  let res, data;
  try {
    res = await fetch('/api/' + path, opts);
    data = await res.json();
  } catch (e) {
    toast('Cannot reach the CRM. Is server.py still running?');
    throw e;
  }
  if (!res.ok) {
    toast(data.error || 'Request failed');
    throw new Error(data.error);
  }
  return data;
}

let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2600);
}

const ent = (e) => META.entities[e];
const fieldOf = (e, key) => ent(e).fields.find((f) => f.key === key);
const relOf = (key) => META.relations.find((r) => r.key === key);
const otherOf = (rel, e) => (rel.a === e ? rel.b : rel.a);
const relLabel = (rel, e) => (rel.a === e ? rel.a_label : rel.b_label);
const firstLink = (row, rel) => ((row._links || {})[rel] || [])[0];

function parseDate(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
}
function isoPlus(days) {
  const d = parseDate(META.today);
  d.setDate(d.getDate() + days);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function fmt(type, v) {
  if (v == null || v === '') return '';
  if (type === 'money') return '$' + Math.round(v).toLocaleString('en-US');
  if (type === 'num') return Number(v).toLocaleString('en-US');
  if (type === 'pct') return Number(v).toLocaleString('en-US') + '%';
  if (type === 'bool') return v ? 'Yes' : '';
  if (type === 'date') {
    return parseDate(v).toLocaleDateString('en-US',
      { month: 'short', day: 'numeric', year: 'numeric' });
  }
  return String(v);
}

const COMPUTED = {
  per_door: (r) => (r.last_sale_price && r.units ? r.last_sale_price / r.units : null),
  per_sf: (r) => (r.last_sale_price && r.rsf ? Math.ceil(r.last_sale_price / r.rsf) : null),
  list_per_unit: (r) => {
    const b = firstLink(r, 'building');
    return r.list_price && b && b.units ? r.list_price / b.units : null;
  },
  fee: (r) => (r.list_price != null ? r.list_price * META.fee_rate : null),
};

function colDef(entity, col) {
  if (col[0] === '@') {
    const rel = relOf(col.slice(1));
    return { kind: 'link', rel: rel.key, label: relLabel(rel, entity), type: 'text' };
  }
  if (col.includes('.')) {
    const [rk, fk] = col.split('.');
    const f = fieldOf(otherOf(relOf(rk), entity), fk);
    return { kind: 'mirror', rel: rk, key: fk, label: f.label, type: f.type };
  }
  const f = fieldOf(entity, col);
  if (f) return { kind: 'field', key: col, f, label: f.label, type: f.type };
  const c = ent(entity).computed.find((x) => x.key === col);
  return { kind: 'computed', key: col, label: c.label, type: c.type };
}

function taskBucket(t) {
  if (t.status === 'Done') return 'Done';
  if (!t.due_date) return 'No date';
  if (t.due_date < META.today) return 'Overdue';
  if (t.due_date === META.today) return 'Today';
  return t.due_date <= isoPlus(7) ? 'This week' : 'Upcoming';
}

async function refreshMeta() {
  META = await api('GET', 'meta');
  renderNav();
}

// A select that also lets you type a value that is not on the list yet.
function selectInput(f, value, onchange, attrs) {
  const opts = [...(f.options || [])];
  if (value && !opts.includes(value)) opts.push(value);
  const sel = h('select', attrs,
    h('option', { value: '' }, ''),
    opts.map((o) => h('option', { value: o, selected: o === value }, o)),
    h('option', { value: '\u0000new' }, 'Add new...'));
  sel.addEventListener('click', (e) => e.stopPropagation());
  sel.addEventListener('change', async () => {
    let v = sel.value;
    if (v === '\u0000new') {
      const r = await ask(`New ${f.label.toLowerCase()}`, [{ key: 'v', label: f.label }]);
      v = r && r.v ? r.v.trim() : null;
      if (!v) { sel.value = value || ''; return; }
      sel.insertBefore(h('option', { value: v }, v), sel.lastChild);
      sel.value = v;
    }
    value = v;
    onchange(v || null);
  });
  return sel;
}

// Small form in a dialog. Resolves to {key: value} or null if cancelled.
function ask(title, fields, okLabel = 'Save') {
  const dlg = $('#dialog');
  return new Promise((resolve) => {
    const inputs = {};
    const form = h('form', { method: 'dialog' },
      h('h2', null, title),
      fields.map((f, i) => {
        const id = 'ask-' + f.key;
        inputs[f.key] = f.options
          ? h('select', { id },
            h('option', { value: '' }, ''),
            f.options.map((o) => h('option', { value: o, selected: o === f.value }, o)))
          : h('input', { id, type: f.type || 'text', value: f.value || '',
            required: !!f.required, autofocus: i === 0 });
        let hints = null;
        if (f.suggest) {  // free text, with existing values offered as you type
          hints = h('datalist', { id: id + '-list' }, f.suggest.map((o) => h('option', { value: o })));
          inputs[f.key].setAttribute('list', id + '-list');
          inputs[f.key].setAttribute('autocomplete', 'off');
        }
        return h('div', { class: 'fld' }, h('label', { htmlFor: id }, f.label), inputs[f.key], hints);
      }),
      h('div', { class: 'row' },
        h('button', { class: 'btn quiet', type: 'button', onclick: () => dlg.close('no') }, 'Cancel'),
        h('button', { class: 'btn primary', type: 'submit' }, okLabel)));
    fill(dlg, form);
    dlg.returnValue = '';
    dlg.onclose = () => {
      if (dlg.returnValue === 'no') return resolve(null);
      const out = {};
      for (const k of Object.keys(inputs)) out[k] = inputs[k].value;
      resolve(out);
    };
    dlg.oncancel = () => { dlg.returnValue = 'no'; };
    dlg.showModal();
  });
}

async function newRecord(entity, preset = {}, links = {}) {
  const e = ent(entity);
  const fields = [{ key: 'name', label: 'Name', value: preset.name, required: true }];
  const grp = fieldOf(entity, 'grp');
  const v = views[entity];
  if (grp) {
    fields.push({ key: 'grp', label: grp.label, options: grp.options,
      value: preset.grp || (v && v.f.grp !== '(blank)' ? v.f.grp : '') });
  }
  const r = await ask(`New ${e.singular.toLowerCase()}`, fields, 'Create');
  if (!r || !r.name.trim()) return;
  const d = await api('POST', 'record/' + entity, { ...preset, ...r, _links: links });
  await refreshMeta();
  reloadList();
  openDrawer(entity, d.record.id);
}

// -------------------------------------------------------------------- nav

function renderNav() {
  const cur = (location.hash.split('/')[1] || 'home');
  fill($('#nav-links'), 
    h('a', { href: '#/home', class: cur === 'home' ? 'on' : '' }, 'Home'),
    Object.entries(META.entities).map(([key, e]) =>
      h('a', { href: '#/' + key, class: cur === key ? 'on' : '' },
        h('span', null, e.label), h('span', { class: 'n' }, e.count.toLocaleString('en-US')))));
}

function route() {
  const name = location.hash.split('/')[1] || 'home';
  renderNav();
  reloadList = () => {};
  if (name === 'calls' && location.hash.split('/')[2] === 'work') renderCallMode();
  else if (META.entities[name]) renderList(name);
  else renderHome();
  $('#main').focus({ preventScroll: true });
}

// ------------------------------------------------------------------- home

function miniTable(heads, rows, empty) {
  if (!rows.length) return h('p', { class: 'muted' }, empty);
  return h('table', null,
    h('thead', null, h('tr', null, heads.map((x) => h('th', { class: x.r ? 'r' : '' }, x.label)))),
    h('tbody', null, rows));
}

async function renderHome() {
  const main = $('#main');
  const d = await api('GET', 'dashboard');
  reloadList = renderHome;
  const tile = (n, label, href) =>
    h('a', { class: 'tile', href }, h('b', null, n.toLocaleString('en-US')),
      h('span', { class: 'caps' }, label));
  const names = (row, rel) => ((row._links || {})[rel] || []).map((x) => x.name).join(', ');
  const day = new Date().toLocaleDateString('en-US',
    { weekday: 'long', month: 'long', day: 'numeric' });
  fill(main, 
    h('div', { class: 'head' }, h('div', { class: 'head-row' },
      h('h1', null, 'Today'), h('span', { class: 'count' }, day))),
    h('div', { class: 'pad' },
      h('div', { class: 'tiles' },
        tile(d.tasks_overdue, 'Tasks overdue', '#/tasks'),
        tile(d.tasks_today, 'Tasks due today', '#/tasks'),
        tile(d.calls_due, 'Call follow-ups due', '#/calls'),
        tile(d.counts.properties, 'Properties', '#/properties'),
        tile(d.counts.contacts, 'Contacts', '#/contacts'),
        tile(d.counts.pipeline, 'Pipeline deals', '#/pipeline')),
      h('div', { class: 'cols' },
        h('section', null, h('h2', null, 'Tasks due this week'),
          miniTable([{ label: 'Task' }, { label: 'Due' }, { label: 'For' }],
            d.tasks.map((t) => h('tr', { onclick: () => openDrawer('tasks', t.id) },
              h('td', { class: 'name' }, t.name),
              h('td', null, h('span', { class: t.due_date < META.today ? 'late' : '' },
                fmt('date', t.due_date))),
              h('td', null, names(t, 'task_building') || names(t, 'task_contact')))),
            'Nothing due in the next 7 days.')),
        h('section', null, h('h2', null, 'Call follow-ups due'),
          miniTable([{ label: 'Call' }, { label: 'List' }, { label: 'Follow-up' }],
            d.calls.map((c) => h('tr', { onclick: () => openDrawer('calls', c.id) },
              h('td', { class: 'name' }, c.name), h('td', null, c.grp || ''),
              h('td', null, fmt('date', c.next_follow_up)))),
            'No call follow-ups are due.')),
        h('section', null, h('h2', null, 'Pipeline by stage'),
          miniTable([{ label: 'Stage' }, { label: 'Deals', r: 1 },
            { label: 'List price', r: 1 }, { label: 'Valuation', r: 1 }],
          d.pipeline.map((p) => h('tr', { onclick: () => { location.hash = '#/pipeline'; } },
            h('td', { class: 'name' }, p.stage), h('td', { class: 'r' }, p.deals),
            h('td', { class: 'r' }, fmt('money', p.list_price)),
            h('td', { class: 'r' }, fmt('money', p.valuation)))),
          'No deals in the pipeline yet.')),
        h('section', null, h('h2', null, 'Recent activity'),
          miniTable([{ label: 'Activity' }, { label: 'Date' }, { label: 'Outcome' }],
            d.recent.map((a) => h('tr', { onclick: () => openDrawer('activities', a.id) },
              h('td', { class: 'name' }, a.name), h('td', null, fmt('date', a.date)),
              h('td', null, [a.type, a.outcome].filter(Boolean).join(', ')))),
            'No activity logged yet.')))));
}

// ------------------------------------------------------------------- list

function renderList(entity) {
  const e = ent(entity);
  const v = views[entity] || (views[entity] = {
    q: '', f: {}, min: {}, max: {}, sort: e.sort, offset: 0,
    mode: e.board ? 'board' : 'table', sel: new Set(), all: false,
  });
  const main = $('#main');
  const count = h('span', { class: 'count' });
  const body = h('div', { class: 'scroll' });
  const pager = h('div', { class: 'pager', hidden: true });
  const bar = h('div', { class: 'bulk', hidden: true });
  let timer;
  let last = { total: 0, rows: [] };
  const changed = () => { v.offset = 0; v.sel.clear(); v.all = false; load(); };
  // The current search and filters, in the form the server expects.
  const params = () => {
    const o = {};
    if (v.q) o.q = v.q;
    for (const [k, val] of Object.entries(v.f)) if (val) o['f.' + k] = val;
    for (const side of ['min', 'max']) {
      for (const [k, val] of Object.entries(v[side])) if (val) o[`${side}.${k}`] = val;
    }
    return o;
  };

  const search = h('input', { type: 'search', placeholder: `Search ${e.label.toLowerCase()}`,
    value: v.q, 'aria-label': 'Search',
    oninput: () => { clearTimeout(timer); timer = setTimeout(() => { v.q = search.value; changed(); }, 250); } });
  const filters = e.fields.filter((f) => f.filter).map((f) => {
    const sel = h('select', { 'aria-label': f.label, class: v.f[f.key] ? 'on' : '',
      onchange: () => { v.f[f.key] = sel.value; sel.className = sel.value ? 'on' : ''; changed(); } },
    h('option', { value: '' }, `${f.label}: all`),
    f.options.map((o) => h('option', { value: o, selected: v.f[f.key] === o }, o)),
    h('option', { value: '(blank)', selected: v.f[f.key] === '(blank)' }, '(blank)'));
    return sel;
  });
  const ranges = (RANGES[entity] || []).flatMap((key) => ['min', 'max'].map((side) => {
    const label = `${side === 'min' ? 'Min' : 'Max'} ${fieldOf(entity, key).label.toLowerCase()}`;
    const inp = h('input', { class: 'num', inputMode: 'numeric', placeholder: label,
      'aria-label': label, value: v[side][key] || '',
      onchange: () => { v[side][key] = inp.value.trim(); changed(); } });
    return inp;
  }));
  const modeBtn = e.board && h('button', { class: 'btn quiet', type: 'button',
    onclick: () => { v.mode = v.mode === 'board' ? 'table' : 'board'; renderList(entity); } },
  v.mode === 'board' ? 'Table view' : 'Board view');

  fill(main, 
    h('div', { class: 'head' },
      h('div', { class: 'head-row' }, h('h1', null, e.label), count,
        h('div', { class: 'actions' }, modeBtn,
          h('a', { class: 'btn quiet', href: `/api/export/${entity}.csv` }, 'Export CSV'),
          entity === 'calls' && h('a', { class: 'btn primary', href: '#/calls/work' }, 'Start calling'),
          h('button', { class: entity === 'calls' ? 'btn quiet' : 'btn primary', type: 'button',
            onclick: () => newRecord(entity, entity === 'activities'
              ? { date: META.today, type: 'Call' }
              : entity === 'tasks' ? { status: 'To Do', priority: 'Medium', source: 'Manual' } : {}) },
          `New ${e.singular.toLowerCase()}`))),
      h('div', { class: 'toolbar' }, search, filters, ranges)),
    bar, body, pager);

  const whole = entity === 'tasks' || v.mode === 'board';
  const selectable = !whole;

  // Actions on the ticked rows, or on everything that matches the filter.
  function renderBar() {
    const n = v.all ? last.total : v.sel.size;
    bar.hidden = !selectable || !n;
    if (bar.hidden) return;
    const recs = `${n.toLocaleString('en-US')} ${n === 1 ? 'record' : 'records'}`;
    const run = async (body, done) => {
      const target = v.all ? { filter: params() } : { ids: [...v.sel] };
      const r = await api('POST', 'bulk/' + entity, { ...target, ...body });
      v.sel.clear();
      v.all = false;
      toast(done(r));
      await refreshMeta();
      load();
    };
    const setSel = h('select', { 'aria-label': 'Change a field', onchange: async () => {
      const f = fieldOf(entity, setSel.value);
      setSel.value = '';
      if (!f) return;
      const r = await ask(`Set ${f.label.toLowerCase()} on ${recs}`,
        [f.type === 'date' ? { key: 'v', label: f.label, type: 'date' }
          : { key: 'v', label: `${f.label} (leave empty to clear)`, suggest: f.options || [] }], 'Apply');
      if (r) run({ action: 'set', values: { [f.key]: r.v || null } }, (x) => `${x.count.toLocaleString('en-US')} updated`);
    } },
    h('option', { value: '' }, 'Change a field...'),
    e.fields.filter((f) => f.type === 'select' || f.type === 'date')
      .map((f) => h('option', { value: f.key }, f.label)));
    fill(bar,
      h('b', null, `${n.toLocaleString('en-US')} selected`),
      !v.all && last.total > v.sel.size && h('button', { class: 'link', type: 'button',
        onclick: () => { v.all = true; load(); } },
      `Select all ${last.total.toLocaleString('en-US')} that match`),
      setSel,
      entity === 'properties' && h('button', { class: 'btn quiet', type: 'button', onclick: async () => {
        const r = await ask(`Add ${recs} to a call list`, [
          { key: 'list', label: 'Call list (pick one or type a new name)', required: true,
            suggest: fieldOf('calls', 'grp').options },
          { key: 'priority', label: 'Priority', options: fieldOf('calls', 'priority').options, value: 'Medium' }], 'Add');
        if (!r || !r.list.trim()) return;
        run({ action: 'call_list', list: r.list.trim(), priority: r.priority },
          (x) => `${x.count} added to ${r.list.trim()}` + (x.skipped ? `, ${x.skipped} already on it` : ''));
      } }, 'Add to call list'),
      h('button', { class: 'btn quiet danger', type: 'button', onclick: () => {
        if (confirm(`Delete ${recs}? This cannot be undone.`)) run({ action: 'delete' }, (x) => `${x.count} deleted`);
      } }, 'Delete'),
      h('button', { class: 'link', type: 'button',
        onclick: () => { v.sel.clear(); v.all = false; load(); } }, 'Clear selection'));
  }

  async function load() {
    const p = new URLSearchParams({ ...params(), sort: v.sort, limit: whole ? 1000 : PAGE,
      offset: whole ? 0 : v.offset });
    const d = await api('GET', `list/${entity}?${p}`);
    last = d;
    renderBar();
    count.textContent = `${d.total.toLocaleString('en-US')} ${d.total === 1 ? 'record' : 'records'}`;
    if (!d.rows.length) {
      const filtered = v.q || Object.values(v.f).some(Boolean);
      fill(body, h('div', { class: 'empty' },
        h('h2', null, filtered ? 'Nothing matches.' : `No ${e.label.toLowerCase()} yet.`),
        h('p', null, filtered ? 'Clear the search or filters to see more.'
          : `Use "New ${e.singular.toLowerCase()}" to add one. To bring in your monday data, run the importer described in README.md.`)));
      pager.hidden = true;
      return;
    }
    body.className = v.mode === 'board' ? 'board' : 'scroll';
    fill(body, ...(v.mode === 'board' ? board(entity, d.rows, load)
      : [table(entity, d.rows, v, load, selectable && renderBar)]));
    pager.hidden = whole || d.total <= PAGE;
    if (!pager.hidden) {
      const last = Math.min(v.offset + PAGE, d.total);
      fill(pager, 
        h('button', { class: 'btn quiet', disabled: v.offset === 0,
          onclick: () => { v.offset = Math.max(0, v.offset - PAGE); body.scrollTop = 0; load(); } }, 'Previous'),
        h('span', null, `${(v.offset + 1).toLocaleString('en-US')} to ${last.toLocaleString('en-US')} of ${d.total.toLocaleString('en-US')}`),
        h('button', { class: 'btn quiet', disabled: last >= d.total,
          onclick: () => { v.offset += PAGE; body.scrollTop = 0; load(); } }, 'Next'));
    }
  }
  reloadList = load;
  load();
}

function cell(entity, c, row, reload) {
  const right = ['num', 'money', 'pct'].includes(c.type) ? 'r' : '';
  if (c.kind === 'link') {
    const items = (row._links || {})[c.rel] || [];
    const total = (row._link_counts || {})[c.rel] || items.length;
    return h('td', { title: items.map((x) => x.name).join(', ') },
      items.slice(0, 3).map((x) => h('span', { class: 'chip' }, x.name)),
      total > 3 && `+${total - 3}`);
  }
  if (c.kind === 'mirror') {
    const first = firstLink(row, c.rel);
    return h('td', { class: right }, first ? fmt(c.type, first[c.key]) : '');
  }
  if (c.kind === 'computed') return h('td', { class: right }, fmt(c.type, COMPUTED[c.key](row)));
  const v = row[c.key];
  const save = async (val) => {
    await api('PATCH', `record/${entity}/${row.id}`, { [c.key]: val });
    refreshMeta();
    reload();
  };
  if (c.f.inline && c.type === 'select') return h('td', null, selectInput(c.f, v, save, { 'aria-label': c.label }));
  if (c.f.inline && c.type === 'date') {
    return h('td', null, h('input', { type: 'date', value: v || '', 'aria-label': c.label,
      class: entity !== 'activities' && v && v < META.today && row.status !== 'Done' ? 'late' : '',
      onclick: (ev) => ev.stopPropagation(), onchange: (ev) => save(ev.target.value || null) }));
  }
  if (c.type === 'bool') return h('td', null, v ? 'Yes' : '');
  const text = fmt(c.type, v);
  return h('td', { class: (c.key === 'name' ? 'name ' : '') + right,
    title: text.length > 30 ? text : null }, text);
}

function table(entity, rows, v, reload, onSel) {
  const cols = ent(entity).columns.map((c) => colDef(entity, c));
  const isTasks = entity === 'tasks';
  const open = drawerStack[drawerStack.length - 1];
  const tr = (row) => h('tr', {
    class: [isTasks && row.status === 'Done' ? 'done' : '',
      open && open.entity === entity && open.id === row.id ? 'open' : ''].join(' '),
    onclick: () => openDrawer(entity, row.id, true) },
  onSel && h('td', { class: 'pick', onclick: (ev) => ev.stopPropagation() },
    h('input', { type: 'checkbox', checked: v.all || v.sel.has(row.id),
      'aria-label': `Select ${row.name}`,
      onchange: (ev) => {
        if (v.all) { v.all = false; rows.forEach((r) => v.sel.add(r.id)); }
        if (ev.target.checked) v.sel.add(row.id); else v.sel.delete(row.id);
        syncAll();
        onSel();
      } })),
  isTasks && h('td', null, h('input', { type: 'checkbox', checked: row.status === 'Done',
    'aria-label': 'Done', onclick: (ev) => ev.stopPropagation(),
    onchange: async (ev) => {
      await api('PATCH', `record/tasks/${row.id}`, { status: ev.target.checked ? 'Done' : 'To Do' });
      reload();
    } })),
  cols.map((c) => cell(entity, c, row, reload)));

  let bodyRows;
  if (isTasks) {
    // Same buckets as the groups on the monday board, worked out from dates.
    const groups = Object.fromEntries(BUCKETS.map((b) => [b, []]));
    rows.forEach((r) => groups[taskBucket(r)].push(r));
    bodyRows = BUCKETS.filter((b) => groups[b].length).flatMap((b) => [
      h('tr', { class: 'bucket' }, h('td', { colSpan: cols.length + 1 }, `${b} (${groups[b].length})`)),
      ...groups[b].map(tr)]);
  } else bodyRows = rows.map(tr);

  const allBox = onSel && h('input', { type: 'checkbox', 'aria-label': 'Select every row on this page',
    onchange: () => {
      v.all = false;
      rows.forEach((r) => (allBox.checked ? v.sel.add(r.id) : v.sel.delete(r.id)));
      tbody.querySelectorAll('td.pick input').forEach((x) => { x.checked = allBox.checked; });
      onSel();
    } });
  const syncAll = () => { if (allBox) allBox.checked = rows.every((r) => v.all || v.sel.has(r.id)); };
  const tbody = h('tbody', null, bodyRows);
  syncAll();

  return h('table', null,
    h('thead', null, h('tr', null, onSel && h('th', { class: 'pick' }, allBox), isTasks && h('th', null, ''),
      cols.map((c) => {
        const sortable = c.kind === 'field';
        const dir = v.sort === c.key ? ' ↑' : v.sort === '-' + c.key ? ' ↓' : '';
        return h('th', { class: (sortable ? 'sortable ' : '') + (['num', 'money', 'pct'].includes(c.type) ? 'r' : ''),
          onclick: sortable && (() => { v.sort = v.sort === c.key ? '-' + c.key : c.key; v.offset = 0; reload(); }) },
        c.label + dir);
      }))),
    tbody);
}

function board(entity, rows, reload) {
  const grp = fieldOf(entity, 'grp');
  const lanes = [...grp.options];
  if (rows.some((r) => !r.grp)) lanes.push('');
  return lanes.map((stage) => {
    const cards = rows.filter((r) => (r.grp || '') === stage);
    const total = cards.reduce((s, r) => s + (r.list_price || 0), 0);
    const lane = h('div', { class: 'lane',
      ondragover: (ev) => { ev.preventDefault(); lane.classList.add('over'); },
      ondragleave: () => lane.classList.remove('over'),
      ondrop: async (ev) => {
        ev.preventDefault();
        lane.classList.remove('over');
        const id = ev.dataTransfer.getData('text/plain');
        if (!id) return;
        await api('PATCH', `record/${entity}/${id}`, { grp: stage || null });
        reload();
      } },
    h('h3', null, h('span', null, stage || `No ${grp.label.toLowerCase()}`), h('span', null, cards.length)),
    h('div', { class: 'sum' }, total ? fmt('money', total) : ' '),
    h('div', { class: 'cards' }, cards.map((r) => h('div', { class: 'card', draggable: true, tabIndex: 0,
      ondragstart: (ev) => ev.dataTransfer.setData('text/plain', String(r.id)),
      onclick: () => openDrawer(entity, r.id, true),
      onkeydown: (ev) => { if (ev.key === 'Enter') openDrawer(entity, r.id, true); } },
    h('b', null, r.name),
    r.status && h('span', null, r.status),
    r.list_price != null && h('span', null, `List ${fmt('money', r.list_price)}, fee ${fmt('money', COMPUTED.fee(r))}`),
    r.valuation != null && h('span', null, `Valuation ${fmt('money', r.valuation)}`)))));
    return lane;
  });
}

// ----------------------------------------------------------------- drawer

function closeDrawer() {
  drawerStack = [];
  $('#drawer').hidden = true;
  document.querySelectorAll('tr.open').forEach((x) => x.classList.remove('open'));
}

async function openDrawer(entity, id, fresh = false) {
  const d = await api('GET', `record/${entity}/${id}`);
  if (fresh) drawerStack = [];
  const top = drawerStack[drawerStack.length - 1];
  if (!top || top.entity !== entity || top.id !== id) drawerStack.push({ entity, id });
  const e = ent(entity);
  let rec = d.record;
  const drawer = $('#drawer');
  const again = () => openDrawer(entity, id);
  const outputs = {};
  const showComputed = () => (e.computed || []).forEach((c) => {
    outputs[c.key].textContent = fmt(c.type, COMPUTED[c.key](rec)) || 'Not available';
  });

  const save = async (key, value) => {
    const r = await api('PATCH', `record/${entity}/${id}`, { [key]: value });
    rec = r.record;
    toast('Saved');
    refreshMeta();
    reloadList();
    // These changes trigger automations, so show their results.
    if (key === 'listed' || key.startsWith('follow_up')) again();
    else showComputed();
  };

  const fieldRow = (f) => {
    const fid = 'f-' + f.key;
    const v = rec[f.key];
    if (f.type === 'bool') {
      return h('div', { class: 'fld check' },
        h('input', { type: 'checkbox', id: fid, checked: !!v,
          onchange: (ev) => save(f.key, ev.target.checked) }),
        h('label', { htmlFor: fid }, f.label));
    }
    let input;
    if (f.type === 'select') input = selectInput(f, v, (val) => save(f.key, val), { id: fid });
    else if (f.type === 'long') {
      input = h('textarea', { id: fid, value: v || '', onchange: (ev) => save(f.key, ev.target.value) });
    } else {
      const type = { date: 'date', phone: 'tel', email: 'email' }[f.type] || 'text';
      const numeric = ['num', 'money', 'pct'].includes(f.type);
      input = h('input', { id: fid, type, value: v == null ? '' : (numeric ? Number(v).toLocaleString('en-US') : v),
        inputMode: numeric ? 'decimal' : null,
        onchange: (ev) => save(f.key, ev.target.value).catch(() => { ev.target.value = v == null ? '' : v; }) });
    }
    const go = v && f.type === 'phone' ? h('a', { href: 'tel:' + String(v).replace(/[^\d+]/g, '') }, 'Call')
      : v && f.type === 'email' ? h('a', { href: 'mailto:' + v }, 'Email') : null;
    return h('div', { class: 'fld' + (f.type === 'long' ? ' wide' : '') },
      h('label', { htmlFor: fid }, f.label, go && ' ', go), input);
  };

  const relSection = (rel) => {
    const other = otherOf(rel, entity);
    const items = d.links[rel.key] || [];
    const pair = (oid) => (rel.a === entity ? { a_id: id, b_id: oid } : { a_id: oid, b_id: id });
    const results = h('div', { class: 'results', hidden: true });
    let timer;
    const input = h('input', { type: 'search', 'aria-label': `Link a ${ent(other).singular.toLowerCase()}`,
      placeholder: `Search ${ent(other).label.toLowerCase()} to link`,
      oninput: () => {
        clearTimeout(timer);
        timer = setTimeout(async () => {
          if (!input.value.trim()) { results.hidden = true; return; }
          const found = await api('GET', `search?entity=${other}&q=${encodeURIComponent(input.value)}`);
          results.hidden = false;
          fill(results, ...(found.length ? found.map((x) => h('button', { type: 'button',
            onclick: async () => {
              await api('POST', 'link', { rel: rel.key, ...pair(x.id) });
              reloadList();
              again();
            } }, h('b', null, x.name), h('span', null, x.sub))) : [h('button', { type: 'button', disabled: true }, 'No matches')]));
        }, 200);
      } });
    return h('div', { class: 'sec' },
      h('div', { class: 'caps' }, h('span', null, `${relLabel(rel, entity)} (${items.length})`),
        h('button', { class: 'link', type: 'button', onclick: () => newRecord(other,
          other === 'activities' ? { date: META.today }
            : other === 'tasks' ? { status: 'To Do', priority: 'Medium', source: 'Manual' } : {},
          { [rel.key]: [id] }) }, `New ${ent(other).singular.toLowerCase()}`)),
      items.map((x) => h('div', { class: 'rel' },
        h('button', { class: 'open', type: 'button', onclick: () => openDrawer(other, x.id) },
          h('b', null, x.name), h('span', null, x.sub)),
        h('button', { class: 'x', type: 'button', title: 'Remove link', 'aria-label': `Remove link to ${x.name}`,
          onclick: async () => {
            await api('POST', 'unlink', { rel: rel.key, ...pair(x.id) });
            reloadList();
            again();
          } }, '×'))),
      h('div', { class: 'add' }, input, results));
  };

  const quick = [];
  const q = QUICK[entity] || {};
  if (q.activities) {
    quick.push(h('button', { class: 'btn quiet', type: 'button',
      onclick: () => newRecord('activities', { name: rec.name, date: META.today, type: 'Call' },
        { [q.activities]: [id] }) }, 'Log activity'));
  }
  if (q.tasks) {
    quick.push(h('button', { class: 'btn quiet', type: 'button',
      onclick: () => newRecord('tasks', { name: `Follow up: ${rec.name}`, status: 'To Do',
        priority: 'Medium', source: 'Manual', due_date: META.today }, { [q.tasks]: [id] }) }, 'Add task'));
  }
  if (entity === 'calls') {
    const prop = (d.links.call_property || [])[0];
    quick.push(h('button', { class: 'btn quiet', type: 'button',
      onclick: () => newRecord('activities', { name: `Call: ${rec.name}`, date: META.today,
        type: 'Call', notes: rec.call_notes || '' },
      prop ? { activity_building: [prop.id] } : {}) }, 'Log call'));
  }

  const note = h('textarea', { 'aria-label': 'New note', placeholder: 'Add a note' });
  const extra = Object.entries(rec.extra || {});
  const title = h('input', { class: 'title', value: rec.name || '', 'aria-label': 'Name',
    onchange: () => save('name', title.value).catch(() => { title.value = rec.name; }) });

  fill(drawer, 
    h('div', { class: 'd-head' },
      h('div', { class: 'd-top' },
        drawerStack.length > 1 && h('button', { class: 'link', type: 'button', onclick: () => {
          drawerStack.pop();
          const prev = drawerStack[drawerStack.length - 1];
          openDrawer(prev.entity, prev.id);
        } }, 'Back'),
        h('span', { class: 'caps' }, e.singular),
        h('button', { class: 'x', type: 'button', 'aria-label': 'Close', onclick: closeDrawer }, '×')),
      title,
      quick.length ? h('div', { class: 'd-actions' }, quick) : null),
    h('div', { class: 'sec' }, h('div', { class: 'grid' },
      e.fields.filter((f) => f.key !== 'name').map(fieldRow),
      (e.computed || []).map((c) => h('div', { class: 'fld' },
        h('span', { class: 'lbl' }, c.label), outputs[c.key] = h('div', { class: 'ro' }))))),
    (d.related || []).map((g) => h('div', { class: 'sec' },
      h('div', { class: 'caps' }, `${g.label} (${g.items.length})`),
      g.items.length ? g.items.map((x) => h('div', { class: 'rel' },
        h('button', { class: 'open', type: 'button', onclick: () => openDrawer(x.entity, x.id) },
          h('b', null, x.name), h('span', null, x.sub)),
        x.phone && h('a', { class: 'btn quiet', href: 'tel:' + String(x.phone).replace(/[^\d+]/g, '') }, 'Call')))
        : h('p', { class: 'muted' }, 'Link an owner to the property to see who to call.'))),
    META.relations.filter((r) => r.a === entity || r.b === entity).map(relSection),
    h('div', { class: 'sec' }, h('div', { class: 'caps' }, `Notes (${d.comments.length})`),
      h('div', { class: 'note' }, note, h('button', { class: 'btn quiet', type: 'button',
        onclick: async () => {
          if (!note.value.trim()) return;
          await api('POST', 'comment', { entity, record_id: id, body: note.value });
          again();
        } }, 'Add note')),
      d.comments.map((c) => h('div', { class: 'cmt' },
        h('small', null, new Date(c.created_at).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }),
          h('button', { class: 'link', type: 'button', onclick: async () => {
            if (!confirm('Delete this note?')) return;
            await api('DELETE', 'comment/' + c.id);
            again();
          } }, 'Delete')),
        c.body))),
    extra.length ? h('div', { class: 'sec' }, h('details', null,
      h('summary', { class: 'caps' }, `Other imported columns (${extra.length})`),
      h('dl', { class: 'extra' }, extra.flatMap(([k, val]) => [h('dt', null, k), h('dd', null, String(val))])))) : null,
    h('div', { class: 'sec' },
      h('button', { class: 'btn quiet danger', type: 'button', onclick: async () => {
        if (!confirm(`Delete "${rec.name}"? This cannot be undone.`)) return;
        await api('DELETE', `record/${entity}/${id}`);
        drawerStack.pop();
        const prev = drawerStack[drawerStack.length - 1];
        if (prev) openDrawer(prev.entity, prev.id); else closeDrawer();
        await refreshMeta();
        reloadList();
      } }, `Delete ${e.singular.toLowerCase()}`),
      h('p', { class: 'muted' }, `Created ${fmt('date', (rec.created_at || '').slice(0, 10))}. Last changed ${fmt('date', (rec.updated_at || '').slice(0, 10))}.`)));
  showComputed();
  drawer.hidden = false;
  drawer.scrollTop = 0;
}

// ----------------------------------------------------------- search box
// One box that searches every table. Open with Ctrl+K, Cmd+K, or "/".

function openPalette() {
  const dlg = $('#palette');
  if (dlg.open) return;
  let items = [];
  let active = 0;
  let timer;
  let seq = 0;
  const list = h('div', { class: 'pal-list' });
  const input = h('input', { type: 'search', 'aria-label': 'Search everything',
    placeholder: 'Search everything: name, address, owner, phone' });
  const pick = (it) => { dlg.close(); it.go(); };
  const draw = () => {
    if (!items.length) return fill(list, h('p', { class: 'muted' }, 'Nothing found.'));
    let group = null;
    fill(list, items.flatMap((it, i) => {
      const btn = h('button', { type: 'button', class: i === active ? 'on' : '',
        onclick: () => pick(it), onmousemove: () => { if (active !== i) { active = i; draw(); } } },
      h('b', null, it.name), it.sub && h('span', null, it.sub));
      const out = it.group !== group ? [h('div', { class: 'caps' }, it.group), btn] : [btn];
      group = it.group;
      return out;
    }));
    const on = $('button.on', list);
    if (on) on.scrollIntoView({ block: 'nearest' });
  };
  const run = async () => {
    const q = input.value.trim();
    const mine = ++seq;
    const nav = [['home', 'Home'], ...Object.entries(META.entities).map(([k, e]) => [k, e.label])]
      .filter(([, label]) => !q || label.toLowerCase().includes(q.toLowerCase()))
      .map(([k, label]) => ({ group: 'Go to', name: label, go: () => { location.hash = '#/' + k; } }));
    const found = q ? (await api('GET', 'find?q=' + encodeURIComponent(q))).map((x) => ({
      group: ent(x.entity).label, name: x.name, sub: x.sub,
      go: () => openDrawer(x.entity, x.id, true) })) : [];
    if (mine !== seq) return;
    items = [...found, ...nav];
    active = 0;
    draw();
  };
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 150); });
  input.addEventListener('keydown', (ev) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
    if (step && items.length) {
      ev.preventDefault();
      active = (active + step + items.length) % items.length;
      draw();
    } else if (ev.key === 'Enter' && items[active]) {
      ev.preventDefault();
      pick(items[active]);
    }
  });
  fill(dlg, input, list,
    h('p', { class: 'pal-foot' }, 'Up and down arrows to move, Enter to open, Esc to close.'));
  dlg.onclick = (ev) => { if (ev.target === dlg) dlg.close(); };
  dlg.showModal();
  input.focus();
  run();
}

// -------------------------------------------------------------- call mode
// Work a call list one entry at a time: who to call, what you know, and one
// click to record how it went.

const CALL_RESULTS = ['No answer', 'Left voicemail', 'Connected', 'Interested', 'Call back', 'Not interested'];

async function renderCallMode() {
  const main = $('#main');
  const v = views.calls || { q: '', f: {} };
  const p = new URLSearchParams({ limit: 1000, sort: 'name' });
  if (v.q) p.set('q', v.q);
  for (const [k, val] of Object.entries(v.f)) if (val) p.set('f.' + k, val);
  const all = (await api('GET', `list/calls?${p}`)).rows;
  const due = (r) => !!r.next_follow_up && r.next_follow_up <= META.today;
  const rank = { High: 0, Medium: 1, Low: 2 };
  // Without a status filter: entries not called yet, plus follow-ups that are due.
  const queue = all.filter((r) => v.f.call_status || due(r)
    || (!r.next_follow_up && ['', 'To Call', 'Follow Up'].includes(r.call_status || '')))
    .sort((a, b) => (due(b) - due(a)) || ((rank[a.priority] ?? 1) - (rank[b.priority] ?? 1))
      || String(a.name).localeCompare(String(b.name)));
  const scope = [v.f.grp || 'All call lists', v.f.call_status, v.f.priority && `${v.f.priority} priority`,
    v.q && `matching "${v.q}"`].filter(Boolean).join(', ');
  const tally = {};
  let i = 0;

  const frame = (countText, ...content) => fill(main,
    h('div', { class: 'head' }, h('div', { class: 'head-row' },
      h('h1', null, 'Calling'), h('span', { class: 'count' }, countText),
      h('div', { class: 'actions' }, h('a', { class: 'btn quiet', href: '#/calls' }, 'Back to call lists')))),
    ...content);

  async function show() {
    if (i >= queue.length) {
      const done = Object.entries(tally);
      return frame(scope, h('div', { class: 'empty' },
        h('h2', null, queue.length ? 'List finished.' : 'Nothing to call right now.'),
        queue.length
          ? h('p', null, done.length ? done.map(([k, n]) => `${k}: ${n}`).join(', ') + '.' : 'No calls were logged.')
          : h('p', null, 'This shows entries marked To Call or Follow Up, and any with a follow-up date that has arrived. '
            + 'To build a list, tick properties on the Properties screen and choose "Add to call list".')));
    }
    const d = await api('GET', `record/calls/${queue[i].id}`);
    const rec = d.record;
    const link = (d.links.call_property || [])[0];
    const prop = link ? (await api('GET', `record/properties/${link.id}`)).record : null;
    const owners = ((d.related || [])[0] || { items: [] }).items;
    const join = (...xs) => xs.filter(Boolean).join(', ');
    const facts = prop ? [
      ['Address', join(prop.property_address, prop.city, [prop.state, prop.zip].filter(Boolean).join(' '))],
      ['County', prop.county],
      ['Units', fmt('num', prop.units)],
      ['Class', join(prop.class, prop.type)],
      ['Year built', prop.year_built],
      ['Last sale', join(fmt('date', prop.last_sale_date), fmt('money', prop.last_sale_price),
        COMPUTED.per_door(prop) && `${fmt('money', COMPUTED.per_door(prop))} per door`)],
      ['Owner of record', join(prop.owner_name_1, prop.owner_name_2)],
      ['Owner mailing address', join(prop.owner_address_1, prop.owner_city,
        [prop.owner_state, prop.owner_zip].filter(Boolean).join(' '))],
      ['Property notes', prop.notes],
    ].filter(([, val]) => val) : [];

    const notes = h('textarea', { id: 'cm-notes', placeholder: 'What was said' });
    const follow = h('input', { id: 'cm-follow', type: 'date', value: '' });
    const who = owners.length > 1 && h('select', { id: 'cm-who' },
      owners.map((o) => h('option', { value: o.id }, o.name)));
    const go = (step) => { i = Math.max(0, i + step); show(); };
    const log = async (result) => {
      if (result === 'Call back' && !follow.value) follow.value = isoPlus(7);
      await api('POST', `call/${rec.id}`, { result, notes: notes.value,
        next_follow_up: follow.value || null,
        contact_id: who ? Number(who.value) : owners[0] ? owners[0].id : null });
      tally[result] = (tally[result] || 0) + 1;
      toast(`Logged: ${result}` + (follow.value ? `, follow up ${fmt('date', follow.value)}` : ''));
      go(1);
    };

    frame(`${i + 1} of ${queue.length}, ${scope}`,
      h('div', { class: 'work' },
        h('section', null,
          h('div', { class: 'caps' }, join(rec.grp, rec.priority && `${rec.priority} priority`,
            rec.call_status, due(rec) && `follow-up due ${fmt('date', rec.next_follow_up)}`)),
          h('h2', { class: 'big' }, rec.name),
          owners.length ? owners.map((o) => h('div', { class: 'who' },
            h('button', { class: 'link', type: 'button', onclick: () => openDrawer('contacts', o.id, true) }, o.name),
            o.phone ? h('a', { class: 'phone', href: 'tel:' + String(o.phone).replace(/[^\d+]/g, '') }, o.phone)
              : h('span', { class: 'muted' }, 'No phone on file')))
            : h('p', { class: 'muted' }, prop
              ? 'No owner contact is linked to this property. Open the property to link one.'
              : 'No property is linked to this entry.'),
          facts.length ? h('dl', { class: 'facts' },
            facts.flatMap(([k, val]) => [h('dt', { class: 'caps' }, k), h('dd', null, val)])) : null,
          rec.call_notes && h('div', null, h('div', { class: 'caps' }, 'Earlier call notes'),
            h('p', { class: 'prior' }, rec.call_notes)),
          h('div', { class: 'd-actions' },
            prop && h('button', { class: 'btn quiet', type: 'button',
              onclick: () => openDrawer('properties', prop.id, true) }, 'Open property'),
            h('button', { class: 'btn quiet', type: 'button',
              onclick: () => openDrawer('calls', rec.id, true) }, 'Open call entry'))),
        h('section', { class: 'log' },
          h('div', { class: 'fld' }, h('label', { htmlFor: 'cm-notes' }, 'Notes from this call'), notes),
          who && h('div', { class: 'fld' }, h('label', { htmlFor: 'cm-who' }, 'Who you called'), who),
          h('div', { class: 'fld' }, h('label', { htmlFor: 'cm-follow' }, 'Next follow-up'),
            h('div', { class: 'quick' }, follow,
              [['Tomorrow', 1], ['1 week', 7], ['1 month', 30], ['3 months', 91]].map(([label, days]) =>
                h('button', { class: 'btn quiet', type: 'button',
                  onclick: () => { follow.value = isoPlus(days); } }, label)))),
          h('div', { class: 'caps' }, 'How did it go'),
          h('div', { class: 'results-grid' }, CALL_RESULTS.map((r) =>
            h('button', { class: 'btn', type: 'button', onclick: () => log(r) }, r))),
          h('div', { class: 'd-actions' },
            h('button', { class: 'btn quiet', type: 'button', disabled: i === 0, onclick: () => go(-1) }, 'Previous'),
            h('button', { class: 'btn quiet', type: 'button', onclick: () => go(1) }, 'Skip')))));
    $('#main .work').scrollTop = 0;
  }
  reloadList = show;
  show();
}

// ------------------------------------------------------------------ start

document.addEventListener('keydown', (ev) => {
  const busy = $('#dialog').open || $('#palette').open;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName);
  if (ev.key === 'Escape' && !busy && !$('#drawer').hidden) closeDrawer();
  else if (!busy && ((ev.key === 'k' && (ev.ctrlKey || ev.metaKey)) || (ev.key === '/' && !typing))) {
    ev.preventDefault();
    openPalette();
  }
});
$('#find').addEventListener('click', openPalette);
$('#backup').addEventListener('click', async () => {
  const r = await api('POST', 'backup');
  toast(`Backup saved: ${r.file}`);
});
window.addEventListener('hashchange', route);
refreshMeta().then(route);
