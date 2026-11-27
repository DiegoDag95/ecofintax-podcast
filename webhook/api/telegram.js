// Webhook de Telegram -> despierta a GitHub Actions al instante.
// Variables de entorno en Vercel: TELEGRAM_BOT_TOKEN, GITHUB_TOKEN, GITHUB_REPO (p. ej. DiegoDag95/ecofintax-podcast)
import crypto from "node:crypto";

export default async function handler(req, res) {
  if (req.method !== "POST") return res.status(200).send("EcoFinTax webhook OK");
  const token = process.env.TELEGRAM_BOT_TOKEN || "";
  const secreto = crypto.createHash("sha256").update("ecofintax:" + token).digest("hex").slice(0, 40);
  if (req.headers["x-telegram-bot-api-secret-token"] !== secreto) return res.status(401).send("no");

  const update = typeof req.body === "string" ? JSON.parse(req.body) : req.body;
  const tg = (metodo, datos) =>
    fetch(`https://api.telegram.org/bot${token}/${metodo}`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(datos),
    }).catch(() => {});

  // Respuesta inmediata para que se note que ha llegado
  if (update.callback_query) {
    await tg("answerCallbackQuery", { callback_query_id: update.callback_query.id, text: "Recibido ⏳" });
  } else if (update.message?.chat?.id) {
    await tg("sendChatAction", { chat_id: update.message.chat.id, action: "typing" });
  }

  const r = await fetch(`https://api.github.com/repos/${process.env.GITHUB_REPO}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "ecofintax-webhook",
    },
    body: JSON.stringify({ event_type: "telegram", client_payload: { update } }),
  });
  if (!r.ok) console.error("GitHub", r.status, await r.text());
  return res.status(200).send("ok");
}
