# TikTok v2 — issue #581

Isolated pilot, NooPunk only. Existing collectors are unchanged. The frozen sixteen-field schema in schema.py is compulsory for every future v2 collector; extra metadata belongs inside source_json. No legacy schema migration or live testing on other hosts.

On NooPunk only, from the repository root, install the existing package with distributed dependencies and system ffmpeg/rclone. Configure private Allas access using allas-conf and rclone. Create a private bucket/prefix first.

    python -m pip install -e '.[distributed]'
    mkdir -p data/config
    cp collection/tiktok/tiktok.example.toml data/config/tiktok-v2.toml

Edit the ignored config: enable, set authorized accounts/searches/hashtags, and select the new isolated database. In a private environment file set MONGODB_URI (local, authenticated), REDIS_URL (local, authenticated, database 0), ALLAS_REMOTE (private rclone remote:bucket/prefix), TIKTOK_CAPTURE_TOKEN (random 32+ characters). Keep credentials out of Git and logs. Source that file from the repository root before running:

    python collection/tiktok/scraper.py capture --config data/config/tiktok-v2.toml

Temporarily load collection/tiktok/firefox/manifest.json via Firefox about:debugging; open its toolbar popup, set the capture token and enable. Visit configured TikTok surfaces. The capture server listens only on loopback. Do not expose databases or the server publicly.

Recovery and transfer commands (run every minute via cron with flock, private environment loaded and absolute repository/venv paths):

    python collection/tiktok/scraper.py recover --config data/config/tiktok-v2.toml
    python collection/tiktok/scraper.py handoff --config data/config/tiktok-v2.toml

Immediate archival is triggered at capture; recovery retries pending records. Handoff copies verified records to laclaugpt_data_analysis without deleting originals. The visualization transfer belongs to Data Analysis. No live Roihu handoff test yet. Redis is checked for readiness; MongoDB is durable state.

Limit the pilot to 50 records. Review errors, Allas checksum verification, and duplicate handling before expanding. Session-bound URLs may require authorized browser recapture; do not bypass restrictions. This first increment needs real Firefox/Allas smoke testing on NooPunk before release.
