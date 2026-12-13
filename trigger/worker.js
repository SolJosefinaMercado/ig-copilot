/**
 * ig-copilot · disparador por Telegram (Cloudflare Worker, plan gratuito).
 *
 * Telegram le avisa a este Worker cada vez que alguien le escribe al bot.
 * Si el mensaje viene de tu chat y dice "informe", el Worker lanza el
 * workflow de GitHub Actions y te contesta que el informe está en camino.
 *
 * Variables (Cloudflare → Worker → Settings → Variables and Secrets):
 *   TELEGRAM_BOT_TOKEN  token del bot (el mismo de .env)
 *   TELEGRAM_CHAT_ID    tu chat id (el mismo de .env); nadie más puede dispararlo
 *   WEBHOOK_SECRET      clave que Telegram manda en cada aviso (la genera set_webhook.py)
 *   GH_TOKEN            token de GitHub con permiso "Actions: Read and write" sobre ig-copilot
 *   GH_REPO             opcional, default "SolJosefinaMercado/ig-copilot"
 */

const TRIGGER_WORDS = ["informe", "/informe"];
const WORKFLOW_FILE = "daily_copilot.yml";
const DEFAULT_REPO = "SolJosefinaMercado/ig-copilot";

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("ig-copilot trigger OK");
    }

    // Solo aceptamos avisos que traigan la clave acordada con Telegram.
    const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
    if (!env.WEBHOOK_SECRET || secret !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("ok");
    }

    const message = update.message || update.edited_message;
    if (!message || typeof message.text !== "string") {
      return new Response("ok");
    }

    const chatId = String(message.chat.id);
    // Mensajes de otros chats se ignoran en silencio: cada informe gasta crédito de Apify y Claude.
    if (chatId !== String(env.TELEGRAM_CHAT_ID)) {
      return new Response("ok");
    }

    const word = normalize(message.text).split(/\s+/)[0].replace(/@\w+$/, "");

    if (TRIGGER_WORDS.includes(word)) {
      const result = await dispatchWorkflow(env);
      await reply(
        env,
        chatId,
        result.ok
          ? "Listo, estoy armando tu informe. Llega en 2 o 3 minutos."
          : `No pude lanzar el informe (GitHub respondió ${result.status}). Revisá el GH_TOKEN en Cloudflare.`,
      );
    } else if (word === "/start" || word === "/ayuda" || word === "ayuda") {
      await reply(env, chatId, 'Escribime "informe" y te armo el informe de Instagram en el momento.');
    }

    // Siempre 200: si no, Telegram reintenta el mismo mensaje.
    return new Response("ok");
  },
};

function normalize(text) {
  return text
    .trim()
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");
}

async function dispatchWorkflow(env) {
  const repo = env.GH_REPO || DEFAULT_REPO;
  const res = await fetch(
    `https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ig-copilot-trigger",
      },
      body: JSON.stringify({ ref: "main" }),
    },
  );
  return { ok: res.status === 204, status: res.status };
}

async function reply(env, chatId, text) {
  await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: chatId, text }),
  });
}
