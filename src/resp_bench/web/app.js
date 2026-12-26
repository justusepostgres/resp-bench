const REPO = 'https://github.com/justusepostgres/resp-bench'
const TRACKS = [
  { id: 'ephemeral', name: 'Ephemeral', short: 'Memory only', text: 'All persistence is switched off. A restart loses everything.' },
  { id: 'durable-async', name: 'Durable async', short: 'About 1 s at risk', text: 'Writes are answered first and stored shortly after, so a crash can lose about the last second.' },
  { id: 'durable-sync', name: 'Durable sync', short: 'Stored before the reply', text: 'Every write is committed before it is answered.' },
]
const ALL = '__all__', $ = s => document.querySelector(s)
const FILTERS = [['#workload-filter', 'workload', 'All workloads'], ['#pipeline-filter', 'pipeline', 'All pipelines'], ['#host-filter', 'host_profile', 'All hosts']]
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`)
const fmt = (n, d = 0) => n === null || n === undefined ? '—' : Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })
const uniq = a => [...new Set(a)].sort((x, y) => typeof x === 'number' ? x - y : x < y ? -1 : 1)
const byOps = (a, b) => b.median_ops_per_sec - a.median_ops_per_sec
const runsText = n => `${n || 'no'} ${n === 1 ? 'run' : 'runs'}`

let active = 'durable-async'
const wanted = new URLSearchParams(location.search).get('track')
if (TRACKS.some(t => t.id === wanted)) active = wanted
else if (!DATA.some(r => r.track === active) && DATA.length) active = DATA[0].track

$('#tracks').innerHTML = TRACKS.map(t => `<button type="button" data-track="${t.id}"><b>${t.name}</b><span class="n">${runsText(DATA.filter(r => r.track === t.id).length)}</span><span class="c">${t.short}</span></button>`).join('')
const stack = makeStack($('#stack'), id => choose(id))
if (!stack) document.documentElement.classList.add('flat')

function choose(id, first) {
  active = id
  document.querySelectorAll('#tracks button').forEach(b => b.setAttribute('aria-pressed', b.dataset.track === id))
  document.querySelectorAll('[data-layer]').forEach(e => e.classList.toggle('on', e.dataset.layer === id))
  $('#contract').textContent = TRACKS.find(t => t.id === id).text
  const inTrack = DATA.filter(r => r.track === id)
  for (const [sel, key, all] of FILTERS) {
    const el = $(sel), prev = el.value, values = uniq(inTrack.map(r => r[key]))
    el.innerHTML = `<option value="${ALL}">${all}</option>` + values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('')
    if (values.map(String).includes(prev)) el.value = prev
  }
  $('.filters').hidden = !inTrack.length
  if (!first) { const u = new URL(location); u.searchParams.set('track', id); history.replaceState(null, '', u) }
  render(first)
}

function verdict(r) {
  if (!r.passed) return ['Failed', 1]
  if (r.qualification_only) return ['Qualification only', 1]
  if (r.track !== 'ephemeral') return r.restart_verified ? ['After restart', 0] : ['Not after restart', 1]
  return r.preload_verified ? ['After preload', 0] : ['Not verified', 1]
}

function render(first) {
  const picked = FILTERS.map(([sel, key]) => [key, $(sel).value])
  const rows = DATA.filter(r => r.track === active && picked.every(([k, v]) => v === ALL || String(r[k]) === v)).sort(byOps)
  const top = rows[0]?.median_ops_per_sec || 1
  const alike = new Set(rows.map(r => [r.workload, r.pipeline, r.host_profile].join('|'))).size < 2
  $('#rows').innerHTML = rows.map((r, i) => {
    const [text, warn] = verdict(r), x = r.median_ops_per_sec / top
    return `<tr role="row"><td role="cell" class="rank">${i + 1}</td>
