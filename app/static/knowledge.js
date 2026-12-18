'use strict';

const $ = selector => document.querySelector(selector);
const port = $('#port');
const input = $('input');
const historyStack = [];
let state = {q: input.value, depth: '1'};
let data, graph, request;
let zoom = 1;

function add(parent, tag, text = '', cls = '') {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = cls;
  parent.append(element);
  return element;
}

function button(parent, text, action) {
  const b = add(parent, 'button', text);
  b.type = 'button';
  b.onclick = action;
  return b;
}

function options(select, pairs, value) {
  select.replaceChildren(...pairs.map(([key, name]) => new Option(name, key)));
  select.value = value || '';
  select.hidden = pairs.length < 2;
}

function remember() {
  // History contains navigation parameters only. Back always checks the current session and snapshot.
  if (data) historyStack.push(state);
  $('#back').disabled = !historyStack.length;
}

function change(patch) {
  remember();
  state = {...state, ...patch};
  render();
}

function clearResult() {
  data = graph = null;
  $('#result').hidden = $('#relation').hidden = $('#year').hidden = $('#skip').hidden = true;
  $('#depth').hidden = false;
  for (const id of ['#nodes', '#lines', '#list', '#detail', '#record', '#relation', '#year', '#route']) {
    $(id).replaceChildren();
  }
}

function expired() {
  request?.abort();
  historyStack.length = 0;
  $('#back').disabled = true;
  $('dialog').close();
  $('#all').replaceChildren();
  clearResult();
  $('#status').textContent = '尚未登录或登录已失效。';
  add($('#status'), 'a', '回到问答页登录').href = '/';
}

async function fetchGraph(params, signal) {
  const response = await fetch('/api/kb/graph?' + new URLSearchParams(params), {signal});
  if (response.status === 401) return null;
  const body = await response.json();
  if (!response.ok) throw Error(typeof body.detail === 'string' ? body.detail : '服务暂时不可用。');
  return body;
}

async function search(next, back = false) {
  request?.abort();
  const {signal} = request = new AbortController();
  if (!back && (next.q !== state.q || next.depth !== state.depth || state.relation || state.year || state.focus)) remember();
  state = next;
  input.value = state.q;
  clearResult();
  zoom = 1;
  $('#back').disabled = !historyStack.length;
  for (const b of document.querySelectorAll('[data-depth]')) {
    b.setAttribute('aria-pressed', b.dataset.depth === state.depth);
  }
  for (const b of document.querySelectorAll('#samples button')) {
    if (b.textContent === state.q) b.setAttribute('aria-current', 'true');
    else b.removeAttribute('aria-current');
  }
  const status = $('#status');
  status.textContent = '正在查询…';
  if (!state.q) {
    status.textContent = '请输入术语或商品筛选条件。';
    return;
  }
  try {
    const result = await fetchGraph({q: state.q, depth: state.depth}, signal);
    if (signal.aborted) return;
    if (!result) return expired();
    data = result;
    render();
    if (back) $('#back').disabled ? input.focus() : $('#back').focus();
    else if (next.focusGraph) $('.node.selected')?.focus({preventScroll: true});
  } catch (error) {
    if (signal.aborted) return;
    clearResult();
    status.textContent = '查询失败，' + (error.name === 'Error' ? error.message : '请检查连接后重试。') + ' ';
    button(status, '重试', () => search(state));
  }
}

function lookup(q, depth = state.depth, focusGraph = false) {
  search({q, depth, focusGraph});
  window.scrollTo(0, 0);
}

$('form').onsubmit = event => {
  event.preventDefault();
  lookup(input.value.trim());
};
$('#depth').onclick = event => {
  if (event.target.dataset.depth) lookup(input.value.trim(), event.target.dataset.depth);
};
$('#back').onclick = () => search(historyStack.pop(), true);
$('#year').onchange = e => change({year: e.target.value, slug: '', focus: '', relation: ''});
$('#record').onchange = e => change({slug: e.target.value, focus: '', relation: ''});
$('#relation').onchange = e => change({relation: e.target.value, focus: ''});
for (const q of ['裙撑', '补货和再贩', 'JSK', 'AP 粉色 JSK', 'AP 2021年粉色 JSK', 'AP、IW 2021–2026年黑色或粉色 JSK']) {
  button($('#samples'), q, () => lookup(q));
}

