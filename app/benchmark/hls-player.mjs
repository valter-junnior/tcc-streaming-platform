import { once } from 'node:events';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const require = createRequire(import.meta.url);

export async function openPlayers(settings, streams, height) {
  const { chromium } = require(settings.playwright);
  const script = await readFile(settings.hlsScript);
  const server = createServer((request, response) => {
    if (request.url === '/hls.js') {
      response.writeHead(200, { 'Content-Type': 'text/javascript' });
      response.end(script);
      return;
    }
    response.writeHead(200, { 'Content-Type': 'text/html' });
    response.end('<!doctype html><meta charset="utf-8"><video muted playsinline></video><script src="/hls.js"></script>');
  });
  server.listen(0, '127.0.0.1');
  let browser;
  try {
    await once(server, 'listening');
    browser = await chromium.launch({ executablePath: settings.chrome, headless: true });
    const origin = `http://127.0.0.1:${server.address().port}`;
    const players = await Promise.all(streams.map(async ({ id, master }) => {
      const page = await browser.newPage();
      await page.goto(origin, { waitUntil: 'load' });
      await page.evaluate(({ url, height }) => {
        const video = document.querySelector('video');
        if (!window.Hls.isSupported() || !video.requestVideoFrameCallback) {
          throw new Error('HLS playback or frame timing unavailable');
        }
        const hls = new window.Hls({ autoStartLoad: false });
        let requestedAt = null;
        let firstFrameAt = null;
        let waitingAt = null;
        let bufferingMs = 0;
        let interruptions = 0;
        let fatalError = null;

        video.addEventListener('waiting', () => {
          if (firstFrameAt !== null && waitingAt === null) {
            waitingAt = performance.now();
            interruptions++;
          }
        });
        video.addEventListener('playing', () => {
          if (waitingAt !== null) {
            bufferingMs += performance.now() - waitingAt;
            waitingAt = null;
          }
        });
        video.addEventListener('error', () => { fatalError ??= `media_${video.error?.code}`; });
        hls.on(window.Hls.Events.ERROR, (_event, data) => {
          if (data.fatal) fatalError ??= data.details;
        });
        window.benchmarkPlayer = {
          start() {
            requestedAt = performance.now();
            video.requestVideoFrameCallback((time) => { firstFrameAt = time; });
            hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
              const level = hls.levels.findIndex((entry) => entry.height === height);
              if (level < 0) {
                fatalError ??= 'variant_unavailable';
                return;
              }
              hls.startLevel = level;
              hls.currentLevel = level;
              hls.startLoad();
              video.play().catch(() => { fatalError ??= 'play_rejected'; });
            });
            hls.attachMedia(video);
            hls.loadSource(url);
          },
          stop() {
            const stoppedAt = performance.now();
            const playbackWindowMs = firstFrameAt === null ? 0 : stoppedAt - firstFrameAt;
            const totalBufferMs = bufferingMs + (waitingAt === null ? 0 : stoppedAt - waitingAt);
            const result = {
              firstFrameMs: firstFrameAt === null ? null : firstFrameAt - requestedAt,
              interruptions, bufferingMs: totalBufferMs, playbackWindowMs, fatalError,
            };
            hls.destroy();
            video.pause();
            return result;
          },
        };
      }, { url: master.href, height });
      return { id, page };
    }));
    return {
      start: () => Promise.all(players.map(({ page }) => page.evaluate(() => window.benchmarkPlayer.start()))),
      stop: () => Promise.all(players.map(async ({ id, page }) => {
        if (settings.captureDirectory) {
          const video = page.locator('video');
          if (await video.evaluate((element) => element.videoWidth > 0 && element.readyState >= 2)) {
            await video.screenshot({ path: join(settings.captureDirectory, `${id}-playback.png`), timeout: 5000 });
          }
        }
        return { live: id, ...await page.evaluate(() => window.benchmarkPlayer.stop()) };
      })),
      async close() {
        try {
          await browser.close();
        } finally {
          server.close();
        }
      },
    };
  } catch (error) {
    try {
      await browser?.close();
    } finally {
      server.close();
    }
    throw error;
  }
}