<td role="cell" class="eng"><b>${esc(r.engine_display)}</b><span class="v">${esc(r.engine_version)}</span><span class="m">${esc(r.durability_mechanism)}</span></td>
<td role="cell" class="ops"><b>${fmt(r.median_ops_per_sec).replaceAll(',', '<s>,</s>')}</b>${i && alike ? `<span class="x">${Math.round(x * 100)}% of first</span>` : ''}<span class="meter" aria-hidden="true"><i style="width:${Math.max(1, x * 100).toFixed(2)}%"></i></span><span class="w">${esc(r.workload)} · p${r.pipeline} · ${esc(r.host_profile)}</span></td>
<td role="cell" class="num" data-l="p99 ms">${fmt(r.median_p99_ms, 3)}</td><td role="cell" class="num" data-l="p99.9 ms">${fmt(r.median_p999_ms, 3)}</td><td role="cell" class="num" data-l="Barrier ms">${fmt(r.median_barrier_ms, 1)}</td><td role="cell" class="num" data-l="CPU cores">${fmt(r.median_cpu_cores, 2)}</td>
<td role="cell" class="ok${warn ? ' warn' : ''}">${text}</td></tr>`
  }).join('')
  $('#table').hidden = !rows.length
  const none = $('#empty'), inTrack = DATA.some(r => r.track === active)
  none.hidden = !!rows.length
  if (!rows.length) none.innerHTML = inTrack
    ? '<h3>No run matches these filters</h3><p>Set one of them back to all.</p>'
    : '<h3>Nothing published here yet</h3><p>This track is open. The engines below are pinned and ready to run. The first valid result takes the first place.</p>'
  $('#status').textContent = `${TRACKS.find(t => t.id === active).name}: ${runsText(rows.length)}`
  $('#mixed').hidden = alike || !rows.length
  leads(alike ? rows : [])
  openSlots(); ladder(rows); evidence(rows)
  stack?.set(active, TRACKS.map(t => (t.id === active ? rows : DATA.filter(r => r.track === t.id).sort(byOps)).map(r => r.median_ops_per_sec)), first)
}

// Being first in throughput is one answer of four.
function leads(rows) {
  const best = (label, value, dir, show) => {
    const c = rows.filter(r => value(r) !== null && Number.isFinite(value(r))); if (c.length < 2) return ''
    const w = c.reduce((a, b) => (value(b) - value(a)) * dir > 0 ? b : a)
    return `<div><dt>${label}</dt><dd>${esc(w.engine_display)}<span>${show(value(w))}</span></dd></div>`
  }
  $('#leads').innerHTML = [
    best('Most throughput', r => r.median_ops_per_sec, 1, v => `${fmt(v)} ops/s`),
    best('Lowest p99', r => r.median_p99_ms, -1, v => `${fmt(v, 3)} ms`),
    best('Lowest p99.9', r => r.median_p999_ms, -1, v => `${fmt(v, 3)} ms`),
    best('Most throughput per core', r => r.median_cpu_cores ? r.median_ops_per_sec / r.median_cpu_cores : null, 1, v => `${fmt(v)} ops/s`),
  ].join('')
}

function openSlots() {
  const seen = new Set(DATA.filter(r => r.track === active).map(r => r.engine)), rest = ENGINES.filter(e => !seen.has(e.name) && e.tracks[active])
  const ready = rest.filter(e => e.tracks[active].supported), not = rest.filter(e => !e.tracks[active].supported)
  $('#open').innerHTML = !rest.length ? '' : `<h3>${ready.length ? 'Ready to run, no result yet' : 'Not in this track'}</h3><ul>` +
    ready.map(e => `<li><b>${esc(e.display_name)}</b><span>${esc(e.tracks[active].durability_mechanism)}</span><button type="button" class="copy" data-cmd="resp-bench run --engine ${esc(e.name)} --track ${active} --workload strings-mixed-32b" aria-label="Copy the command that runs ${esc(e.display_name)}">Copy command</button></li>`).join('') +
    not.map(e => `<li class="no"><b>${esc(e.display_name)}</b><span>Not offered. ${esc(e.tracks[active].reason)}</span></li>`).join('') + '</ul>'
}

function ladder(rows) {
  $('#latency').hidden = !rows.length
  const max = Math.max(...rows.flatMap(r => [r.median_p999_ms, ...r.round_records.map(x => x.p999_ms)]), .001)
  const raw = max / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(k => k * mag).find(s => s >= raw), end = Math.ceil(max / step - 1e-9) * step
  const at = v => (v / end * 100).toFixed(2) + '%', dec = Math.max(0, -Math.floor(Math.log10(step)) + (String(step / mag).includes('.') ? 1 : 0))
  $('#ladder').innerHTML = rows.map(r => {
    const marks = [['p50', r.median_p50_ms, 'dn first'], ['p99', r.median_p99_ms, 'up'], ['p99.9', r.median_p999_ms, 'dn']]
    return `<div class="lat"><h3>${esc(r.engine_display)}</h3><div class="axis"><i class="span" style="width:${at(r.median_p999_ms)}"></i><i class="span core" style="width:${at(r.median_p99_ms)}"></i>` +
      marks.map(([n, v, c]) => `<i class="mark" style="left:${at(v)}"></i><span class="lab ${c}" style="left:${at(v)}"><small>${n}</small> ${fmt(v, 2)}</span>`).join('') +
      r.round_records.flatMap(x => [x.p50_ms, x.p99_ms, x.p999_ms]).map(v => `<i class="tick" style="left:${at(v)}"></i>`).join('') + '</div></div>'
  }).join('') + `<div class="scale" aria-hidden="true">${Array.from({ length: Math.round(end / step) + 1 }, (_, i) => `<span style="left:${at(i * step)}">${(i * step).toFixed(dec)}${i ? '' : ' ms'}</span>`).join('')}</div>`
}

function evidence(rows) {
  $('#evidence').hidden = !rows.length
  $('#runs').innerHTML = rows.map((r, i) => {
    const line = (n, x, c = '') => `<tr${c}><td>${n}</td><td>${fmt(x.ops_per_sec)}</td><td>${fmt(x.p50_ms, 3)}</td><td>${fmt(x.p99_ms, 3)}</td><td>${fmt(x.p999_ms, 3)}</td><td>${fmt(x.barrier_ms, 1)}</td><td>${fmt(x.cpu_cores, 2)}</td></tr>`
    const med = { ops_per_sec: r.median_ops_per_sec, p50_ms: r.median_p50_ms, p99_ms: r.median_p99_ms, p999_ms: r.median_p999_ms, barrier_ms: r.median_barrier_ms, cpu_cores: r.median_cpu_cores }
    const item = (k, v, c = '', d = '') => v ? `<div class="${c}"><dt>${k}</dt><dd class="${d}">${v}</dd></div>` : ''
    const load = [r.key_count && `${fmt(r.key_count)} keys`, r.data_size_bytes && `${fmt(r.data_size_bytes)} B values`, r.ratio && `SET:GET ${r.ratio}`, `pipeline ${r.pipeline}`].filter(Boolean).join(', ')
    return `<details${i ? '' : ' open'}><summary><b>${esc(r.engine_display)}</b><span>${esc(r.workload)} · ${esc(r.timestamp_utc.slice(0, 10))}</span></summary>
