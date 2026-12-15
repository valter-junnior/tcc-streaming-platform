import { createWriteStream } from 'node:fs';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { once } from 'node:events';
import { Agent, get } from 'node:http';
import { Agent as HttpsAgent, get as getHttps } from 'node:https';
import { monitorEventLoopDelay, performance } from 'node:perf_hooks';
import { setTimeout as sleep } from 'node:timers/promises';
import { openPlayers } from './hls-player.mjs';

const maxSessions = 1000;

function playlistLines(body) {
  const lines = body.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  if (lines[0] !== '#EXTM3U') throw new Error('invalid_playlist');
  return lines;
}

function variantUrl(body, masterUrl, height) {
  const lines = playlistLines(body);
  const index = lines.findIndex((line) =>
    line.startsWith('#EXT-X-STREAM-INF:') &&
      (height === undefined || new RegExp(`(?:^|,)RESOLUTION=\\d+x${height}(?:,|$)`).test(line.slice(18)))
  );
  const uri = lines[index + 1];
  if (index < 0 || !uri || uri.startsWith('#')) throw new Error('variant_unavailable');
  return new URL(uri, masterUrl);
}

function mediaSegments(body, url) {
  const lines = playlistLines(body);
  const first = Number(lines.find((line) => line.startsWith('#EXT-X-MEDIA-SEQUENCE:'))?.split(':')[1] ?? 0);
  const entries = lines.filter((line) => !line.startsWith('#'));
  if (!Number.isSafeInteger(first) || first < 0 || !entries.length || lines.includes('#EXT-X-ENDLIST')) {
    throw new Error('invalid_live_playlist');
  }
  return new Map(entries.map((entry, index) => [first + index, new URL(entry, url)]));
}

function download(url, resource, timeoutMs, agents) {
  return new Promise((resolve) => {
    const started = performance.now();
    const chunks = [];
    let bytes = 0;
    let status = 0;
    let settled = false;
    const secure = url.protocol === 'https:';
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      const finished = performance.now();
      resolve({ result, status, bytes, finished, ms: finished - started, body: Buffer.concat(chunks).toString() });
    };
    const request = (secure ? getHttps : get)(url, { agent: agents[secure ? 'https' : 'http'] }, (response) => {
      status = response.statusCode;
      response.on('data', (chunk) => {
        bytes += chunk.length;
        if (resource !== 'segment' && bytes <= 256 * 1024) chunks.push(chunk);
        if (resource !== 'segment' && bytes > 256 * 1024) request.destroy(new Error('playlist_too_large'));
      });
      response.on('end', () => {
        const length = response.headers['content-length'];
        const complete = response.complete && bytes > 0 && (length === undefined || Number(length) === bytes);
        finish(status !== 200 ? 'http_error' : complete ? 'ok' : 'incomplete');
      });
      response.on('aborted', () => finish('incomplete'));
      response.on('error', () => finish('incomplete'));
    });
    const timer = setTimeout(() => {
      finish('timeout');
      request.destroy();
    }, Math.max(1, timeoutMs));
    request.on('error', () => finish('transport_error'));
  });
}

function readConfig(config) {
  if (!['calibration', 'playback'].includes(config.mode)) throw new Error('mode must be playback or calibration');
  const { durationSeconds, rampSeconds = 15, progressSeconds = 30, streams, segmentSeconds } = config;
  for (const [name, value, minimum, maximum] of [
    ['durationSeconds', durationSeconds, 1, 3600], ['rampSeconds', rampSeconds, 0, 600],
    ['progressSeconds', progressSeconds, 1, 300],
  ]) {
    if (!Number.isInteger(value) || value < minimum || value > maximum) throw new Error(`Invalid ${name}`);
  }
  if (!Array.isArray(streams) || !streams.length) throw new Error('At least one stream is required');
  const ids = new Set();
  let sessions = 0;
  for (const stream of streams) {
    if (typeof stream.id !== 'string' || !/^[a-zA-Z0-9_-]{1,40}$/.test(stream.id) || ids.has(stream.id)) {
      throw new Error('Use a distinct non-secret ID for each stream');
    }
    ids.add(stream.id);
    if (!Number.isSafeInteger(stream.viewers) || stream.viewers < 1) throw new Error('Invalid viewer count');
    sessions += stream.viewers;
    if (!['http:', 'https:'].includes(new URL(stream.master).protocol)) throw new Error('Unsupported master URL');
  }
  if (config.player && (config.mode !== 'playback' || streams.some(({ viewers }) => viewers < 2))) {
    throw new Error('Browser probes require playback and at least two viewers per stream');
  }
  if (sessions > maxSessions) throw new Error(`At most ${maxSessions} sessions per generator`);
  if (config.mode === 'playback' && (!Number.isFinite(segmentSeconds) || segmentSeconds < 0.1 || segmentSeconds > 30)) {
    throw new Error('Specify the segmentSeconds consumption cadence for playback');
  }
  if (config.mode === 'playback' && segmentSeconds > durationSeconds) {
    throw new Error('Playback must include at least one complete segment deadline');
  }
  if (config.mode === 'playback' && (!Number.isSafeInteger(config.height) || config.height < 1)) {
    throw new Error('Specify a fixed variant height for playback');
  }
  return { ...config, rampSeconds, progressSeconds, sessions };
}