$('#close').onclick = () => $('dialog').close();
$('#browse').onclick = async () => {
  const all = $('#all');
  const signal = request.signal;
  $('dialog').showModal();
  all.textContent = '正在获取词表…';
  try {
    const result = await fetchGraph({}, signal);
    if (signal.aborted) return;
    if (!result) return expired();
    all.textContent = result.terms.length ? '' : '词表为空。';
    for (const name of result.terms) button(all, name, () => {
      $('dialog').close();
      lookup(name);
    });
  } catch {
    if (!signal.aborted) all.textContent = '词表加载失败，请关闭后重试。';
  }
};

function source(parent, e) {
  if (!e) return add(parent, 'small', '接口未提供这条关系的单独来源。');
  const box = add(parent, 'div', '', 'source');
  const kind = {own_content: '自有知识库', third_party: '第三方档案'}[e.source_kind];
  add(box, 'strong', kind || e.source_kind || '来源未知');
  if (e.ref) add(box, 'div', e.ref);
  if (e.location) add(box, 'div', e.location);
  if (e.url?.startsWith('https://lolibrary.org/')) add(box, 'a', '查看原始档案 ↗').href = e.url;
}

function disclosure(parent, title) {
  const detail = add(parent, 'details');
  add(detail, 'summary', title);
  return detail;
}

function termGraph() {
  const nodes = data.nodes.map(n => ({
    ...n, origin: data.origins?.[n.id.includes(':') ? n.id : 'term:' + n.id]
  }));
  // Only shortest paths carry per-hop evidence. Do not borrow the opposite direction's citation.
  const paths = (data.paths || []).filter(p => p.path.length > 1).map(p => ({
    ...p, path: p.path.map((part, i) => i % 2 ? part : part.replace(/^term:/, ''))
  }));
  const evidence = new Map();
  for (const {path, evidence: hops} of paths) {
    evidence.set(JSON.stringify(path.slice(-3)), hops.at(-1));
  }
  const edges = data.edges.map(e => ({
    ...e, evidence: evidence.get(JSON.stringify([e.source, e.label, e.target])) || []
  }));
  return {nodes, edges, paths};
}

function productGraph(item) {
  const id = 'lolibrary:' + item.slug;
  const nodes = [{id, name: item.title, depth: 0, origin: item.evidence, item}];
  const edges = [];
  const missing = [];
  for (const {path, evidence} of item.paths) {
    const [key, label, value] = path;
    const sources = evidence.filter(e => e.ref === item.slug && e.location && e.review !== 'rejected');
    if (key !== id || !value || value === '未知' || !sources.length) {
      missing.push(label + (value && value !== '未知' ? '缺少可核验来源' : '未知'));
      continue;
    }
    const target = JSON.stringify([id, label, value]);
    nodes.push({id: target, name: value, depth: 1, field: label, origin: sources[0]});
    edges.push({source: id, target, label, evidence: sources});
  }
  return {nodes, edges, missing};
}

