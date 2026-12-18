# ReelDrop Backend API (Python Flask + yt-dlp + FFmpeg)

## Render par Deploy Karne ke Steps
1. **GitHub** par ek naya repo banayein (e.g. `reeldrop-backend`) aur is zip ke saare files (`app.py`, `requirements.txt`, `Dockerfile`, `render.yaml`) upload kar dein.
2. [render.com](https://render.com) par GitHub se login karein → **New +** → **Web Service**.
3. Apna `reeldrop-backend` repo select karein → Runtime: **Docker** → Plan: **Free** → **Create Web Service**.
4. Deploy complete hone par Render aapko ek live URL dega (jaise `https://reeldrop-backend.onrender.com`).
5. Woh URL copy karke ReelDrop frontend se connect kar dein!

**Legal Note:** Only download content you own or have permission to save. Respect copyright and platform Terms of Service.
