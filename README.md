# Sports Consistency Engine & Discord Bot

A private, 100% free sports analytics engine and Discord bot for **NBA** and **NFL** player prop consistency, hit-rate scanning, threshold ladders, streaks, splits, and head-to-head matchups.

The core analytics and chart-rendering engine (`consistency_engine`) is completely decoupled from Discord (zero `discord` imports) and includes a versioned FastAPI bridge (`src/api`) so it can also power the **CourtSense macOS** app.

---

## Features & Slash Commands

### Core Commands
- **`/player`** — Evaluate any player's hit rate for a stat & threshold across `L5`, `L10`, `L15`, `L20`, or full `Season`, with interactive `Home/Away` toggles, window dropdowns, `CSV Export`, `Save Search`, and a dark-theme green/red bar chart PNG.
- **`/consistency`** — Auto-discover the strongest trends on today's (or any date's) slate without typing a stat or threshold:
  - **Fixed Window mode:** e.g. `100%` hit rates over `L10` / `L5` / `L15`.
  - **Consecutive Streak mode:** longest active consecutive-game streaks across meaningful prop ladders, ranked by **Highest Threshold** or **Longest Streak**.
  - Generates a dark-theme **Consistency Sheet PNG** with team logos, player positions, injury badges, averages, and active streaks.
- **`/scanner`** — Scan every player playing on the target slate for a specific stat + threshold (e.g., `20+ PTS` at `80%+` over `L10`), with sorting (`Hit Rate`, `Streak`, `Average`, `Margin`), `Hide Questionable` toggle, pagination, and CSV export.
- **`/ladder`** — Evaluate a player across multiple escalating thresholds (`15+`, `20+`, `25+`, `30+`, or custom comma-separated steps) with an escalating green-to-red **Ladder Card PNG**.

### Phase 2 / 3 Commands
- **`/streaks`** — Find the longest active consecutive-game hit streaks across the league/slate for a chosen stat & threshold.
- **`/splits`** — Compare `Overall`, `Home`, `Away`, `Wins`, `Losses`, `L5`, and `L10` splits side-by-side.
- **`/compare`** — Side-by-side comparison of 2–4 players on the same stat & threshold with a grouped chart PNG.
- **`/matchup`** — Head-to-head history vs an opponent + how that defense ranks against the player's position group.
- **`/watchlist`** — Personal watchlist (`add`, `remove`, `view`) showing each tracked player's current hit rate & streak.
- **`/saved`** — Manage saved `/player`, `/scanner`, and `/consistency` queries (`list`, `run`, `delete`).
- **`/daily`** — *(Admin)* Schedule automated daily `/consistency` sheet posts into a Discord channel at a set Eastern Time (e.g. `12:00`).
- **`/status`** — Check local database counts (teams, players, games, stat logs, injuries) and last sync timestamps.
- **`/sync`** — *(Admin)* Trigger an on-demand data sync for NBA or NFL (`lookback_days`).
- **`/help`** — In-Discord guide explaining commands, stat aliases, DNP rules, and push/equality rules.

---

## Important Analytics Rules

### Push / Equality Rule (Exact Line Hits)
- **`at_least` (`>=`, e.g., `20+ PTS` or `7+ REB`):** Recording the exact number counts as a **HIT**.
- **Whole-number `Over` / `Under` (e.g., `Over 7` or `Under 7`):** Recording `7` counts as a **HIT** (treated as inclusive `>= 7` / `<= 7`). The tooltip/footer shows how many hits landed exactly on the line (`On Line`).
- **Half-point lines (e.g., `Over 7.5` or `Under 7.5`):** Strictly greater than (`> 7.5`) or strictly less than (`< 7.5`).

