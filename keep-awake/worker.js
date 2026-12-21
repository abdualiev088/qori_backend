// Keeps the Qori API on Render's free plan awake (it sleeps after 15 min).
// Cron Trigger every 10 minutes calls scheduled(), which pings /health.
//
// Deployed by hand as the Cloudflare Worker "qori-keep-awake" (account
// appsforteammates, Cron Trigger "every 10 minutes"). This file is the
// copy of what runs there: paste it into the dashboard editor to change it.
const HEALTH_URL = "https://qori-api.onrender.com/health";

async function ping() {
  const started = Date.now();
  try {
    const res = await fetch(HEALTH_URL);
    const line = "health " + res.status + " in " + (Date.now() - started) + " ms";
    console.log(line);
    return line;
  } catch (err) {
    const line = "health failed after " + (Date.now() - started) + " ms: " + err;
    console.error(line);
    return line;
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(ping());
  },
  // Opening the worker URL runs one ping and shows the result.
  async fetch() {
    return new Response(await ping());
  },
};
