# GameFlix: auto-updating phone app (IGDB version)

A website that installs on your phone like an app. Every morning a script collects fresh game
data from IGDB and republishes it. The app checks for new data each time it opens. Nobody needs to do anything.

## One-time setup (about 20 minutes, on a computer)

### A. Get your IGDB keys (free, through Twitch)
1. Create a free account at https://www.twitch.tv
2. Turn on two-factor authentication: Settings > Security and Privacy > Set up two-factor authentication.
3. Open https://dev.twitch.tv/console and press "Register Your Application".
   - Name: anything unique, for example gameflix-yourname
   - OAuth Redirect URLs: http://localhost
   - Category: Website Integration
   - Client Type: Confidential
4. Press Create, then Manage on your new app. Copy the Client ID.
5. Press "New Secret" and copy the Client Secret. It is shown only once, so save it somewhere safe.

### B. Put the project on GitHub
1. Create a free account at https://github.com and make a new PUBLIC repository (for example "gameflix").
2. Unzip gameflix-auto.zip. Show hidden files so you can see the .github folder
   (Mac: Cmd+Shift+. | Windows: View > Show > Hidden items).
3. In your repository press "uploading an existing file", drag in EVERYTHING from the unzipped folder
   (including .github and static), then press Commit changes.
   Check that .github/workflows/daily.yml is listed.

### C. Add your keys as secrets
Repository > Settings > Secrets and variables > Actions > New repository secret. Add two secrets, named exactly:
- TWITCH_CLIENT_ID      (value: your Client ID)
- TWITCH_CLIENT_SECRET  (value: your Client Secret)

### D. Turn on publishing and run it
1. Settings > Pages > Build and deployment > Source: GitHub Actions.
2. Actions tab > "Update GameFlix daily" > Run workflow. Wait about two minutes for a green tick.
3. Your app is at https://YOURUSERNAME.github.io/REPOSITORY-NAME/
   From now on it refreshes itself every day (07:00 India time).

### E. Install on your phone
- Android (Chrome): open the address, tap Install (or menu > Install app).
- iPhone (Safari): Share button > Add to Home Screen.

## What the app does
- Rows: Game of the Year winners, top rated big-studio games, top rated indie games,
  popular but divisive games, and anticipated upcoming games. Search, genre, period and rating filters.
- Tap a game to see scores and about how many hours a normal playthrough takes.
- My games: your name, and your Want to play / Playing / Finished lists, with total hours ahead of you.
- Works offline after the first visit and updates itself when you are online.
- New Game of the Year winners are read from Wikipedia and checked against IGDB before being added.

## Things you can change
- config.json: studios and publishers, minimum scores, earliest year, row sizes.
- goty.json: the trusted winners list (new years are added by the script).

## If the workflow shows a red cross
Open the failed run, open the "Build the site" step, and read the last lines.
- "Set TWITCH_CLIENT_ID..." means a secret name is mistyped.
- "HTTP 400" or "403" on the Twitch token means the Client ID or Secret is wrong. Create a New Secret and update it.
- "HTTP 429" means too many requests. Run it again a few minutes later.

## Test on your own computer
    python build_site.py --mock                                   (fake data, no keys)
    TWITCH_CLIENT_ID=... TWITCH_CLIENT_SECRET=... python build_site.py
    python -m http.server -d site                                 (open http://localhost:8000)

## Notes
- Critic score = average of critic reviews on IGDB. Player score = IGDB user rating. IGN has no public data feed.
- Hours come from IGDB "time to beat" data. Some games have none and show "not available yet".
- Your profile is saved on the phone. "Save profile file" backs it up or moves it to another phone.