<div class="scroll" tabindex="0" role="group" aria-label="Rounds of ${esc(r.engine_display)}"><table class="rounds"><thead><tr><th scope="col">Round</th><th scope="col">ops/s</th><th scope="col">p50 ms</th><th scope="col">p99 ms</th><th scope="col">p99.9 ms</th><th scope="col">barrier ms</th><th scope="col">cores</th></tr></thead><tbody>${r.round_records.map(x => line(x.round, x)).join('')}${line('Median', med, ' class="med"')}</tbody></table></div>
<dl class="spec">${item('Load', esc(load))}${item('Clients', `${r.clients} on ${r.threads} threads, ${r.rounds} × ${fmt(r.duration_seconds)} s`)}${item('Machine', esc([r.cpu_model, `${r.cpu_count} cores`, `${r.memory_gib} GiB`, r.arch].filter(Boolean).join(', ')))}${item('Storage', esc(r.storage))}${item('Image', esc(r.image), 'wide')}${item('Start command', esc(r.command.map(a => a === '' ? '""' : a).join(' ')), 'wide')}${item('Notes', r.notes.map(esc).join('<br>'), 'wide', 'prose')}<div class="wide"><dd class="prose"><a href="${REPO}/blob/main/results/${esc(encodeURI(r.file))}">The submitted JSON</a></dd></div></dl></details>`
  }).join('')
}

$('#tracks').addEventListener('click', e => { const b = e.target.closest('button'); if (b) choose(b.dataset.track) })
FILTERS.forEach(([sel]) => $(sel).addEventListener('change', () => render()))
document.addEventListener('click', async e => {
  const b = e.target.closest('.copy'); if (!b) return
  const was = b.dataset.was ??= b.textContent
  try { await navigator.clipboard.writeText(b.dataset.cmd || document.getElementById(b.dataset.of).textContent); b.textContent = 'Copied' } catch { b.textContent = 'Not copied' }
  setTimeout(() => { b.textContent = was }, 1500)
})
const lamp = $('#lamp'), dark = () => document.documentElement.dataset.theme === 'dark', name = () => { lamp.textContent = dark() ? 'Light' : 'Dark' }
lamp.addEventListener('click', () => {
  const t = dark() ? 'light' : 'dark'
  document.documentElement.dataset.theme = t
  try { localStorage.setItem('starlight-theme', t) } catch {}
  dispatchEvent(new Event('themechange'))
})
addEventListener('themechange', name); name()
choose(active, true)