function render() {
  const status = $('#status');
  const products = Array.isArray(data.items);
  const notes = [];
  status.replaceChildren();
  if (data.truncated) notes.push('结果已截断，仅显示部分记录，请缩小查询范围。');
  if (data.message) notes.push(data.message);
  $('#depth').hidden = products;
  $('#picker').hidden = !products;
  if (products) {
    const years = [...new Set(data.items.map(i => i.year || '未知'))].sort();
    if (state.year && !years.includes(state.year)) years.push(state.year);
    options($('#year'), [['', '全部年份'], ...years.map(y => [y, y === '未知' ? '年份未知' : y + ' 年'])], state.year);
    const items = data.items.filter(i => !state.year || (i.year || '未知') === state.year);
    const item = items.find(i => i.slug === state.slug) || items[0];
    if (!item) {
      status.textContent = [...notes, '本地档案匹配 0 条。未命中不能证明未发售，请调整年份或配色。'].join(' ');
      $('#result').hidden = $('#skip').hidden = true;
      return;
    }
    state.slug = item.slug;
    $('#count').textContent = '当前 ' + items.length + ' 条 / 共 ' + data.total + ' 条档案';
    options($('#record'), items.map(i => [i.slug, (i.year || '年份未知') + ' · ' + i.title]), item.slug);
    graph = {...productGraph(item), items};
    if (graph.missing.length) notes.push(graph.missing.join('、') + '，未绘制相关连线。');
  } else {
    if (!data.nodes?.length) {
      status.textContent = notes.join(' ') || '没有匹配的术语。请浏览全部术语，或按示例输入档案条件。';
      return;
    }
    graph = termGraph();
  }
  const labels = [...new Set(graph.edges.map(e => e.label))];
  if (!labels.includes(state.relation)) state.relation = '';
  options($('#relation'), [['', '全部关系'], ...labels.map(l => [l, l])], state.relation);
  if (state.relation) {
    graph.edges = graph.edges.filter(e => e.label === state.relation);
    const visible = new Set(graph.edges.flatMap(e => [e.source, e.target]));
    graph.nodes = graph.nodes.filter(n => visible.has(n.id));
  }
  graph.byId = new Map(graph.nodes.map(n => [n.id, n]));
  graph.selected = graph.byId.get(state.focus) || graph.nodes[0];
  graph.routes = graph.edges.map(e => [e.source, e.label, e.target]);
  for (const {path} of graph.paths || []) {
    if (path.length > 3 && !state.relation) graph.routes.push(path);
  }
  options($('#route'), [['', '高亮路径'], ...graph.routes.map((path, i) => [
    String(i), path.map((part, j) => j % 2 ? part : graph.byId.get(part).name).join(' → ')
  ])], '');
  status.textContent = notes.join(' ');
  $('#result').hidden = $('#skip').hidden = false;
  $('#stats').textContent = graph.nodes.length + ' 个节点 · ' + graph.edges.length + ' 条关系';
  $('#hint').textContent = products ? '点击字段查看出处，拖动空白处平移。'
    : !graph.edges.length ? (state.depth === '0' ? '仅显示释义。选择一跳或两跳查看关系。' : '当前词条没有返回关联。')
    : '点击术语继续探索，拖动节点调整位置。' + (data.depth === 2 ? '绿色为第二跳。' : '');
  renderDetail();
  renderList();
  draw();
}

function visit(node) {
  if (!graph.items && !node.id.includes(':') && (node.depth || graph.nodes.filter(n => !n.depth).length > 1)) {
    lookup(node.name, state.depth, true);
    return;
  }
  if (node !== graph.selected) change({focus: node.id});
  $('#detail').focus({preventScroll: true});
  $('#detail').scrollIntoView({block: 'nearest'});
}

function describe(parent, item) {
  add(parent, 'p', [item.brand, item.category, item.year || '年份未知'].join(' · '), 'meta');
  add(parent, 'p', '配色　' + (item.colors?.join('、') || '未知'));
}

function renderDetail() {
  const panel = $('#detail');
  panel.replaceChildren();
  panel.scrollTop = 0;
  const n = graph.selected;
  add(panel, 'div', n.item ? '商品档案' : n.field || (n.depth ? n.depth + ' 跳节点' : '查询词'), 'tag');
  add(panel, 'h2', n.name);
  if (n.item) describe(panel, n.item);
  else if (n.field) add(panel, 'p', graph.nodes[0].name);
  else add(panel, 'p', n.text || '释义未知');
  if (n.origin) source(panel, n.origin);
  else add(panel, 'small', n.ref || '来源未知');
  if (data.version) {
    const version = disclosure(panel, '归属版本 · ' + data.version.slice(0, 16) + '…');
    add(version, 'small', data.version);
  } else add(panel, 'small', '未发布整图，使用本机源文件，无归属版本。');
}