async function calibrate(master, start, end, request, counters) {
  for (let cycle = start; cycle < end; cycle += 2000) {
    await sleep(Math.max(0, cycle - performance.now()));
    if (performance.now() >= cycle + 2000 || performance.now() >= end) continue;
    counters.cyclesStarted++;
    const budget = () => Math.min(5000, end - performance.now());
    const manifest = await request(master, 'master', budget());
    if (manifest.result !== 'ok' || budget() <= 0) continue;
    let variant;
    try {
      variant = variantUrl(manifest.body, master);
    } catch {
      counters.invalidPlaylists++;
      continue;
    }
    const playlist = await request(variant, 'playlist', budget());
    if (playlist.result !== 'ok' || budget() <= 0) continue;
    let latest;
    try {
      latest = [...mediaSegments(playlist.body, variant).values()].at(-1);
    } catch {
      counters.invalidPlaylists++;
      continue;
    }
    await request(latest, 'segment', budget());
  }
}

async function play(variant, initialSequence, start, end, segmentMs, offset, request, record, counters) {
  for (let n = 0, due = start; due + segmentMs <= end + 0.001; n++, due = start + n * segmentMs) {
    const deadline = due + segmentMs;
    const sequence = initialSequence + n;
    const scheduled = due + offset;
    let result = 'missing';
    await sleep(Math.max(0, scheduled - performance.now()));
    if (performance.now() >= deadline) result = 'missed_cycle';
    else {
      counters.cyclesStarted++;
      while (performance.now() < deadline) {
        const plist = await request(variant, 'playlist', Math.min(2000, deadline - performance.now()), sequence);
        if (plist.result === 'ok') {
          let segments;
          try {
            segments = mediaSegments(plist.body, variant);
          } catch {
            counters.invalidPlaylists++;
          }
          if (segments?.has(sequence) && performance.now() < deadline) {
            const segment = await request(segments.get(sequence), 'segment', deadline - performance.now(), sequence);
            result = segment.result === 'ok' && segment.finished > deadline ? 'late' : segment.result;
            break;
          }
          if (segments && segments.keys().next().value > sequence) break;
        }
        const remaining = deadline - performance.now();
        if (remaining > 0) await sleep(Math.min(500, remaining));
      }
    }
    counters.segmentsExpected++;
    if (result === 'ok') counters.segmentsOnTime++;
    await record('delivery', sequence, 0, result, 0, performance.now() - scheduled);
  }
}

