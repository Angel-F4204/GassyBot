# Gas Price Discord Bot

A Discord bot that provides real-time gas price updates for specific states and sends scheduled notifications.

## Features
- **Real-time Gas Prices**: Fetch current prices using `!gas <state>`.
- **User Preferences**: Save your location with `!setlocation <state>` so you can just type `!gas`.
- **Scheduled Updates**: Automatically posts gas prices to your channel every hour.
- **Reliability**: Uses CollectAPI with an EIA (Energy Information Administration) fallback for data.

## Setup & Local Running

1.  **Install Requirements**
    ```bash
    pip install -r requirements.txt
    ```

2.  **Environment Variables**
    Create a `.env` file in this directory with the following secrets:
    ```env
    DISCORD_BOT_TOKEN=your_discord_bot_token
    COLLECT_API_KEY=your_collectap_key
    EIA_API_KEY=your_eia_api_key
    ```

3.  **Run the Bot**
    ```bash
    python dBot.py
    ```

## ☁️ How to Host 24/7 (Deployment)

To keep the bot running constantly without your computer, use a cloud provider. This project includes a `Procfile` ready for deployment.

### Option 1: Railway (Recommended - Easiest)
1.  **Upload to GitHub**: Push this code to a new GitHub repository.
2.  **Sign Up**: Go to [railway.app](https://railway.app/) and sign in with GitHub.
3.  **New Project**: Click "New Project" -> "Deploy from GitHub repo" -> Select this repo.
4.  **Variables**: 
    - Go to the "Variables" tab in your new project.
    - Add your secrets: `DISCORD_BOT_TOKEN`, `COLLECT_API_KEY`, `EIA_API_KEY`.
5.  **Deploy**: Railway will automatically build using the `Procfile` and start your bot!

### Option 2: Fly.io (Command Line)
1.  **Install CLI**: Download `flyctl`.
2.  **Login**: `fly auth login`
3.  **Launch**: Run `fly launch` in this folder.
4.  **Secrets**: Set secrets using `fly secrets set DISCORD_BOT_TOKEN=...`

### Option 3: Heroku
1.  **Install CLI**: Download Heroku CLI.
2.  **Create**: `heroku create`
3.  **Secrets**: Set env vars in the dashboard or via CLI.
4.  **Deploy**: `git push heroku main`

## 📱 Phone App

The web app (`/`) installs on a phone like a regular app: open your deployed link, then
**Safari → Share → Add to Home Screen** (iPhone) or **Chrome → ⋮ → Install app** (Android).
It has a Home screen with the cheapest gas near you, a Map tab, and an Account tab
for saved stations, your usual fuel, and a home zip code.

The map is drawn from [OpenFreeMap](https://openfreemap.org) vector tiles (free, no key or account;
the on-map credit is required), recolored in `templates/index.html`. Phones without WebGL, or when
OpenFreeMap can't be reached, get OpenStreetMap's standard tiles instead. "Search this area" is an
ordinary price search, so it counts against the same daily limits.

Prices come live from Google Maps (`GOOGLE_PLACES_API_KEY`). Results are cached for 10 minutes.

- **Cheapest / Best value.** Best value counts a full tank plus the drive there and back, using the
  MPG and tank size from the Account tab (25 MPG and 15 gallons until changed).
- **Old prices.** A price over 3 days old is marked "May be outdated" and never wins over a newer one.
- **Zip and town searches** first find the place on the map, then search around it like "near me".
- **Which stations show up.** One lookup returns the nearest 20 within 16 km (about 10 miles). All of
  them are listed, including those with no price. In busy areas the 20 may all be much closer than
  that; getting more would take extra paid lookups.

Settings (environment variables):

| Name | Default | What it does |
| --- | --- | --- |
| `PLACES_DAILY_LIMIT` | 30 | Price lookups a day for everyone together. Zip/town location lookups get the same number, counted separately. |
| `PLACES_PER_PERSON_LIMIT` | 10 | Successful searches a day for one person (by IP address). Saved results don't count. |
| `CLIENT_IP_HEADER` | automatic | Only for hosts other than Render and Railway: the header their proxy puts the visitor's IP in. |

Failed Google calls don't count against either limit. To protect the bill, 3 failures in 10 minutes
pause that person, 8 pause everyone, and a day can't have more failed calls than `PLACES_DAILY_LIMIT`.

A zip or town search also makes one location lookup (Text Search Pro: $32 per 1,000 after 5,000 free a
month; a price lookup is $40 per 1,000 after 1,000 free, as of Dec 2026).

### Tests

```bash
python -m unittest discover -s tests -t .
node --test tests/ranking.test.js
```

### Optional: Firebase login (Google + email)

Without these variables the app works with no accounts, and saved stations stay on the phone.
With them, people can sign in and their saved stations follow them to every device.

1. Create a project at [console.firebase.google.com](https://console.firebase.google.com/), then add a **Web app** to it.
2. **Authentication → Sign-in method**: turn on **Google** and **Email/Password**.
3. **Authentication → Settings → Authorized domains**: add your Railway domain (e.g. `gassybot-production.up.railway.app`).
4. **Firestore Database → Create database**, then paste the contents of `firestore.rules` into the **Rules** tab and publish.
5. Copy the web app's config values into your environment (Railway Variables or `.env`):
    ```env
    FIREBASE_API_KEY=...
    FIREBASE_AUTH_DOMAIN=your-project.firebaseapp.com
    FIREBASE_PROJECT_ID=your-project
    FIREBASE_APP_ID=...
    ```

## Next steps

Live at https://gassybot.onrender.com (Render free tier, deploys from `main`). Status as of Dec 2026: working and up to date.

- [ ] **Check after deploying:** search a real zip (the tests use a mocked Google), and that the
      per-person limit counts two different connections (Wi-Fi and cellular) separately.
- [ ] **Daily lookup limits reset when the free server sleeps.** The counters in `places.py` are in memory. Store it
      somewhere that survives restarts if it ever matters (it hasn't so far).
- [ ] *(Optional)* Firebase sign-in, only if saved stations should follow you to a second device. Steps are above.
- [ ] *(Optional)* The Discord bot part isn't hosted. It only runs when `DISCORD_BOT_TOKEN` is set.
- `feature/gas-near-me` and `main` hold the same commits, so no merge is needed.
