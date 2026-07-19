# Steam Wishlist Notifier - Deployment Guide

This guide outlines how to build, run, and deploy the restructured multi-threaded FastAPI Steam Wishlist Notifier using Docker.

---

## 1. Local Deployment (via Docker)

To run the container locally on a network that does not restrict Steam:

### Build the Image
```bash
docker build -t steam-wishlist-notifier .
```

### Run the Container
Create the empty DB files and logs directory on your host to support persistent volume mounts:
```powershell
mkdir logs
New-Item -ItemType File -Force -Path "steam_data.db"
New-Item -ItemType File -Force -Path "discord_bot.db"
```

Run the container, binding directories to persist wishlist, logs, and Discord data:
```powershell
docker run -d --name steam-notifier `
  -p 8000:8000 `
  -p 8501:8501 `
  -v "C:\path\to\your\steam_data.db:/app/steam_data.db" `
  -v "C:\path\to\your\discord_bot.db:/app/discord_bot.db" `
  -v "C:\path\to\your\logs:/app/logs" `
  --env-file .env `
  --restart unless-stopped `
  steam-wishlist-notifier
```

---

## 2. Discord Bot Setup (Optional)

To enable the Discord bot integration:
1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create an Application.
2. In the **Bot** settings:
   - Copy the bot token and add it to your `.env` file as `DISCORD_BOT_TOKEN`.
   - Enable the **Message Content Intent** and **Server Members Intent** under **Privileged Gateway Intents**.
3. In the **OAuth2 URL Generator** settings:
   - Select the `bot` scope.
   - Under Bot Permissions, select `Manage Channels`, `Read Messages/View Channels`, `Send Messages`, and `Use Slash Commands`.
   - Use the generated URL to invite the bot to your server.
4. Set up alerts: In your Discord server channel, type `!setup` (or `/setup`) to configure where alerts go. Use `!add <link>` (or `/add`) to watchlist games.


---

## 2. Cloud Deployment (Recommended)

Since your local network (KAU) restricts Steam access, hosting on a cloud platform is the easiest way to bypass network blocks.

### Option A: Deploy to Railway (Easiest)
Railway detects `Dockerfile` automatically and deploys it in seconds.
1. Install [Railway CLI](https://nixpacks.com/docs/install) or connect your GitHub repository to [Railway](https://railway.app/).
2. Run `railway init` in the project directory, or create a new project in the web console and link your repository.
3. Add the environment variables from your `.env` to the Railway project settings:
   - `STEAM_ID`
   - `STEAM_COOKIE_SECURE`
   - `TWILIO_ACCOUNT_SID`
   - `TWILIO_AUTH_TOKEN`
   - `FROM_WHATSAPP`
   - `TO_WHATSAPP`
   - `GROQ_API_KEY`
   - `LLAMA_MODEL` (e.g., `llama-3.3-70b-versatile`)
   - `PORT` (set to `8000`)
4. In Railway Settings, ensure you click **Generate Domain** to get a public URL (e.g. `https://your-app.up.railway.app`).
5. Set your Twilio webhook to: `https://your-app.up.railway.app/whatsapp-webhook`.

### Option B: Deploy to Render
1. Create an account at [Render](https://render.com/).
2. Click **New +** and select **Web Service**.
3. Connect your GitHub repository.
4. Set the **Runtime** to `Docker`.
5. Under **Advanced**, add all variables from your `.env` file.
6. Once deployed, Render provides a public URL (e.g., `https://steam-notifier.onrender.com`).
7. Set your Twilio webhook to: `https://steam-notifier.onrender.com/whatsapp-webhook`.

---

## 3. Configuring Twilio WhatsApp Webhook

Once your application is running in the cloud or exposed locally:

1. Log in to your [Twilio Console](https://console.twilio.com/).
2. Go to **Messaging** > **Try it out** > **Send a WhatsApp message** (or your Sandbox settings).
3. Under **Sandbox Settings**, locate the field: **"When a message comes in"**.
4. Paste your public URL with the webhook path:
   ```
   https://<your-public-domain-or-ip>/whatsapp-webhook
   ```
5. Set the HTTP request method next to it to **POST**.
6. Click **Save**.

### Testing Local Deployment with ngrok
If you want to test locally on a non-restricted network before cloud deployment:
1. Run `ngrok http 8000` to create a secure tunnel.
2. Twilio Webhook URL: `https://<ngrok-id>.ngrok-free.app/whatsapp-webhook`.
