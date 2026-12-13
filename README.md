# ig-copilot

Agente diario que monitorea cuentas y hashtags de Instagram, elige las publicaciones con más engagement de las últimas horas y te manda a Telegram un resumen de cada una con 2 borradores de comentario listos para copiar, más ideas de contenido original para tu propia cuenta. No publica ni comenta nada por vos: vos revisás y publicás a mano.

```
Apify (instagram-scraper) ──> Claude (resumen + 2 comentarios) ──> Telegram (HTML)
        scraper.py                     analyzer.py                    notifier.py
```

## Configuración

Editá `config.json`:

| Campo | Qué hace |
|---|---|
| `target_accounts` | Cuentas a monitorear (sin `@`). |
| `target_hashtags` | Hashtags a monitorear (sin `#`). |
| `excluded_accounts` | Cuentas que nunca se seleccionan aunque aparezcan en un hashtag (sin `@`). |
| `max_posts_per_source` | Posts que trae Apify por cada cuenta (default 3). |
| `max_posts_per_hashtag` | Posts que trae Apify por cada hashtag (default 10). Los hashtags usan el actor `apify/instagram-hashtag-scraper`, que cobra unos USD 0,0023 por resultado y no filtra por fecha, por eso conviene pedir más. |
| `hours_lookback` | Antigüedad máxima de los posts, en horas (default 24). |
| `top_posts_to_select` | Cuántos posts se analizan y envían (default 5). Orden: `likes + comentarios × 3`. |
| `content_ideas` | Cuántas ideas de contenido original para tu cuenta te sugiere cada día, a partir de lo que más funcionó en tu nicho (default 2; `0` lo desactiva). |
| `my_persona` | Tu perfil, tono y experiencia. Es lo que usa Claude para escribir con tu voz: cuanto más concreto, mejores comentarios. |

## Probarlo en local

Requiere Python 3.11+.

```bash
cd ig-copilot
python -m venv .venv
# Windows: .venv\Scripts\activate    |    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # en Windows: copy .env.example .env
# completá .env con tus 4 credenciales
python main.py
```

Cómo conseguir cada credencial:

- **APIFY_API_TOKEN**: [Apify Console → Settings → API & Integrations](https://console.apify.com/account/integrations). El plan gratuito incluye crédito mensual para el actor `apify/instagram-scraper`.
- **ANTHROPIC_API_KEY**: [Claude Console → API Keys](https://console.anthropic.com/settings/keys).
- **TELEGRAM_BOT_TOKEN**: hablale a [@BotFather](https://t.me/BotFather), enviá `/newbot` y copiá el token.
- **TELEGRAM_CHAT_ID**: mandale cualquier mensaje a tu bot y abrí `https://api.telegram.org/bot<TOKEN>/getUpdates`; el número está en `message.chat.id`. (Para un grupo, agregá el bot al grupo; el ID empieza con `-`.)

## Ejecutarlo gratis en GitHub Actions

> El workflow tiene que estar en la raíz del repositorio (`.github/workflows/`). Lo más simple es que la carpeta `ig-copilot` sea su propio repositorio.

1. Subí el proyecto a un repo de GitHub (el `.gitignore` ya excluye `.env`).
2. En el repo: **Settings → Secrets and variables → Actions → New repository secret** y creá estos 4 secrets con los mismos valores de tu `.env`:
   - `APIFY_API_TOKEN`
   - `ANTHROPIC_API_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. Andá a **Actions → IG Copilot diario → Run workflow** para probarlo a mano.

## Pedir el informe escribiéndole "informe" al bot

El informe no corre a una hora fija (los horarios programados de GitHub fallaban): se pide desde Telegram. Un Cloudflare Worker gratuito ([trigger/worker.js](trigger/worker.js)) recibe los mensajes del bot y, si vienen de tu chat y dicen `informe`, lanza el workflow. El bot te contesta al instante y el informe llega 2 o 3 minutos después. Mensajes de otras personas se ignoran.

Configuración (una sola vez):

1. **Token de GitHub**: [Settings → Developer settings → Fine-grained tokens → Generate new token](https://github.com/settings/personal-access-tokens/new). Repository access: *Only select repositories* → `ig-copilot`. Permissions → Repository → **Actions: Read and write**. Copiá el token.
2. **Secreto del webhook**: en la carpeta `ig-copilot`, corré `python trigger/set_webhook.py --secreto`. Genera `WEBHOOK_SECRET` y lo guarda en `.env`.
3. **Worker**: creá una cuenta gratuita en [Cloudflare](https://dash.cloudflare.com/) → **Workers & Pages → Create → Hello World**, nombralo `ig-copilot-trigger`, **Edit code**, pegá el contenido de `trigger/worker.js` y **Deploy**. En **Settings → Variables and Secrets** agregá, como *Secret*: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GH_TOKEN` (el del paso 1) y `WEBHOOK_SECRET` (el de `.env`). Copiá la URL del Worker (`https://ig-copilot-trigger.<tu-usuario>.workers.dev`).
4. **Conectar el bot**: `python trigger/set_webhook.py https://ig-copilot-trigger.<tu-usuario>.workers.dev`.
5. Escribile `informe` al bot.

Diagnóstico: `python trigger/set_webhook.py --estado` muestra si Telegram tiene errores al avisarle al Worker. Con el webhook activo, la URL `getUpdates` ya no muestra mensajes (para ver el chat id, desconectalo con `--quitar`).

## Notas

- Las cuentas privadas, inexistentes o sin posts recientes se registran en el log y se saltean sin cortar la ejecución.
- Si no hay posts nuevos, igual recibís un aviso en Telegram.
- El modelo por defecto es `claude-haiku-5-5` (el más económico; cuesta centavos por mes). Si querés comentarios de más calidad, cambialo con la variable opcional `ANTHROPIC_MODEL`, por ejemplo a `claude-sonnet-5-5`.
- Los comentarios son borradores: revisalos antes de publicarlos.