function renderList() {
  const list = $('#list');
  list.replaceChildren();
  add(list, 'h2', '关系列表');
  const card = add(list, 'article');
  if (graph.items) add(card, 'h3', graph.nodes[0].name);
  if (!graph.edges.length) add(card, 'p', '当前没有可显示的关系。');
  for (const e of graph.edges) {
    const row = add(card, 'div', '', 'row');
    e.row = row;
    row.dataset.source = e.source;
    row.dataset.target = e.target;
    const start = graph.byId.get(e.source), end = graph.byId.get(e.target);
    button(row, start.name, () => visit(start));
    add(row, 'span', '─ ' + e.label + ' →');
    button(row, end.name, () => visit(end));
    const detail = disclosure(row, '证据');
    if (!e.evidence.length) source(detail);
    for (const origin of e.evidence) source(detail, origin);
  }
  if (graph.items) {
    add(list, 'h2', '档案列表 · ' + graph.items.length);
    add(list, 'small', '仅统计已收录且满足条件的记录，未命中不能证明未发售。');
    for (const item of graph.items) {
      const card = add(list, 'article');
      card.dataset.slug = item.slug;
      if (item.slug === state.slug) card.className = 'current';
      button(card, item.title, () => {
        change({slug: item.slug, focus: '', relation: ''});
        $('#picker').scrollIntoView({block: 'start'});
      });
      describe(card, item);
      const detail = disclosure(card, '查看字段与来源');
      source(detail, item.evidence);
      for (const {path, evidence} of item.paths) {
        add(detail, 'strong', path[1] + ' · ' + path[2]);
        if (!evidence.length) add(detail, 'small', '没有字段证据');
        for (const e of evidence) source(detail, e);
      }
    }
    return;
  }
  const paths = graph.paths.filter(p => p.path.length > 3 && !state.relation);
  if (paths.length) {
    const group = disclosure(card, '两跳路径与逐跳来源 · ' + paths.length);
    for (const {path, evidence} of paths) {
      const title = path.map((part, i) => i % 2 ? part : graph.byId.get(part).name).join(' → ');
      const detail = disclosure(group, title);
      evidence.forEach((sources, i) => {
        add(detail, 'strong', '第 ' + (i + 1) + ' 跳');
        for (const e of sources) source(detail, e);
      });
    }
  }
  add(list, 'h2', '节点释义 · ' + graph.nodes.length);
  for (const n of graph.nodes) {
    const card = add(list, 'article');
    card.dataset.node = n.id;
    button(card, n.name, () => visit(n));
    add(card, 'p', n.text || '释义未知');
    add(card, 'small', n.ref || '来源未知');
  }
}

// Keep fixed node boxes in depth columns. A one-hop star can use both sides on wide screens.
function layout() {
  const compact = port.clientWidth < 600;
  const roots = graph.nodes.filter(n => !n.depth);
  const star = roots.length === 1 && graph.nodes.length > 2 &&
    graph.edges.every(e => e.source === roots[0].id);
  const split = star && !compact;
  const columns = new Map();
  const width = compact ? 104 : 144;
  const gap = compact ? 104 : 148;
  let leaf = 0;
  for (const n of graph.nodes) {
    const column = split ? (n.depth ? (leaf++ % 2) * 2 : 1) : n.depth;
    if (!columns.has(column)) columns.set(column, []);
    columns.get(column).push(n);
    n.column = column;
    n.width = n.item && !compact ? 186 : width;
  }

  const levels = [...columns.keys()].sort((a, b) => a - b);
  const step = star && graph.items ? (compact ? 66 : 102)
    : star ? (compact ? 82 : 168) : compact ? 94 : 104;
  const height = Math.max(...levels.map(k => columns.get(k).length * step), 160);
  const pad = graph.edges.some(e => {
    const a = graph.byId.get(e.source), b = graph.byId.get(e.target);
    const col = columns.get(a.column);
    return a.column === b.column && Math.abs(col.indexOf(a) - col.indexOf(b)) > 1;
  }) ? 72 : 16;
  let x = pad;
  for (const level of levels) {
    const nodes = columns.get(level);
    const w = Math.max(...nodes.map(n => n.width));
    nodes.forEach((n, i) => {
      n.x = x + w / 2 + (n.dx || 0);
      n.y = height / 2 + (i - (nodes.length - 1) / 2) * step + (n.dy || 0);
    });
    x += w + gap;
  }
  return {width: x - gap + pad, height, step};
}

function svg(tag, attrs) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  $('#lines').append(el);
  return el;
}

// Exact directed triples only. A path selection never highlights a reverse or parallel relation by accident.
function highlight(id) {
  if (!graph?.size) return;
  const route = graph.routes[$('#route').value];
  const paths = route ? [route] : graph.routes.filter(path => path.at(-1) === id);
  const active = new Set();
  const nodes = new Set();
  for (const path of paths) {
    for (let i = 0; i < path.length; i += 2) {
      nodes.add(path[i]);
      if (i) active.add(JSON.stringify(path.slice(i - 2, i + 1)));
    }
  }
  for (const n of graph.nodes) n.button.classList.toggle('lit', nodes.has(n.id));
  for (const e of graph.edges) {
    const lit = active.has(JSON.stringify([e.source, e.label, e.target]));
    e.row.classList.toggle('lit', lit);
    for (const el of [e.line, e.text]) {
      el.classList.toggle('lit', lit);
      el.classList.toggle('dim', active.size > 0 && !lit);
    }
  }
}

$('#route').onchange = () => {
  highlight();
  const path = graph.routes[$('#route').value];
  if (path) graph.byId.get(path.at(-1)).button.scrollIntoView({block:'nearest', inline:'nearest'});
};

