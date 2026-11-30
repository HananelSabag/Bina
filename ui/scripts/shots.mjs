// README screenshots of the real UI with made-up data (28.11). Drives headless Edge over the DevTools protocol:
// waits for the live data (a plain --screenshot fires before the WebSocket connects), sets an exact phone or laptop
// viewport, optionally runs a bit of JS (e.g. open a conversation), and saves a PNG.
//
//   node ui/scripts/shots.mjs <url> <out.png> <width> <height> [scale=2] [mobile=0] [js]
//
// Point it only at a demo core (scripts/demo): never at the real one, whose data is personal.

import { spawn } from 'node:child_process'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const [url, out, width, height, scale = '2', mobile = '0', js = ''] = process.argv.slice(2)
if (!url || !out || (!out.endsWith('.json') && (!width || !height))) { console.error('usage: shots.mjs <url> <out.png> <width> <height> [scale] [mobile] [js]'); process.exit(2) }
const EDGE = process.env.EDGE ?? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const PORT = 9300 + Math.floor(Math.random() * 500)
const profile = mkdtempSync(join(tmpdir(), 'bina-shots-'))
const edge = spawn(EDGE, ['--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', `--user-data-dir=${profile}`,
  `--remote-debugging-port=${PORT}`, 'about:blank'], { stdio: 'ignore' })
const wait = (ms) => new Promise((r) => setTimeout(r, ms))

try {
  let target
  for (let i = 0; i < 50 && !target; i++) {
    await wait(200)
    target = await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' }).then((r) => r.json()).catch(() => null)
  }
  if (!target) throw new Error('Edge did not open its DevTools port')
  const ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j })
  let id = 0
  const pending = new Map()
  ws.onmessage = (m) => { const msg = JSON.parse(m.data); pending.get(msg.id)?.(msg); pending.delete(msg.id) }
  const send = (method, params = {}) => new Promise((r) => { pending.set(++id, r); ws.send(JSON.stringify({ id, method, params })) })

  // `out` ending in .json is a batch: [{ out, width, height, scale, mobile, js }], all on one paired page
  const shots = out.endsWith('.json')
    ? JSON.parse(readFileSync(out, 'utf8'))
    : [{ out, width: +width, height: +height, scale: +scale, mobile: mobile === '1', js }]
  await send('Page.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: shots[0].width, height: shots[0].height, deviceScaleFactor: shots[0].scale ?? 2, mobile: !!shots[0].mobile })
  await send('Page.navigate', { url })
  await wait(6000) // pairing, the socket, the first data
  for (const s of shots) {
    await send('Emulation.setDeviceMetricsOverride', { width: s.width, height: s.height, deviceScaleFactor: s.scale ?? 2, mobile: !!s.mobile })
    if (s.js) { await send('Runtime.evaluate', { expression: s.js, awaitPromise: true }) }
    await wait(s.wait ?? 1500)
    const shot = await send('Page.captureScreenshot', { format: 'png' })
    writeFileSync(s.out, Buffer.from(shot.result.data, 'base64'))
    console.log('saved', s.out)
  }
  ws.close()
} finally {
  edge.kill()
}
