# Remote quick start (standalone binary — no Python, no pip)

    chmod +x hdtui-linux-amd64
    ./hdtui-linux-amd64

Optional but recommended for 16-connection/mirror-split downloads:

    apt install aria2        # or: brew install aria2 / dnf install aria2

Optional: FlareSolverr for the Cloudflare-protected sites
(mkvbase, psarips, best-moviez, free-movies, tuktukcinemas, ...):

    docker run -d --name flaresolverr -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest
    export HDTUI_FLARESOLVERR=http://127.0.0.1:8191

Solved sessions are cached per-site (~1 h); after the first solve the tool
talks to the site directly. Hardened Cloudflare (EgyDead, p.111477.xyz file
host) cannot be passed by FlareSolverr and stays browser-only.

Netflix menus additionally need the project folder (download-netflix.sh + yt-dlp).