// Distribute incoming and outgoing arrowheads along the side facing their other endpoint.
function anchors() {
  const sides = new Map();
  for (const e of graph.edges) {
    const a = graph.byId.get(e.source), b = graph.byId.get(e.target);
    if (Math.abs(a.x - b.x) < (a.width + b.width) / 2) continue;
    for (const [node, other, end] of [[a, b, 'start'], [b, a, 'end']]) {
      const key = JSON.stringify([node.id, Math.sign(other.x - node.x)]);
      if (!sides.has(key)) sides.set(key, []);
      sides.get(key).push({node, other, e, end});
    }
  }
  for (const side of sides.values()) {
    side.sort((a, b) => a.other.y - b.other.y);
    const range = Math.min(side[0].node.height - 16, (side.length - 1) * 30);
    side.forEach(({node, e, end}, i) => {
      e[end] = node.y + range * (i / Math.max(1, side.length - 1) - .5);
    });
  }
}

function drawEdges(step) {
  $('#lines').replaceChildren();
  anchors();
  // Group only to allocate lanes. Each edge gets its own arrow and label, in API order.
  const groups = new Map();
  for (const e of graph.edges) {
    const key = JSON.stringify([e.source, e.target].sort());
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }
  const labels = [];
  for (const edges of groups.values()) {
    edges.forEach((e, index) => {
      const a = graph.byId.get(e.source), b = graph.byId.get(e.target);
      let x, y, d;
      if (Math.abs(a.x - b.x) < (a.width + b.width) / 2 &&
          (a.x !== b.x || Math.abs(a.y - b.y) < step * 1.5)) {
        // Direct vertical lanes between neighbours leave the horizontal fan unobstructed.
        const sign = Math.sign(b.y - a.y);
        const lane = (index - (edges.length - 1) / 2) * Math.min(46, 80 / Math.max(1, edges.length - 1));
        x = (a.x + b.x) / 2 + lane;
        y = (a.y + b.y) / 2;
        d = 'M' + (a.x + lane) + ' ' + (a.y + sign * a.height / 2) +
          ' L' + (b.x + lane) + ' ' + (b.y - sign * b.height / 2);
      } else if (a.x === b.x) {
        const side = index % 2 ? 1 : -1;
        const from = a.x + side * a.width / 2;
        const to = b.x + side * b.width / 2;
        const bend = side * (48 + 32 * Math.floor(index / 2));
        x = from + bend * .75;
        y = (a.y + b.y) / 2;
        d = 'M' + from + ' ' + a.y + ' c' + bend + ' 0 ' + bend + ' ' + (b.y - a.y) +
          ' ' + (to - from) + ' ' + (b.y - a.y);
      } else {
        const sign = Math.sign(b.x - a.x);
        const from = a.x + sign * a.width / 2;
        const to = b.x - sign * b.width / 2;
        const lane = index - (edges.length - 1) / 2;
        const ay = e.start, by = e.end;
        // Keep labels near the leaf, where a fan of lines is furthest apart.
        const t = a.depth < b.depth ? .64 : .36;
        x = from + (to - from) * t;
        y = ay + (by - ay) * t * t * (3 - 2 * t) + lane * 3;
        d = 'M' + from + ' ' + ay + ' C' + (from + (to - from) / 3) + ' ' + ay +
          ' ' + (to - (to - from) / 3) + ' ' + by + ' ' + to + ' ' + by;
      }
      e.line = svg('path', {d, 'data-source': e.source, 'data-target': e.target, 'data-label': e.label});
      labels.push({x, y, e});
    });
  }
  for (const {x, y, e} of labels) {
    e.text = svg('text', {x, y: y + 4});
    e.text.textContent = e.label;
  }
  highlight();
}