async function run(config, outDir) {
  await mkdir(outDir, { recursive: false });
  const agents = { http: new Agent({ keepAlive: true }), https: new HttpsAgent({ keepAlive: true }) };
  const loop = monitorEventLoopDelay({ resolution: 20 });
  const file = createWriteStream(`${outDir}/events.csv`, { flags: 'wx' });
  const closed = once(file, 'finish');
  closed.catch(() => {});
  const log = (value) => console.log(JSON.stringify(value));
  let drain;
  const event = async (row) => {
    while (drain) await drain;
    if (file.errored) throw file.errored;
    if (!file.write(row) && !drain) {
      drain = once(file, 'drain').finally(() => { drain = undefined; });
      await drain;
    }
  };
  let progress;
  let players;
  let active = 0;
  let peakActive = 0;
  try {
    await event('elapsed_ms,live,viewer,resource,sequence,http_status,result,bytes,duration_ms\n');
    const lives = [];
    for (const setup of config.streams) {
      const master = new URL(setup.master);
      const response = await download(master, 'master', 5000, agents);
      if (response.result !== 'ok') throw new Error(`Master unavailable for ${setup.id}`);
      const variant = variantUrl(response.body, master, config.mode === 'playback' ? config.height : undefined);
      const list = await download(variant, 'playlist', 5000, agents);
      if (list.result !== 'ok') throw new Error(`Variant unavailable for ${setup.id}`);
      const segments = mediaSegments(list.body, variant);
      const probe = await download([...segments.values()].at(-1), 'segment', 5000, agents);
      if (probe.result !== 'ok') throw new Error(`Segment unavailable for ${setup.id}`);
      lives.push({ ...setup, master, variant, syntheticViewers: setup.viewers - Number(Boolean(config.player)),
        requests: 0, requestErrors: 0, bytes: 0,
        cyclesStarted: 0, invalidPlaylists: 0, segmentsExpected: 0, segmentsOnTime: 0 });
    }
    if (config.player) players = await openPlayers(config.player, lives, config.height);
    const rampStart = performance.now();
    const start = rampStart + config.rampSeconds * 1000;
    const end = start + config.durationSeconds * 1000;
    const cpuStart = process.cpuUsage();
    const plannedWindowStart = new Date(Date.now() + config.rampSeconds * 1000).toISOString();
    const segmentMs = config.segmentSeconds * 1000;
    let startedOnTime = 0;
    loop.enable();
    const counts = () => lives.reduce((total, live) => total + live.requests, 0);
    log({ phase: 'warmup', sessions: config.sessions, browserProbes: players ? lives.length : 0, plannedWindowStart });
    progress = setInterval(() => log({ phase: 'progress', syntheticActive: active, requests: counts(),
      elapsedSeconds: Math.max(0, (performance.now() - start) / 1000).toFixed(1) }), config.progressSeconds * 1000);
    const sessions = lives.flatMap((live) => Array.from({ length: live.syntheticViewers }, (_, index) => (async () => {
      const phase = index / live.syntheticViewers;
      const joinAt = rampStart + config.rampSeconds * 1000 * phase;
      await sleep(Math.max(0, joinAt - performance.now()));
      active++;
      if (performance.now() < start) startedOnTime++;
      peakActive = Math.max(peakActive, active);
      const record = (resource, sequence, status, result, bytes, ms) =>
        `${(performance.now() - start).toFixed(2)},${live.id},${index + 1},${resource},${sequence ?? ''},${status},${result},${bytes},${ms.toFixed(2)}\n`;
      const request = async (url, resource, budget, sequence) => {
        const response = await download(url, resource, budget, agents);
        live.requests++;
        live.bytes += response.bytes;
        if (response.result !== 'ok') live.requestErrors++;
        await event(record(resource, sequence, response.status, response.result, response.bytes, response.ms));
        return response;
      };
      try {
        if (config.mode === 'calibration') await calibrate(live.master, start, end, request, live);
        else {
          const baseline = await live.baseline;
          const offset = Math.min(segmentMs / 4, 500) * phase;
          await play(live.variant, baseline, start, end, segmentMs, offset, request,
            (...args) => event(record(...args)), live);
        }
        await sleep(Math.max(0, end - performance.now()));
      } finally {
        active--;
      }
    })()));
    // Read the current sequence at the start of the measurement, after the ramp.
    for (const live of lives) {
      live.baseline = config.mode === 'playback' ? (async () => {
        await sleep(Math.max(0, start - performance.now() - Math.min(500, config.rampSeconds * 1000)));
        const list = await download(live.variant, 'playlist', 2000, agents);
        if (list.result !== 'ok') throw new Error(`Baseline unavailable for ${live.id}`);
        const sequences = [...mediaSegments(list.body, live.variant).keys()];
        return sequences.at(-Math.min(2, sequences.length));
      })() : null;
      live.baseline?.catch(() => {});
    }
    const browserResult = players ? (async () => {
      await sleep(Math.max(0, start - performance.now()));
      await players.start();
      await sleep(Math.max(0, end - performance.now()));
      return players.stop();
    })() : Promise.resolve([]);
    browserResult.catch(() => {});
    const results = await Promise.allSettled(sessions);
    const browserObservations = await browserResult;
    clearInterval(progress);
    const failed = results.find(({ status }) => status === 'rejected');
    if (failed) throw failed.reason;
    const summary = {
      mode: config.mode, plannedWindowStart, durationSeconds: config.durationSeconds,
      expectedSegmentsPerViewer: config.mode === 'playback' ? Math.floor((config.durationSeconds + 0.000001) / config.segmentSeconds) : 0,
      sessions: config.sessions, browserObservations,
      syntheticStartedOnTime: config.rampSeconds > 0 ? startedOnTime : null, syntheticPeakActive: peakActive,
      generator: { cpuMicroseconds: process.cpuUsage(cpuStart), maxRssKiB: process.resourceUsage().maxRSS,
        eventLoopP99Ms: loop.percentile(99) / 1e6 },
      streams: lives.map(({ id, viewers, syntheticViewers, requests, requestErrors, bytes, cyclesStarted, invalidPlaylists,
        segmentsExpected, segmentsOnTime }) => ({ id, viewers, syntheticViewers, requests, requestErrors, bytes, cyclesStarted,
        invalidPlaylists, segmentsExpected, segmentsOnTime })),
    };
    await writeFile(`${outDir}/summary.json`, JSON.stringify(summary, null, 2) + '\n', { flag: 'wx' });
    log({ phase: 'finished', ...summary });
  } finally {
    clearInterval(progress);
    loop.disable();
    for (const agent of Object.values(agents)) agent.destroy();
    file.end();
    try {
      await closed;
    } finally {
      await players?.close();
    }
  }
}

const [configPath, outDir] = process.argv.slice(2);
if (!configPath || !outDir || configPath === '--help') {
  console.log('Usage: node hls-load.mjs <private-config.json> <new-output-directory>');
  process.exitCode = configPath === '--help' ? 0 : 2;
} else {
  try {
    await run(readConfig(JSON.parse(await readFile(configPath, 'utf8'))), outDir);
  } catch (error) {
    // HTTP errors can contain the URL and its stream key.
    const message = error.message.replace(/https?:\/\/\S+/g, '<url>');
    console.error(`Load generator failed: ${message}`);
    process.exitCode = 1;
  }
}