### DNP vs. Zero-Stat Games
- **NBA:** Games marked `didNotPlay` or with `0` minutes played are counted as DNPs and **excluded** from the denominator (e.g., 10-game window checks a player's last 10 *active* games). Games where a player logged minutes (`> 0` seconds) and recorded `0` in a stat (e.g., `0 STL` or `0 3PM`) **do** count as `0` (a miss).
- **NFL:** Players who appeared in the box score (or logged snaps when using `nflreadpy`) count; inactive/bye weeks are excluded.

### Honest Data Disclaimer
Hit rates and streaks reflect historical performance only. They are **not** predictions or guarantees.

---

## Free Data Sources & Rate Limits

- **Primary Provider (`espn`):** Uses ESPN's free public JSON endpoints (`site.api.espn.com` / `site.web.api.espn.com`) for NBA & NFL schedules, rosters, box scores, and injuries.
  - **Important:** These ESPN endpoints are **unofficial** and undocumented; ESPN may change field names or rate limits without notice. To stay polite and reliable, all responses are throttled with a token-bucket rate limiter (`1.2 req/s` by default), cached in SQLite (`http_cache`), and retried with exponential backoff on `429`/`5xx`.
- **Optional NFL Provider (`nflreadpy`):** You can optionally install `nflreadpy` (`uv sync --extra nflreadpy`) and set `NFL_PROVIDER=nflreadpy` in `.env` to pull nflverse weekly stats + snap counts behind the exact same `SportsDataProvider` interface.

---

## Step-by-Step Setup Guide (Plain Language)

### Step 1: Create Your Discord Bot & Get a Token
1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and sign in.
2. Click **New Application**, name it (e.g. `Sports Consistency Bot`), and click **Create**.
3. Open **Bot** in the left sidebar:
   - Click **Reset Token** (or **Add Bot** → **Reset Token**) and copy the token somewhere safe. **Never share this token or commit it to GitHub.**
   - Under **Privileged Gateway Intents**, the bot only uses default slash-command intents (you do **not** need Message Content Intent).
4. Invite the bot to your Discord server:
   - Open **OAuth2** → **URL Generator** in the left sidebar.
   - Under **Scopes**, check:
     - `bot`
     - `applications.commands`
   - Under **Bot Permissions**, check:
     - `View Channels`
     - `Send Messages`
     - `Embed Links`
     - `Attach Files`
     - `Read Message History`
   - Copy the **Generated URL** at the bottom, paste it into your browser, choose your private server, and click **Authorize**.

### Step 2: Configure `.env`
Copy the example environment file and add your token:

```bash
cp .env.example .env
```

`.env` starts with a dot, so Finder hides it. On a Mac, open it with `open -e .env` (TextEdit) or use any code editor. Blank values such as `DISCORD_GUILD_ID=`, `NBA_SEASON=` and `NFL_SEASON=` are fine and mean "not set".

Open `.env` and set:

```env
DISCORD_TOKEN=paste_your_discord_bot_token_here
# Optional: put your Discord server's numeric ID here so slash commands appear instantly
# (without it, global slash commands can take up to 1 hour to appear).
# Right-click your server icon in Discord -> Copy Server ID (requires Developer Mode on).
DISCORD_GUILD_ID=
```

Leave `DATABASE_URL=sqlite+aiosqlite:///./data/consistency.db`, `NBA_PROVIDER=espn`, and `NFL_PROVIDER=espn` as their defaults.

---

## Running the Bot

### Option A: Docker Compose (Easiest & Recommended for 24/7 Hosting)

Make sure [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine + Compose on a small VPS like a $5–$6/mo Hetzner/DigitalOcean/Railway/Fly box) is installed.

1. Create an empty data folder so SQLite persists across restarts:
   ```bash
   mkdir -p data
   ```
2. Run a one-time initial data sync (last 30 days of NBA & NFL games):
   ```bash
   docker compose run --rm bot consistency-cli sync --league ALL --lookback-days 30 --lookahead-days 3
   ```
3. Start the bot in the background:
   ```bash
   docker compose up -d --build
   ```
4. Check logs to confirm it connected and synced slash commands:
   ```bash
   docker compose logs -f bot
   ```

To stop the bot later: `docker compose down`.

### Option B: Run Locally with `uv` (No Docker Required)

1. Install `uv` (fast Python package manager):
   - macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh` then **close and reopen Terminal** so the `uv` command is found. `uv` downloads the right Python (3.12+) automatically.
   - Windows PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Install dependencies:
   ```bash
   uv sync
   ```
3. Run your first sync (downloads teams, rosters, injuries, and the last 30 days of games):
   ```bash
   mkdir -p data
   uv run consistency-cli sync --league ALL --lookback-days 30 --lookahead-days 3
   uv run consistency-cli status
   ```
4. Start the Discord bot:
   ```bash
   uv run consistency-bot
   ```

Once running, scheduled background syncs automatically keep NBA & NFL box scores, schedules, and injury reports fresh every day (plus pre-slate injury refreshes).

---

## Reusing the Engine in CourtSense macOS (FastAPI Bridge)

The `consistency_engine` package has **no Discord dependencies** and can be imported directly in Python or exposed over HTTP via FastAPI:

```bash
uv sync --extra api
uv run uvicorn api.app:app --host 127.0.0.1 --port 8080
```

Available endpoints:
- `GET /v1/health`
- `GET /v1/status/{league}`
- `POST /v1/player` and `POST /v1/player/render` (PNG)
- `POST /v1/scanner`
- `POST /v1/consistency` and `POST /v1/consistency/render` (PNG)
- `POST /v1/ladder` and `POST /v1/ladder/render` (PNG)

Set `API_AUTH_TOKEN` in `.env` if exposing the API beyond `127.0.0.1`.

---

## Development & Tests

```bash
uv sync --extra dev --extra api
uv run ruff check src tests
uv run mypy src
uv run pytest -v
```