function draw() {
  if (!graph || $('#result').hidden) return;
  const size = layout();
  port.style.height = port.clientWidth < 600 ? Math.min(470, Math.max(360, size.height + 2)) + 'px' : '';
  const overflow = size.width * zoom > port.clientWidth || size.height * zoom > port.clientHeight;
  $('#hint').classList.toggle('scrollable', overflow);
  const scene = $('#scene');
  // Leave a half-viewport on each side for panning even if the whole subgraph fits.
  const w = Math.max(size.width * zoom, port.clientWidth) + port.clientWidth;
  const h = Math.max(size.height * zoom, port.clientHeight) + port.clientHeight;
  $('#bounds').style.cssText = 'width:' + w + 'px;height:' + h + 'px';
  scene.style.cssText = 'width:' + size.width + 'px;height:' + size.height + 'px;' +
    'left:' + (w - size.width * zoom) / 2 + 'px;top:' + (h - size.height * zoom) / 2 +
    'px;transform:scale(' + zoom + ')';
  const focused = document.activeElement.dataset.node;
  $('#nodes').replaceChildren();
  for (const n of graph.nodes) {
    const b = button($('#nodes'), '', () => visit(n));
    n.button = b;
    b.onpointerenter = b.onfocus = () => highlight(n.id);
    b.onpointerleave = b.onblur = () => highlight();
    b.className = n === graph.selected ? 'node selected' : 'node';
    b.dataset.depth = n.depth;
    b.dataset.node = n.id;
    b.title = n.name;
    add(b, 'span', n.name);
    b.style.cssText = 'width:' + n.width + 'px;left:' + n.x + 'px;top:' + n.y + 'px;transform:translate(-50%,-50%)';
    if (n.id === focused) b.focus({preventScroll: true});
  }
  graph.nodes.forEach(n => { n.height = n.button.offsetHeight; });
  graph.size = size;
  drawEdges(size.step);
  $('#reset').textContent = Math.round(zoom * 100) + '%';
  $('#minus').disabled = zoom <= .5;
  $('#plus').disabled = zoom >= 2;
  function center(total, viewport, offset) {
    return Math.max(viewport / 2, Math.min(total - 1.5 * viewport, (total - viewport) / 2 + offset * zoom));
  }
  port.scrollLeft = center(w, port.clientWidth, graph.selected.x - size.width / 2);
  port.scrollTop = center(h, port.clientHeight, graph.selected.y - size.height / 2);
}

function moveNode(n, x, y) {
  if (graph.nodes.some(m => m !== n && Math.abs(m.x - x) < (n.width + m.width) / 2 + 8 &&
      Math.abs(m.y - y) < (n.height + m.height) / 2 + 8)) return;
  const margin = Math.min(port.clientWidth, port.clientHeight) / 4;
  if (x < -margin || x > graph.size.width + margin || y < -margin || y > graph.size.height + margin) return;
  n.dx = (n.dx || 0) + x - n.x;
  n.dy = (n.dy || 0) + y - n.y;
  n.x = x;
  n.y = y;
  n.button.style.left = x + 'px';
  n.button.style.top = y + 'px';
  drawEdges(graph.size.step);
  highlight(n.id);
}

let drag;
port.onpointerdown = event => {
  if (event.button !== 0 || !event.isPrimary) return;
  const b = event.target.closest('.node');
  const node = b && graph.byId.get(b.dataset.node);
  drag = {id: event.pointerId, node, x: event.clientX, y: event.clientY,
    left: node ? node.x : port.scrollLeft, top: node ? node.y : port.scrollTop};
  (b || port).setPointerCapture(event.pointerId);
};
port.onpointermove = event => {
  if (drag?.id !== event.pointerId) return;
  const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 5) return;
  // Transfer capture before release so dropping a node cannot activate its button.
  if (!drag.moved) port.setPointerCapture(event.pointerId);
  drag.moved = true;
  port.classList.add('dragging');
  if (drag.node) moveNode(drag.node, drag.left + dx / zoom, drag.top + dy / zoom);
  else port.scrollTo(drag.left - dx, drag.top - dy);
};
port.onpointercancel = port.onpointerup = event => {
  if (drag?.id !== event.pointerId) return;
  port.classList.remove('dragging');
  if (drag.moved) highlight();
  drag = null;
};
port.onkeydown = event => {
  const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
  if (!delta) return;
  event.preventDefault();
  const n = graph.byId.get(event.target.dataset.node);
  if (event.shiftKey && n) moveNode(n, n.x + delta[0] * 10, n.y + delta[1] * 10);
  else port.scrollBy(delta[0] * 40, delta[1] * 40);
};

$('#minus').onclick = () => { zoom -= .25; draw(); };
$('#plus').onclick = () => { zoom += .25; draw(); };
$('#reset').onclick = () => {
  for (const n of graph.nodes) n.dx = n.dy = 0;
  zoom = 1;
  draw();
};
new ResizeObserver(draw).observe(port);
window.addEventListener('pageshow', event => {
  if (event.persisted) search(state, true);
});
search(state);
