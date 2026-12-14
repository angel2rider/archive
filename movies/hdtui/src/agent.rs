//! Native port of the HDHub4u bypass chain (formerly hdhub4u_bypass.py +
//! hdhub_agent.py). One static binary, no Python, no pip — reqwest + regex.
//!
//! movie page -> hubdrive/hubcdn -> hubcloud -> gamerxyt -> final direct links
//! obfuscated links -> hblinks.lol archive fallback (size-verified)

use regex::Regex;
use serde_json::Value;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, LazyLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tokio::sync::Mutex as AsyncMutex;
use tokio::task::JoinSet;

pub const UA: &str = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) \
    AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36";

const HBLINKS_API: &str = "https://hblinks.lol/wp-json/wp/v2/search";

const FINAL_HOSTS: [&str; 10] = [
    "r2.cloudflarestorage.com",
    "r2.dev",
    "pixeldrain",
    "fuckingfast",
    "pixel.hubcloud",
    "gpdl.hubcloud",
    "t3dl.php",
    "drive.google",
    "googleusercontent",
    "workers.dev",
];

/// Release metadata words that must not count against a title match.
const META_TOKENS: [&str; 44] = [
    "hindi", "english", "tamil", "telugu", "malayalam", "kannada", "punjabi",
    "dual", "audio", "webrip", "web", "dl", "webdl", "ds4k", "hdrip", "bluray",
    "full", "movie", "series", "season", "episode", "ep", "org", "dubbed",
    "x264", "x265", "hevc", "avc", "esub", "esubs", "imax", "hdr", "sdr",
    "multi", "aac", "10bit", "480p", "720p", "1080p", "2160p", "4k", "uncut",
    "remastered", "dub",
];

// -------------------------------------------------------------- data types
/// One sitemap entry, pre-normalised once at load time so that scoring a
/// 15k-post catalog costs no per-query regex work.
#[derive(Clone, Debug)]
struct CatalogItem {
    url: String,
    title: String,
    norm: String,
    tokens: Vec<String>,
    year: Option<String>,
    /// which site this entry came from ("hdhub" | "ttv")
    source: &'static str,
}

impl CatalogItem {
    fn new(url: String, title: String) -> Self {
        Self::with_source(url, title, "hdhub")
    }

    fn with_source(url: String, title: String, source: &'static str) -> Self {
        let norm = normalize_title(&title).to_lowercase();
        let tokens = RE_TOKEN.find_iter(&norm).map(|m| m.as_str().to_string()).collect();
        let year = RE_YEAR.find(&title).map(|m| m.as_str().to_string());
        Self { url, title, norm, tokens, year, source }
    }
}

/// A query, normalised once, for fast scoring.
struct Prepared {
    norm: String,
    tokens: Vec<String>,
}

fn prepare(title: &str) -> Prepared {
    let norm = normalize_title(title).to_lowercase();
    let tokens = RE_TOKEN.find_iter(&norm).map(|m| m.as_str().to_string()).collect();
    Prepared { norm, tokens }
}

#[derive(Clone, Debug)]
pub struct Match {
    pub title: String,
    pub url: String,
    pub score: f64,
    /// which provider this match is from ("hdhub" | "ttv")
    pub source: &'static str,
}

#[derive(Clone, Debug)]
pub struct Link {
    pub name: String,
    pub url: String,
    /// real file name from Content-Disposition once verified
    pub filename: Option<String>,
    /// total file size from Content-Range once verified
    pub size: Option<u64>,
    /// the server honours ranged GETs (206). Google Drive does not, so a
    /// multi-connection download of it fails — it must go single-stream.
    pub ranged: bool,
}

#[derive(Clone, Debug)]
pub struct Quality {
    pub label: String,
    pub server: String,
    pub resolved_via: String,
    pub links: Vec<Link>,
    pub best: Option<Link>,
}

#[derive(Clone, Debug, Default)]
pub struct ImdbInfo {
    pub id: String,
    pub title: String,
    pub year: Option<i64>,
}

#[derive(Default)]
pub struct ResolveResult {
    pub title: Option<String>,
    pub url: Option<String>,
    pub matches: Vec<Match>,
    pub imdb: Option<ImdbInfo>,
    pub domain: Option<String>,
    pub qualities: Vec<Quality>,
    pub error: Option<String>,
}

// ------------------------------------------------------------------ regexes
macro_rules! re {
    ($e:expr) => { LazyLock::new(|| Regex::new($e).unwrap()) };
}

static RE_TAGS: LazyLock<Regex> = re!(r"<[^>]*>");
static RE_WS: LazyLock<Regex> = re!(r"\s+");
static RE_HDHUB: LazyLock<Regex> = re!(r"(?i)\b(www\.)?hdhub4u\.[a-z]+\b");
static RE_ENT: LazyLock<Regex> = re!(r"&#x[0-9a-fA-F]+;");
static RE_QUALITY_WORDS: LazyLock<Regex> =
    re!(r"(?i)\b(WEB-DL|WEBRip|DS4K|HDRip|BluRay|HDTC|Full Movie)\b");
static RE_YEAR_KEEP: LazyLock<Regex> = re!(r"^(.+?\b(?:19|20)\d{2})");
static RE_DANGLING_YEAR: LazyLock<Regex> = re!(r"\s*\((?:19|20)\d{2}\s*$");
static RE_OPEN_PAREN: LazyLock<Regex> = re!(r"\s*\(\s*$");
static RE_TRAILING_JUNK: LazyLock<Regex> = re!(r"[\s(\-:]+$");
static RE_2160: LazyLock<Regex> = re!(r"2160");
static RE_4K: LazyLock<Regex> = re!(r"\b4k\b");
static RE_HUBCLOUD_LINK: LazyLock<Regex> =
    re!(r"https://hubcloud\.[a-z]+/drive/[a-zA-Z0-9]+");
static RE_GAMERXYT: LazyLock<Regex> =
    re!(r#"https://gamerxyt\.com/hubcloud\.php\?[^"']+"#);
static RE_SIZE_LABEL: LazyLock<Regex> = re!(r"(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB)");
static RE_HUBCLOUD_SIZE: LazyLock<Regex> = re!(r"(?i)File Size[^0-9]{0,80}([\d.]+)\s*(TB|GB|MB|KB)");
static RE_ANCHOR: LazyLock<Regex> =
    re!(r#"(?s)<a\s+([^>]*?)href="([^"]+)"([^>]*)>(.*?)</a>"#);
static RE_DL_NAME: LazyLock<Regex> = re!(r"(?i)Download\s*(?:File\s*)?\[([^\]]+)\]");
static RE_QUALITY_LABEL: LazyLock<Regex> = re!(r"\d{3,4}p|4K|2160p");
static RE_GOOGLE_DRIVE: LazyLock<Regex> =
    re!(r#"https://drive\.google\.com/(?:file/d/|uc\?)[^\s"'<>\\]+"#);
static RE_GD_USERCONTENT: LazyLock<Regex> =
    re!(r#"https://video-downloads\.googleusercontent\.com/[^\s"'<>\\]+"#);
static RE_MEDIAFIRE: LazyLock<Regex> =
    re!(r#"https://www\.mediafire\.com/file/[^\s"'<>\\]+"#);
static RE_H1: LazyLock<Regex> = re!(r"(?s)<h1[^>]*>(.*?)</h1>");
static RE_TITLE: LazyLock<Regex> = re!(r"(?s)<title>(.*?)</title>");
static RE_YEAR: LazyLock<Regex> = re!(r"\b(19|20)\d{2}\b");
static RE_TOKEN: LazyLock<Regex> = re!(r"[a-z0-9]+");
static RE_JS_URL: LazyLock<Regex> = re!(r"(?i)^javascript");
static RE_LOC: LazyLock<Regex> = re!(r"<loc>\s*([^<\s]+)\s*</loc>");

// ---------------------------------------------------------------- utilities
pub fn clean_text(s: &str) -> String {
    let t = RE_TAGS.replace_all(s, " ").to_string();
    let t = t
        .replace("&#038;", "&")
        .replace("&amp;", "&")
        .replace("&#8211;", "-")
        .replace("&#8217;", "'")
        .replace('\u{200b}', " ");
    RE_WS.replace_all(&t, " ").trim().to_string()
}

pub fn normalize_title(title: &str) -> String {
    let mut t = RE_HDHUB.replace_all(title, "").to_string();
    t = RE_ENT.replace_all(&t, " ").to_string();
    t = t.split('[').next().unwrap_or("").to_string();
    t = RE_QUALITY_WORDS.replace_all(&t, "").to_string();
    t = RE_WS.replace_all(&t, " ").trim().to_string();
    if let Some(m) = RE_YEAR_KEEP.captures(&t) {
        let cut = RE_DANGLING_YEAR.replace(&m[1], "").to_string();
        t = cut;
    }
    let t = RE_OPEN_PAREN.replace(&t, "").to_string();
    let t = RE_TRAILING_JUNK.replace(&t, "").to_string();
    t.trim().to_string()
}

pub fn quality_res(text: &str) -> Option<&'static str> {
    let t = text.to_lowercase();
    if RE_2160.is_match(&t) || RE_4K.is_match(&t) {
        return Some("2160");
    }
    for r in ["1080", "720", "480", "360"] {
        if t.contains(r) {
            return Some(r);
        }
    }
    None
}

fn size_to_bytes(num: f64, unit: &str) -> Option<f64> {
    let mult = match unit.to_uppercase().as_str() {
        "TB" => 1024f64.powi(4),
        "GB" => 1024f64.powi(3),
        "MB" => 1024f64.powi(2),
        "KB" => 1024f64,
        _ => return None,
    };
    Some(num * mult)
}

pub fn parse_size_label(text: &str) -> Option<f64> {
    let m = RE_SIZE_LABEL.captures(text)?;
    size_to_bytes(m[1].parse().ok()?, &m[2])
}

fn parse_hubcloud_size(html: &str) -> Option<f64> {
    let m = RE_HUBCLOUD_SIZE.captures(html)?;
    size_to_bytes(m[1].parse().ok()?, &m[2])
}

pub fn url_filename(url: &str) -> String {
    if let Some(i) = url.find("filename%3D%22") {
        let rest = &url[i + 13..];
        if let Some(j) = rest.find("%22") {
            return rest[..j].to_string();
        }
    }
    let path = url.split('?').next().unwrap_or(url);
    let tail = path.trim_end_matches('/').rsplit('/').next().unwrap_or("");
    if tail.is_empty() {
        "download.bin".to_string()
    } else {
        tail.to_string()
    }
}

/// `attachment; filename="Movie 1080p.mkv"; filename*=UTF-8''Movie%201080p.mkv`
fn filename_from_disposition(cd: &str) -> Option<String> {
    let pick = |key: &str| -> Option<String> {
        let idx = cd.find(key)?;
        let rest = &cd[idx + key.len()..];
        let val = if let Some(stripped) = rest.strip_prefix('*') {
            let v = stripped.trim_start_matches('=');
            let v = v.split('\'').last().unwrap_or(v);
            v.split(';').next().unwrap_or(v).trim().to_string()
        } else {
            let v = rest.trim_start_matches('=');
            v.trim_start_matches('"').split('"').next().unwrap_or(v).to_string()
        };
        let decoded = percent_decode(&val);
        let name = decoded.rsplit('/').next().unwrap_or(&decoded).trim().to_string();
        if name.is_empty() { None } else { Some(name) }
    };
    pick("filename").or_else(|| pick("name"))
}

fn percent_decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).unwrap_or("");
            if let Ok(b) = u8::from_str_radix(hex, 16) {
                out.push(b);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

/// Sibling links serving the exact same file -> aria2c splits across their
/// hosts (16 connections each instead of 16 total).
pub fn mirror_urls(links: &[Link], best_url: &str, limit: usize) -> Vec<String> {
    let target = url_filename(best_url);
    links
        .iter()
        .filter(|l| l.url != best_url && url_filename(&l.url) == target)
        .take(limit.saturating_sub(1))
        .map(|l| l.url.clone())
        .collect()
}

pub fn pick_best(links: &[Link]) -> Option<Link> {
    for needle in [
        "r2.cloudflarestorage.com",
        "r2.dev",
        "t3dl.php",
        "pixel.hubcloud",
        "pixeldrain",
        "fuckingfast",
    ] {
        if let Some(l) = links.iter().find(|l| l.url.contains(needle)) {
            return Some(l.clone());
        }
    }
    links.first().cloned()
}

/// A readable server name for a direct link, used when the page gives none.
fn server_label(url: &str) -> String {
    for (needle, label) in [
        ("r2.cloudflarestorage.com", "FSL Server"),
        ("r2.dev", "FSLv2 Server"),
        ("pixeldrain", "PixelServer"),
        ("pixel.hubcloud", "10Gbps Server"),
        ("gpdl.hubcloud", "10Gbps Server"),
        ("fuckingfast", "Buzz Server"),
        ("googleusercontent", "Google Drive"),
        ("drive.google", "Google Drive"),
        ("mediafire", "MediaFire"),
        ("t3dl.php", "T3 Server"),
        ("workers.dev", "Mirror"),
    ] {
        if url.contains(needle) {
            return label.to_string();
        }
    }
    let host = url.split("://").nth(1).unwrap_or(url).split('/').next().unwrap_or("");
    first(host, 24)
}

fn first_match<'a>(re: &Regex, text: &'a str) -> Option<&'a str> {
    re.find(text).map(|m| m.as_str())
}

// -------------------------------------------------------------------- agent
#[derive(Clone)]
pub struct Agent {
    http: reqwest::Client,
    domain: Arc<AsyncMutex<Option<String>>>,
    /// FlareSolverr endpoint (HDTUI_FLARESOLVERR), if configured
    solver: Option<String>,
    /// solved Cloudflare sessions per host: (cookie header, user agent)
    cf_sessions: Arc<AsyncMutex<HashMap<String, (String, String)>>>,
    catalog: Arc<AsyncMutex<Option<Arc<Vec<CatalogItem>>>>>,
    /// pages fetched (or prefetched) this session, keyed by URL
    pages: Arc<AsyncMutex<HashMap<String, Arc<String>>>>,
    cache_dir: Arc<PathBuf>,
    catalog_failed: Arc<AsyncMutex<bool>>,
    imdb_cache: Arc<AsyncMutex<Option<HashMap<String, ImdbInfo>>>>,
    inflight: Arc<AsyncMutex<HashMap<String, Arc<AsyncMutex<()>>>>>,
}

impl Agent {
    pub fn new() -> Self {
        // tuned for many small HTTPS round trips to a handful of hosts:
        // keep connections warm, no Nagle delay, big idle pool
        let http = reqwest::Client::builder()
            .user_agent(UA)
            .gzip(true)
            .tcp_nodelay(true)
            .tcp_keepalive(Duration::from_secs(60))
            .pool_max_idle_per_host(32)
            .pool_idle_timeout(Duration::from_secs(300))
            .connect_timeout(Duration::from_secs(5))
            .timeout(Duration::from_secs(30))
            .build()
            .expect("reqwest client");
        Self {
            http,
            solver: std::env::var("HDTUI_FLARESOLVERR")
                .ok()
                .filter(|v| !v.trim().is_empty()),
            cf_sessions: Arc::new(AsyncMutex::new(HashMap::new())),
            domain: Arc::new(AsyncMutex::new(None)),
            catalog: Arc::new(AsyncMutex::new(None)),
            pages: Arc::new(AsyncMutex::new(HashMap::new())),
            cache_dir: Arc::new(cache_dir()),
            catalog_failed: Arc::new(AsyncMutex::new(false)),
            imdb_cache: Arc::new(AsyncMutex::new(None)),
            inflight: Arc::new(AsyncMutex::new(HashMap::new())),
        }
    }

    async fn get(&self, url: &str, referer: Option<&str>) -> Option<String> {
        {
            let pages = self.pages.lock().await;
            if let Some(hit) = pages.get(url) {
                return Some(hit.to_string());
            }
        }
        // one request per URL, even when six qualities ask at the same instant
        let gate = {
            let mut inflight = self.inflight.lock().await;
            inflight
                .entry(url.to_string())
                .or_insert_with(|| Arc::new(AsyncMutex::new(())))
                .clone()
        };
        let _guard = gate.lock().await;
        {
            let pages = self.pages.lock().await;
            if let Some(hit) = pages.get(url) {
                return Some(hit.to_string());
            }
        }
        let mut req = self.http.get(url);
        if let Some(r) = referer {
            req = req.header("Referer", r);
        }
        let mut body = match req.send().await {
            Ok(resp) if resp.status().is_success() => resp.text().await.ok(),
            Ok(resp) => {
                let code = resp.status().as_u16();
                let head = resp.text().await.unwrap_or_default();
                if (code == 403 || code == 503 || code == 429)
                    && (head.to_lowercase().contains("just a moment")
                        || head.contains("challenge-platform")
                        || head.to_lowercase().contains("attention required"))
                {
                    // Cloudflare challenge: solve it (FlareSolverr) or give up
                    self.solve_cf(url).await
                } else {
                    None
                }
            }
            Err(_) => None,
        }?;
        if body.len() < 262_144 {
            let mut pages = self.pages.lock().await;
            if pages.len() > 96 {
                pages.clear();
            }
            pages.insert(url.to_string(), Arc::new(body.clone()));
        }
        Some(body)
    }

    fn is_cf_challenge(status: u16, body: &str) -> bool {
        (status == 403 || status == 503 || status == 429)
            && (body.to_lowercase().contains("just a moment")
                || body.contains("challenge-platform")
                || body.to_lowercase().contains("attention required"))
    }

    /// Solve a Cloudflare challenge through FlareSolverr (HDTUI_FLARESOLVERR),
    /// harvest cf_clearance + the browser UA into the session cache, and
    /// return the page HTML. Solves are cached ~1h per host.
    async fn solve_cf(&self, url: &str) -> Option<String> {
        let solver = self.solver.as_ref()?;
        let host = url
            .split("://")
            .nth(1)?
            .split('/')
            .next()?
            .to_string();

        // fresh solved session on disk?
        if let Some((cookie, ua)) = self.load_cf_session(&host).await {
            self.cf_sessions
                .lock()
                .await
                .insert(host.clone(), (cookie.clone(), ua.clone()));
            if let Some(html) = self.get_with_cf(url, &cookie, &ua).await {
                return Some(html);
            }
        }

        let started = std::time::Instant::now();
        let body = serde_json::json!({
            "cmd": "request.get",
            "url": url,
            "maxTimeout": 120_000u64,
        });
        let resp = self
            .http
            .post(format!("{solver}/v1"))
            .json(&body)
            .timeout(Duration::from_secs(150))
            .send()
            .await
            .ok()?;
        let v: Value = resp.json().await.ok()?;
        if v.get("status").and_then(|s| s.as_str()) != Some("ok") {
            eprintln!(
                "[flaresolverr] could not solve {} ({})",
                host,
                v.get("message").and_then(|m| m.as_str()).unwrap_or("?")
            );
            return None;
        }
        let ua = v["solution"]["userAgent"].as_str().unwrap_or(UA).to_string();
        let mut cookie = String::new();
        for c in v["solution"]["cookies"].as_array().unwrap_or(&vec![]) {
            let name = c["name"].as_str().unwrap_or("");
            let value = c["value"].as_str().unwrap_or("");
            if !name.is_empty() {
                if !cookie.is_empty() {
                    cookie.push_str("; ");
                }
                cookie.push_str(name);
                cookie.push('=');
                cookie.push_str(value);
            }
        }
        if cookie.is_empty() {
            return None;
        }
        self.cf_sessions
            .lock()
            .await
            .insert(host.clone(), (cookie.clone(), ua.clone()));
        self.save_cf_session(&host, &cookie, &ua).await;
        eprintln!("[flaresolverr] solved {} in {:?}", host, started.elapsed());
        let html = v["solution"]["response"].as_str().map(|s| s.to_string());
        // warm the direct path: subsequent fetches skip the solver entirely
        if let Some(html) = html.clone() {
            let mut pages = self.pages.lock().await;
            pages.insert(url.to_string(), Arc::new(html.clone()));
        }
        html
    }

    async fn get_with_cf(&self, url: &str, cookie: &str, ua: &str) -> Option<String> {
        let resp = self
            .http
            .get(url)
            .header(reqwest::header::USER_AGENT, ua)
            .header(reqwest::header::COOKIE, cookie)
            .send()
            .await
            .ok()?;
        if resp.status().is_success() {
            resp.text().await.ok()
        } else {
            None
        }
    }

    fn cf_cache_path(&self, host: &str) -> PathBuf {
        self.cache_dir.join(format!("cf-{}.json", host))
    }

    async fn load_cf_session(&self, host: &str) -> Option<(String, String)> {
        let path = self.cf_cache_path(host);
        let raw = tokio::fs::read_to_string(path).await.ok()?;
        let v: Value = serde_json::from_str(&raw).ok()?;
        let ts = v["ts"].as_i64()?;
        if (ts as i64) + 3600 < chrono_now() {
            return None; // cf_clearance is typically valid ~30m-2h
        }
        Some((
            v["cookie"].as_str()?.to_string(),
            v["ua"].as_str()?.to_string(),
        ))
    }

    async fn save_cf_session(&self, host: &str, cookie: &str, ua: &str) {
        let path = self.cf_cache_path(host);
        if let Some(dir) = path.parent() {
            let _ = tokio::fs::create_dir_all(dir).await;
        }
        let v = serde_json::json!({"cookie": cookie, "ua": ua, "ts": chrono_now()});
        let _ = tokio::fs::write(path, serde_json::to_string(&v).unwrap_or_default()).await;
    }

    /// cf_clearance + matching UA for a URL's host, if we have a solved session
    pub async fn cf_session_for(&self, url: &str) -> Option<(String, String)> {
        let host = url.split("://").nth(1)?.split('/').next()?.to_string();
        let mem = self.cf_sessions.lock().await.get(&host).cloned();
        if let Some(s) = mem {
            return Some(s);
        }
        self.load_cf_session(&host).await
    }

    /// Fetch pages in the background so the user's next pick is instant.
    pub fn prefetch_pages(&self, urls: &[String]) {
        for url in urls.iter().take(3) {
            let agent = self.clone();
            let url = url.clone();
            if url.is_empty() {
                continue;
            }
            tokio::spawn(async move {
                let cached = agent.pages.lock().await.contains_key(&url);
                if !cached {
                    let _ = agent.get(&url, None).await;
                }
            });
        }
    }

    /// Warm the session before the user has typed anything: find the live
    /// domain, load the catalog, and open TLS to the three hosts the resolve
    /// chain always hits. Everything after this is server latency.
    pub async fn warm(&self) {
        let domain = self.find_domain().await;
        let hosts = ["https://hubdrive.blog/", "https://hubcloud.mov/", "https://gamerxyt.com/"];
        let mut set = JoinSet::new();
        for h in hosts {
            let http = self.http.clone();
            set.spawn(async move {
                let _ = http
                    .get(h)
                    .header(reqwest::header::RANGE, "bytes=0-0")
                    .timeout(Duration::from_secs(4))
                    .send()
                    .await;
            });
        }
        if domain.is_some() {
            let _ = self.catalog().await;
        }
        while set.join_next().await.is_some() {}
    }

    pub async fn imdb_to_title(&self, imdb_id: &str) -> Option<ImdbInfo> {
        let imdb_id = imdb_id.trim().to_lowercase();
        if !imdb_id.starts_with("tt") || imdb_id.len() < 3 {
            return None;
        }
        if let Some(hit) = self.imdb_lookup_cached(&imdb_id).await {
            return Some(hit);
        }
        let c = imdb_id.as_bytes()[2] as char;
        let url = format!("https://v2.sg.media-imdb.com/suggestion/{c}/{imdb_id}.json");
        let text = self.get(&url, None).await?;
        let v: Value = serde_json::from_str(&text).ok()?;
        for d in v.get("d")?.as_array()? {
            if d.get("id")?.as_str()?.eq_ignore_ascii_case(&imdb_id) {
                let info = ImdbInfo {
                    id: imdb_id.clone(),
                    title: d.get("l")?.as_str()?.to_string(),
                    year: d.get("y").and_then(|y| y.as_i64()),
                };
                self.imdb_store_cached(&imdb_id, &info).await;
                return Some(info);
            }
        }
        None
    }

    /// Probe every known HDHub4u domain in parallel; first live one wins.
    /// The winner is cached in memory and on disk, and each probe is an 8 KB
    /// ranged GET (the homepage is ~200 KB — no reason to pull all of it).
    pub async fn find_domain(&self) -> Option<String> {
        {
            let cached = self.domain.lock().await.clone();
            if let Some(d) = cached {
                return Some(d);
            }
        }
        if let Some(d) = self.load_cached("domain.txt", 6 * 3600) {
            *self.domain.lock().await = Some(d.clone());
            return Some(d);
        }
        let found = self.probe_domains().await;
        if let Some(d) = &found {
            *self.domain.lock().await = Some(d.clone());
            self.store_cached("domain.txt", d);
        }
        found
    }

    /// Probe in small batches, nearest-to-last-known first, stopping at the
    /// first live domain. The probe is the 3 KB sitemap index (not the 361 KB
    /// homepage) and the answer is reused by the catalog, so a cold start costs
    /// one round trip, not two.
    async fn probe_domains(&self) -> Option<String> {
        for batch in candidates().chunks(12) {
            let mut set = JoinSet::new();
            for d in batch {
                let http = self.http.clone();
                let d = d.clone();
                set.spawn(async move {
                    let url = format!("https://{d}/sitemap.xml");
                    match http.get(&url).timeout(Duration::from_secs(4)).send().await {
                        Ok(r) if r.status().is_success() => match r.text().await {
                            Ok(body) if body.to_lowercase().contains("hdhub4u") => {
                                Some((d, body))
                            }
                            _ => None,
                        },
                        _ => None,
                    }
                });
            }
            while let Some(res) = set.join_next().await {
                if let Ok(Some((d, body))) = res {
                    // the catalog needs this exact document — keep it
                    let mut pages = self.pages.lock().await;
                    pages.insert(format!("https://{d}/sitemap.xml"), Arc::new(body));
                    return Some(d);
                }
            }
            // whole batch dead: drop the lock and try the next one
        }
        None
    }

    /// A cached domain can be rotated away by the site — forget it and re-probe.
    async fn forget_domain(&self) {
        *self.domain.lock().await = None;
        let _ = std::fs::remove_file(self.cache_path("domain.txt"));
    }

    fn cache_path(&self, name: &str) -> PathBuf {
        self.cache_dir.join(name)
    }

    async fn imdb_lookup_cached(&self, key: &str) -> Option<ImdbInfo> {
        let mut guard = self.imdb_cache.lock().await;
        if guard.is_none() {
            let mut map = HashMap::new();
            if let Ok(raw) = std::fs::read_to_string(self.cache_path("imdb.txt")) {
                for line in raw.lines() {
                    let mut c = line.split('\t');
                    if let (Some(q), Some(id), Some(title)) = (c.next(), c.next(), c.next()) {
                        map.insert(
                            q.to_lowercase(),
                            ImdbInfo {
                                id: id.to_string(),
                                title: title.to_string(),
                                year: c.next().and_then(|y| y.parse::<i64>().ok()),
                            },
                        );
                    }
                }
            }
            *guard = Some(map);
        }
        guard.as_ref()?.get(&key.to_lowercase()).cloned()
    }

    async fn imdb_store_cached(&self, key: &str, info: &ImdbInfo) {
        let mut guard = self.imdb_cache.lock().await;
        let Some(map) = guard.as_mut() else { return };
        map.insert(key.to_lowercase(), info.clone());
        let mut out = String::with_capacity(map.len() * 48);
        for (q, i) in map.iter() {
            out.push_str(&format!(
                "{q}\t{}\t{}\t{}\n",
                i.id,
                i.title,
                i.year.map(|y| y.to_string()).unwrap_or_default()
            ));
        }
        let _ = std::fs::create_dir_all(&*self.cache_dir);
        let _ = std::fs::write(self.cache_path("imdb.txt"), out);
    }

    /// `<unix-time>\n<first line>` cache files, ignored once older than `ttl`.
    fn load_cached(&self, name: &str, ttl: u64) -> Option<String> {
        let raw = std::fs::read_to_string(self.cache_path(name)).ok()?;
        let (stamp, rest) = raw.split_once('\n')?;
        let saved: u64 = stamp.trim().parse().ok()?;
        let now = SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs();
        if now.saturating_sub(saved) > ttl {
            return None;
        }
        let value = rest.lines().next()?.trim().to_string();
        if value.is_empty() { None } else { Some(value) }
    }

    fn store_cached(&self, name: &str, value: &str) {
        let _ = std::fs::create_dir_all(&*self.cache_dir);
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let path = self.cache_path(name);
        let tmp = path.with_extension("tmp");
        if std::fs::write(&tmp, format!("{now}\n{value}\n")).is_ok() {
            let _ = std::fs::rename(&tmp, path);
        }
    }

    fn store_catalog(&self, domain: &str, items: &[CatalogItem]) {
        let _ = std::fs::create_dir_all(&*self.cache_dir);
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let mut out = String::with_capacity(items.len() * 96);
        out.push_str(&now.to_string());
        out.push('\n');
        for it in items {
            out.push_str(&it.url);
            out.push('\t');
            out.push_str(&it.title);
            out.push('\t');
            out.push_str(&it.norm);
            out.push('\t');
            out.push_str(&it.tokens.join(" "));
            out.push('\t');
            out.push_str(it.year.as_deref().unwrap_or(""));
            out.push('\t');
            out.push_str(it.source);
            out.push('\n');
        }
        let path = self.cache_path(&format!("catalog-{domain}.txt"));
        let tmp = path.with_extension("tmp");
        if std::fs::write(&tmp, out).is_ok() {
            let _ = std::fs::rename(&tmp, path);
        }
    }

    fn load_catalog(&self, domain: &str) -> Option<Vec<CatalogItem>> {
        let raw = std::fs::read_to_string(self.cache_path(&format!("catalog-{domain}.txt"))).ok()?;
        let mut items = Vec::with_capacity(16_384);
        for line in raw.lines().skip(1) {
            let mut cols = line.split('\t');
            let (Some(url), Some(title)) = (cols.next(), cols.next()) else { continue };
            let rest: Vec<&str> = cols.collect();
            if rest.len() >= 3 {
                // precomputed columns: nothing to normalise on load
                let src: &'static str = if rest.get(3).copied() == Some("ttv") { "ttv" } else { "hdhub" };
                items.push(CatalogItem {
                    url: url.to_string(),
                    title: title.to_string(),
                    norm: rest[0].to_string(),
                    tokens: rest[1].split(' ').filter(|t| !t.is_empty()).map(|t| t.to_string()).collect(),
                    year: if rest[2].is_empty() { None } else { Some(rest[2].to_string()) },
                    source: src,
                });
            } else {
                items.push(CatalogItem::new(url.to_string(), title.to_string()));
            }
        }
        if items.is_empty() { None } else { Some(items) }
    }

    /// TodayTVSeries catalog (custom static site, single sitemap, series pages
    /// under /tv-series/<id>-<slug>). Cache-first like the HDHub catalog.
    async fn tt_catalog(&self) -> Option<Arc<Vec<CatalogItem>>> {
        if let Some(items) = self.load_catalog("tt") {
            let arc = Arc::new(items);
            let agent = self.clone();
            tokio::spawn(async move {
                if let Some(items) = agent.fetch_tt_catalog().await {
                    agent.store_catalog("tt", &items);
                }
            });
            return Some(arc);
        }
        let items = self.fetch_tt_catalog().await?;
        self.store_catalog("tt", &items);
        Some(Arc::new(items))
    }

    async fn fetch_tt_catalog(&self) -> Option<Vec<CatalogItem>> {
        // The sitemap lists ~1391 series pages, but many titles (e.g. newer
        // and "additional" listings) are only reachable from the genre/list
        // pages, so both sources are merged.
        let mut urls: Vec<String> = vec![
            "https://www.todaytvseries1.com/sitemap.xml".to_string(),
            "https://www.todaytvseries1.com/tv-series".to_string(),
            "https://www.todaytvseries1.com/tv-series/24-additional-tv-series".to_string(),
        ];
        // 13 genre pages from the sitemap
        let genre_html = self
            .get("https://www.todaytvseries1.com/sitemap.xml", None)
            .await?;
        for m in RE_LOC.captures_iter(&genre_html) {
            if m[1].contains("-genre") {
                urls.push(m[1].to_string());
            }
        }

        let mut set = JoinSet::new();
        for u in urls {
            let http = self.http.clone();
            set.spawn(async move {
                match http.get(&u).send().await {
                    Ok(r) if r.status().is_success() => {
                        r.text().await.ok().map(|t| (u, t))
                    }
                    _ => None,
                }
            });
        }

        let mut items: Vec<CatalogItem> = Vec::with_capacity(2_048);
        let mut seen = std::collections::HashSet::new();
        while let Some(res) = set.join_next().await {
            let Ok(Some((source_url, body))) = res else { continue };
            if source_url.ends_with("sitemap.xml") {
                for m in RE_LOC.captures_iter(&body) {
                    let loc = m[1].trim_end_matches('/').to_string();
                    if !loc.contains("/tv-series/") || !source_url.ends_with("sitemap.xml") {
                        continue;
                    }
                    let slug = loc.rsplit('/').next().unwrap_or("");
                    let mut parts = slug.splitn(2, '-');
                    let Some(id) = parts.next() else { continue };
                    if id.is_empty() || !id.chars().all(|c| c.is_ascii_digit()) {
                        continue;
                    }
                    let Some(name) = parts.next() else { continue };
                    // dedupe by full URL - numeric ids repeat across paths
                    if !seen.insert(loc.clone()) {
                        continue;
                    }
                    items.push(CatalogItem::with_source(
                        format!("https://www.todaytvseries1.com/tv-series/{slug}"),
                        slug_to_title(name),
                        "ttv",
                    ));
                }
            } else {
                // list/genre page: post links are relative
                for m in RE_TT_LIST_LINK.captures_iter(&body) {
                    let href = m[1].trim_end_matches('/').to_string();
                    if !seen.insert(href.clone()) {
                        continue;
                    }
                    let slug = href.rsplit('/').next().unwrap_or("");
                    let mut parts = slug.splitn(2, '-');
                    let Some(id) = parts.next() else { continue };
                    if !id.chars().all(|c| c.is_ascii_digit()) {
                        continue;
                    }
                    let Some(name) = parts.next() else { continue };
                    let title = slug_to_title(name);
                    items.push(CatalogItem::with_source(
                        format!("https://www.todaytvseries1.com{href}"),
                        title,
                        "ttv",
                    ));
                }
            }
        }
        if items.is_empty() { None } else { Some(items) }
    }

    /// TodayTVSeries resolver: the post page embeds every direct file URL
    /// base64-encoded inside a go.todaytvseries1.com redirect wrapper. Decode
    /// them all, group by the quality token in the release name.
    async fn resolve_tt(&self, post_url: &str) -> ResolveResult {
        let Some(html) = self.get(post_url, None).await else {
            return ResolveResult {
                error: Some(format!("could not fetch {post_url}")),
                ..Default::default()
            };
        };
        let mut by_quality: std::collections::BTreeMap<String, Vec<Link>> =
            std::collections::BTreeMap::new();
        for m in RE_TT_GO_LINK.captures_iter(&html) {
            let b64 = m[1].replace("%3D", "=");
            let Some(decoded) = b64_decode(&b64) else { continue };
            if !decoded.starts_with("http") {
                continue;
            }
            let file = decoded.rsplit('/').next().unwrap_or("file.bin").to_string();
            let label = tt_quality_label(&file);
            by_quality.entry(label).or_default().push(Link {
                name: file.clone(),
                url: decoded,
                filename: Some(file),
                size: None,
                ranged: true,
            });
        }
        let mut qualities: Vec<Quality> = by_quality
            .into_iter()
            .map(|(label, mut links)| {
                let best = pick_best(&links);
                links.sort_by(|a, b| natural_cmp(&a.name, &b.name));
                Quality {
                    label,
                    server: "renewgap (direct)".into(),
                    resolved_via: "ttv".into(),
                    best,
                    links,
                }
            })
            .collect();
        // 1080p first
        qualities.sort_by(|a, b| {
            let av = quality_res(&a.label).and_then(|r| r.parse::<i32>().ok()).unwrap_or(0);
            let bv = quality_res(&b.label).and_then(|r| r.parse::<i32>().ok()).unwrap_or(0);
            bv.cmp(&av)
        });
        if qualities.is_empty() {
            return ResolveResult {
                title: None,
                url: Some(post_url.into()),
                error: Some("no direct download links on this page (links may have expired)".into()),
                ..Default::default()
            };
        }
        ResolveResult {
            title: None,
            url: Some(post_url.into()),
            qualities,
            ..Default::default()
        }
    }

    /// (HDHub catalog size, TodayTVSeries catalog size) for the status screen.
    pub async fn catalog_counts(&self) -> (Option<usize>, Option<usize>) {
        let hd = self.catalog().await.map(|c| c.len());
        let tt = self.load_catalog("tt").map(|c| c.len());
        (hd, tt)
    }

    /// Full post catalog from the WordPress sitemaps. Cache-first: a warm disk
    /// cache answers in a few ms and a stale one is refreshed in the background,
    /// so search is never waiting on fifteen sitemap downloads.
    async fn catalog(&self) -> Option<Arc<Vec<CatalogItem>>> {
        {
            let cached = self.catalog.lock().await;
            if let Some(c) = cached.as_ref() {
                return Some(c.clone());
            }
        }
        let domain = self.find_domain().await?;
        let tl = Instant::now();
        let loaded = self.load_catalog(&domain);
        if std::env::var("HDTUI_TIMING").is_ok() {
            eprintln!("[timing] catalog disk load {:?} ({} posts)", tl.elapsed(),
                      loaded.as_ref().map(|c| c.len()).unwrap_or(0));
        }
        if let Some(items) = loaded {
            let arc = Arc::new(items);
            *self.catalog.lock().await = Some(arc.clone());
            let agent = self.clone();
            let d = domain.clone();
            tokio::spawn(async move {
                if let Some(items) = agent.fetch_catalog(&d).await {
                    agent.store_catalog(&d, &items);
                } else if !agent.fetch_catalog_failed_once().await {
                    // domain rotated: drop it so the next run re-probes
                    agent.forget_domain().await;
                }
            });
            return Some(arc);
        }
        let items = match self.fetch_catalog(&domain).await {
            Some(items) => items,
            None => {
                // the cached domain went away: re-probe and try the new one
                self.forget_domain();
                let fresh = self.find_domain().await?;
                self.fetch_catalog(&fresh).await?
            }
        };
        self.store_catalog(&domain, &items);
        let arc = Arc::new(items);
        *self.catalog.lock().await = Some(arc.clone());
        Some(arc)
    }

    async fn fetch_catalog_failed_once(&self) -> bool {
        let mut guard = self.catalog_failed.lock().await;
        let already = *guard;
        *guard = true;
        already
    }

    /// Re-read the sitemap catalog from the network (all sitemaps in parallel).
    async fn fetch_catalog(&self, domain: &str) -> Option<Vec<CatalogItem>> {
        let index = self
            .get(&format!("https://{domain}/sitemap.xml"), None)
            .await?;
        let mut post_maps: Vec<String> = Vec::new();
        for m in RE_LOC.captures_iter(&index) {
            let loc = m[1].to_string();
            if loc.contains("post-sitemap") {
                post_maps.push(loc);
            }
        }
        if post_maps.is_empty() {
            return None;
        }
        let mut set = JoinSet::new();
        for url in post_maps {
            let http = self.http.clone();
            set.spawn(async move {
                match http.get(&url).send().await {
                    Ok(r) if r.status().is_success() => r.text().await.ok(),
                    _ => None,
                }
            });
        }
        let mut items: Vec<CatalogItem> = Vec::with_capacity(16_384);
        let mut seen = std::collections::HashSet::new();
        while let Some(res) = set.join_next().await {
            let Ok(Some(xml)) = res else { continue };
            for m in RE_LOC.captures_iter(&xml) {
                let loc = m[1].to_string();
                if !seen.insert(loc.clone()) {
                    continue;
                }
                let slug = loc.trim_end_matches('/').rsplit('/').next().unwrap_or("");
                if slug.is_empty() {
                    continue;
                }
                let title = slug_to_title(slug);
                items.push(CatalogItem::new(loc, title));
            }
        }
        if items.is_empty() { None } else { Some(items) }
    }

    async fn search_hblinks(&self, query: &str) -> Vec<(String, String)> {
        if let Some(hit) = self.hblinks_cached(query) {
            return hit;
        }
        let hits = self.search_hblinks_net(query).await;
        if !hits.is_empty() {
            self.hblinks_store(query, &hits);
        }
        hits
    }

    fn hblinks_cached(&self, query: &str) -> Option<Vec<(String, String)>> {
        let raw = std::fs::read_to_string(self.cache_path("hblinks.txt")).ok()?;
        let key = query.to_lowercase();
        for line in raw.lines() {
            let Some((q, rest)) = line.split_once('\t') else { continue };
            if q != key {
                continue;
            }
            let Ok(v) = serde_json::from_str::<Value>(rest) else { return None };
            let arr = v.as_array()?;
            let out: Vec<(String, String)> = arr
                .iter()
                .filter_map(|p| {
                    Some((
                        p.get(0)?.as_str()?.to_string(),
                        p.get(1)?.as_str()?.to_string(),
                    ))
                })
                .collect();
            return Some(out);
        }
        None
    }

    fn hblinks_store(&self, query: &str, hits: &[(String, String)]) {
        let key = query.to_lowercase();
        let mut lines: Vec<String> = Vec::new();
        if let Ok(raw) = std::fs::read_to_string(self.cache_path("hblinks.txt")) {
            for line in raw.lines() {
                if !line.starts_with(&format!("{key}\t")) {
                    lines.push(line.to_string());
                }
            }
        }
        lines.push(format!("{key}\t{}", serde_json::to_string(hits).unwrap_or_default()));
        while lines.len() > 4000 {
            lines.remove(0);
        }
        let _ = std::fs::create_dir_all(&*self.cache_dir);
        let _ = std::fs::write(self.cache_path("hblinks.txt"), lines.join("\n"));
    }

    async fn search_hblinks_net(&self, query: &str) -> Vec<(String, String)> {
        let url = format!("{HBLINKS_API}?search={}&per_page=40", urlencode(query));
        let Some(text) = self.get(&url, None).await else { return vec![] };
        let Ok(v) = serde_json::from_str::<Value>(&text) else { return vec![] };
        v.as_array()
            .map(|arr| {
                arr.iter()
                    .filter_map(|i| {
                        let title = i.get("title")?.as_str()?.to_string();
                        let url = i.get("url")?.as_str()?.to_string();
                        if url.is_empty() { None } else { Some((title, url)) }
                    })
                    .collect()
            })
            .unwrap_or_default()
    }

    pub fn score(query_title: &str, candidate_title: &str, year: Option<i64>) -> f64 {
        let q = prepare(query_title);
        let item = CatalogItem::new(String::new(), candidate_title.to_string());
        Self::score_prepared(&q, &item, year)
    }

    /// Same scoring, but the query and the candidate are already normalised.
    /// A length bound rejects most non-matching titles before the quadratic
    /// similarity runs, which is what keeps a 15k-post scan at a few ms.
    fn score_prepared(q: &Prepared, item: &CatalogItem, year: Option<i64>) -> f64 {
        if q.norm.is_empty() || item.norm.is_empty() {
            return 0.0;
        }
        let contained = !q.tokens.is_empty()
            && q.tokens.iter().all(|k| item.tokens.iter().any(|t| t == k));
        let mut base = if contained {
            let extras = item
                .tokens
                .iter()
                .filter(|k| {
                    !q.tokens.contains(k) && !META_TOKENS.contains(&k.as_str()) && !RE_YEAR.is_match(k)
                })
                .count();
            0.92 - 0.05 * extras.min(4) as f64
        } else {
            // ratio <= 2*min(a,b)/(a+b): skip anything that cannot reach 0.65
            let qlen = q.norm.chars().count();
            let tlen = item.norm.chars().count();
            let bound = 2.0 * qlen.min(tlen) as f64 / (qlen + tlen).max(1) as f64;
            if bound < 0.65 {
                return 0.0;
            }
            let ratio = str_ratio(&q.norm, &item.norm);
            let coverage = q.tokens.iter().filter(|k| item.tokens.contains(k)).count() as f64
                / q.tokens.len() as f64;
            (ratio * (1.0 + 0.35 * coverage)).min(1.0)
        };
        if let Some(y) = year {
            if item.year.as_deref() == Some(y.to_string().as_str()) {
                base = (base + 0.05).min(1.0);
            }
        }
        let qyear = year
            .map(|y| y.to_string())
            .or_else(|| RE_YEAR.find(&q.norm).map(|m| m.as_str().to_string()));
        if let Some(qy) = &qyear {
            if let Some(cy) = item.year.as_deref() {
                if qy != cy {
                    base -= if year.is_some() && !RE_YEAR.is_match(&q.norm) { 0.10 } else { 0.35 };
                }
            }
        }
        base
    }

    /// Fuzzy IMDb correction by name: "figher" -> "Fighter (2024)".
    /// The suggestion API is prefix-based, so on zero hits we retry with
    /// truncated prefixes; every result is scored at full-title level AND
    /// token level (a typo'd token can still match "Fighter" ~0.9).
    pub async fn imdb_suggest_name(&self, query: &str) -> Option<ImdbInfo> {
        let q = query.trim().to_lowercase();
        if q.is_empty() || q.starts_with("http") {
            return None;
        }
        if let Some(hit) = self.imdb_lookup_cached(&q).await {
            return Some(hit);
        }
        let mut probes = vec![q.clone()];
        let chars: Vec<char> = q.chars().collect();
        if chars.len() > 4 {
            probes.push(chars[..chars.len() - 1].iter().collect());
        }
        if chars.len() > 5 {
            probes.push(chars[..chars.len() - 2].iter().collect());
        }
        for probe in probes {
            let c = probe.chars().next().unwrap_or('a');
            let url = format!(
                "https://v2.sg.media-imdb.com/suggestion/{c}/{}.json",
                urlencode(&probe)
            );
            let Some(text) = self.get(&url, None).await else { continue };
            let Ok(v) = serde_json::from_str::<Value>(&text) else { continue };
            let nq = normalize_title(&q).to_lowercase();
            let mut best: Option<(f64, f64, ImdbInfo)> = None; // (full, token, info)
            for d in v.get("d").and_then(|d| d.as_array()).unwrap_or(&vec![]) {
                let id = d.get("id").and_then(|i| i.as_str()).unwrap_or("");
                let title = d.get("l").and_then(|t| t.as_str()).unwrap_or("");
                let year = d.get("y").and_then(|y| y.as_i64());
                let kind = d.get("qid").and_then(|k| k.as_str()).unwrap_or("");
                // movies / shows only — drop the people and games noise
                if !["movie", "feature", "tvSeries", "tvMiniSeries", "tvMovie",
                     "tvSpecial", "tvShort", "short", "video"]
                    .contains(&kind)
                {
                    continue;
                }
                let nt = normalize_title(title).to_lowercase();
                let full = str_ratio(&nq, &nt);
                let tok = token_fuzzy(&q, title);
                if full < 0.55 && tok < 0.75 {
                    continue;
                }
                let better = match &best {
                    None => true,
                    Some((bf, bt, _)) => full > *bf || (full == *bf && tok > *bt),
                };
                if better {
                    best = Some((
                        full,
                        tok,
                        ImdbInfo {
                            id: id.to_string(),
                            title: title.to_string(),
                            year,
                        },
                    ));
                }
            }
            if let Some((_, _, info)) = best {
                self.imdb_store_cached(&q, &info).await;
                return Some(info);
            }
        }
        None
    }

    /// query = name / IMDb id / URL -> ranked candidates.
    /// Search tiers: full query -> shorter prefixes; if the site has nothing,
    /// the query is fuzzy-corrected through IMDb and retried canonically.
    pub async fn find_movie(
        &self,
        query: &str,
    ) -> Result<(Vec<Match>, Option<ImdbInfo>, Option<String>), String> {
        self.find_movie_in(query, None).await
    }

    /// Same, but restricted to a set of provider ids ("hdhub", "ttv").
    /// None = every provider.
    pub async fn find_movie_in(
        &self,
        query: &str,
        providers: Option<&[&'static str]>,
    ) -> Result<(Vec<Match>, Option<ImdbInfo>, Option<String>), String> {
        let query = query.trim();
        let mut imdb: Option<ImdbInfo> = None;
        let mut query_title = query.to_string();

        if query.starts_with("tt") && query.len() >= 3
            && query[2..].chars().all(|c| c.is_ascii_digit())
        {
            let info = self
                .imdb_to_title(query)
                .await
                .ok_or_else(|| format!("IMDb id {query} not recognized"))?;
            query_title = info.title.clone();
            imdb = Some(info);
        }

        if query_title.starts_with("http") {
            return Ok((
                vec![Match { title: String::new(), url: query_title, score: 1.0, source: "hdhub" }],
                imdb,
                self.domain.lock().await.clone(),
            ));
        }

        // The site's ?s= search is dead for guests (302 -> homepage), so match
        // against the full sitemap catalog. IMDb canonicalisation always runs:
        // "fighter" -> "Fighter (2024)" so the 2024 film beats "Street Fighter".
        // Both lookups go out together — neither needs the other's answer.
        let t0 = Instant::now();
        let (catalog, tt_cat, canon) =
            tokio::join!(self.catalog(), self.tt_catalog(), self.imdb_suggest_name(&query_title));
        // merge both providers into one searchable pool, filtered by choice
        let want = |src: &'static str| {
            providers.map(|p| p.contains(&src)).unwrap_or(true)
        };
        let merged: Option<Arc<Vec<CatalogItem>>> = match (catalog, tt_cat) {
            (Some(a), Some(b)) => {
                let mut all = Vec::new();
                if want("hdhub") {
                    all.extend((*a).iter().cloned());
                }
                if want("ttv") {
                    all.extend((*b).iter().cloned());
                }
                if all.is_empty() { None } else { Some(Arc::new(all)) }
            }
            (Some(a), None) => want("hdhub").then(|| a.clone()),
            (None, Some(b)) => want("ttv").then(|| b.clone()),
            (None, None) => None,
        };
        let Some(catalog) = merged else {
            return Ok((vec![], imdb, self.domain.lock().await.clone()));
        };
        let domain = self.domain.lock().await.clone();
        if std::env::var("HDTUI_TIMING").is_ok() {
            eprintln!("[timing] catalog+imdb ready in {:?} ({} posts)", t0.elapsed(), catalog.len());
        }

        if let Some(c) = &canon {
            if c.title.to_lowercase() != query_title.to_lowercase() {
                println!(
                    "  (interpreting \"{}\" as \"{}\"{})",
                    query_title,
                    c.title,
                    c.year.map(|y| format!(" {y}")).unwrap_or_default()
                );
            }
        }

        let t1 = Instant::now();
        let qprep = prepare(&query_title);
        let cprep = canon.as_ref().map(|c| prepare(&c.title));
        let qyear = imdb.as_ref().and_then(|i| i.year);
        let cyear = canon.as_ref().and_then(|c| c.year);
        let mut scored: Vec<Match> = catalog
            .iter()
            .filter_map(|item| {
                let raw = Self::score_prepared(&qprep, item, qyear);
                let canon_score = cprep
                    .as_ref()
                    .map(|c| Self::score_prepared(c, item, cyear))
                    .unwrap_or(0.0);
                let score = raw.max(canon_score);
                if score >= 0.65 {
                    Some(Match { title: item.title.clone(), url: item.url.clone(), score, source: item.source })
                } else {
                    None
                }
            })
            .collect();
        scored.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
        scored.truncate(20);
        if std::env::var("HDTUI_TIMING").is_ok() {
            eprintln!("[timing] scored {} posts in {:?}", catalog.len(), t1.elapsed());
        }
        // the pick is almost always the top match — start fetching its page now
        let prefetch: Vec<String> = scored.iter().take(3).map(|m| m.url.clone()).collect();
        self.prefetch_pages(&prefetch);
        if imdb.is_none() {
            imdb = canon;
        }
        Ok((scored, imdb, domain))
    }

    // ------------------------------------------------------- chain steps
    async fn hubdrive_to_hubcloud(&self, file_url: &str) -> Option<String> {
        let html = self.get(file_url, None).await?;
        first_match(&RE_HUBCLOUD_LINK, &html).map(|s| s.to_string())
    }

    async fn hubcdn_to_hubcloud(&self, file_url: &str) -> Option<String> {
        self.hubdrive_to_hubcloud(file_url).await
    }

    /// (generate_url, size) parsed from a hubcloud page
    async fn hubcloud_info(&self, hubcloud_url: &str) -> (Option<String>, Option<f64>) {
        let Some(html) = self.get(hubcloud_url, None).await else {
            return (None, None);
        };
        let gen = match first_match(&RE_GAMERXYT, &html) {
            Some(g) => Some(g.to_string()),
            None => {
                if html.contains("r2.cloudflarestorage") || html.contains("pixeldrain") {
                    Some(hubcloud_url.to_string())
                } else {
                    None
                }
            }
        };
        (gen, parse_hubcloud_size(&html))
    }

    fn extract_final_links(html: &str) -> Vec<Link> {
        let mut links: Vec<Link> = Vec::new();
        for cap in RE_ANCHOR.captures_iter(html) {
            let inner = &cap[4];
            let url = cap[2].to_string(); // the href itself
            if RE_JS_URL.is_match(&url) {
                continue;
            }
            if !FINAL_HOSTS.iter().any(|k| url.contains(k)) {
                continue;
            }
            // most buttons read "Download [PixelServer : 2]", some read
            // "Download File [2.72 GB]", and a few have no text at all —
            // a missing label must not hide a working link
            let name = match RE_DL_NAME.captures(inner) {
                Some(m) => RE_WS.replace_all(&m[1], " ").trim().to_string(),
                None => server_label(&url),
            };
            if links.iter().any(|l| l.url == url) {
                continue;
            }
            links.push(Link { name, url, filename: None, size: None, ranged: false });
        }
        links
    }

    /// Turn a mirror's *page* URL into a direct file URL where the host has a
    /// known API form. pixeldrain `/u/<id>` is an HTML page (and often 404s
    /// when the file is gone) — `/api/file/<id>?download` is the file.
    fn normalize_direct_url(url: &str) -> Option<String> {
        let u = url.trim();
        if let Some(rest) = u.split("pixeldrain.dev/u/").nth(1) {
            let id = rest.split(['?', '/', '&']).next().unwrap_or("");
            if !id.is_empty() {
                return Some(format!("https://pixeldrain.dev/api/file/{id}?download"));
            }
        }
        // pixeldrain folders cannot be fetched as a file
        if u.contains("pixeldrain.dev/l/") {
            return None;
        }
        Some(u.to_string())
    }

    /// A mirror is only offered if a 1-byte ranged GET returns a real file.
    /// This is what stops a dead/HTML mirror being picked as "best" and handed
    /// to aria2c, which then 404s or saves an interstitial page.
    async fn verify_link(&self, mut link: Link) -> Option<Link> {
        let mut url = Self::normalize_direct_url(&link.url)?;
        // Some mirrors (10Gbps / PixelServer) end on an HTML interstitial that
        // carries the real file URL in its own address or body — usually a
        // Google Drive download link. Walk through a few of those instead of
        // declaring the mirror dead.
        for _ in 0..4 {
            let resp = self
                .http
                .get(&url)
                .header(reqwest::header::RANGE, "bytes=0-0")
                .send()
                .await
                .ok()?;
            let status = resp.status();
            if !(status.is_success() || status == reqwest::StatusCode::PARTIAL_CONTENT) {
                return None;
            }
            let final_url = resp.url().to_string();
            let headers = resp.headers().clone();
            let ctype = headers
                .get(reqwest::header::CONTENT_TYPE)
                .and_then(|v| v.to_str().ok())
                .unwrap_or("")
                .to_lowercase();
            let cdisp = headers
                .get(reqwest::header::CONTENT_DISPOSITION)
                .and_then(|v| v.to_str().ok())
                .map(|s| s.to_string());
            let size = headers
                .get(reqwest::header::CONTENT_RANGE)
                .and_then(|v| v.to_str().ok())
                .and_then(|v| v.rsplit('/').next())
                .and_then(|v| v.trim().parse::<u64>().ok());

            // an HTML body without a file name is a landing page, not a file
            if ctype.starts_with("text/html") && cdisp.is_none() {
                let body = resp.text().await.unwrap_or_default();
                match Self::unwrap_interstitial(&final_url, &body) {
                    Some(next) if next != url => {
                        url = next;
                        continue;
                    }
                    _ => return None,
                }
            }

            link.ranged = status == reqwest::StatusCode::PARTIAL_CONTENT;
            link.url = final_url;
            if let Some(cd) = cdisp {
                if let Some(f) = filename_from_disposition(&cd) {
                    link.filename = Some(f);
                }
            }
            link.size = size;
            return Some(link);
        }
        None
    }

    /// The real file URL hiding in an interstitial page: a `link=` / `url=` /
    /// `id=` query parameter, or a Google Drive / usercontent URL in the body.
    fn unwrap_interstitial(page_url: &str, body: &str) -> Option<String> {
        if let Some(q) = page_url.split_once('?').map(|(_, q)| q) {
            for pair in q.split('&') {
                let (k, v) = pair.split_once('=')?;
                if ["link", "url", "u", "target", "redirect"].contains(&k.to_lowercase().as_str()) {
                    let decoded = percent_decode(v);
                    if decoded.starts_with("http") {
                        return Some(decoded);
                    }
                }
            }
        }
        for re in [
            &*RE_GOOGLE_DRIVE,
            &*RE_GD_USERCONTENT,
            &*RE_MEDIAFIRE,
        ] {
            if let Some(m) = re.find(body) {
                let url = m.as_str().replace("&amp;", "&");
                if url.starts_with("http") {
                    return Some(url);
                }
            }
        }
        None
    }

    /// Verify every link concurrently, keeping the original order.
    async fn verify_all(&self, links: Vec<Link>) -> Vec<Link> {
        if links.is_empty() {
            return links;
        }
        let mut set = JoinSet::new();
        for (i, l) in links.into_iter().enumerate() {
            let agent = self.clone();
            set.spawn(async move { (i, agent.verify_link(l).await) });
        }
        let mut ok: Vec<(usize, Link)> = Vec::new();
        while let Some(res) = set.join_next().await {
            if let Ok((i, Some(l))) = res {
                ok.push((i, l));
            }
        }
        ok.sort_by_key(|(i, _)| *i);
        ok.into_iter().map(|(_, l)| l).collect()
    }

    async fn resolve_gen(&self, gen: &str, referer: &str) -> Vec<Link> {
        if gen.is_empty() {
            return vec![];
        }
        if gen == referer {
            return self
                .get(gen, None)
                .await
                .map(|h| Self::extract_final_links(&h))
                .unwrap_or_default();
        }
        let Some(html) = self.get(gen, Some(referer)).await else {
            return vec![];
        };
        Self::extract_final_links(&html)
    }

    async fn resolve_final(&self, hubcloud_url: &str) -> Vec<Link> {
        let (gen, _) = self.hubcloud_info(hubcloud_url).await;
        match gen {
            Some(g) => self.resolve_gen(&g, hubcloud_url).await,
            None => vec![],
        }
    }

    async fn archive_to_hubcloud(&self, archive_url: &str) -> Option<String> {
        let html = self.get(archive_url, None).await?;
        if let Some(h) = first_match(&RE_HUBCLOUD_LINK, &html) {
            return Some(h.to_string());
        }
        // newer archive pages link through hubdrive instead of hubcloud
        for cap in RE_ANCHOR.captures_iter(&html) {
            let href = &cap[2];
            if href.contains("hubdrive.") && href.contains("/file/") {
                return self.hubdrive_to_hubcloud(href).await;
            }
        }
        None
    }

    /// Rank hblinks candidates for a quality label: the resolution must match
    /// AND the title must actually be this movie. Without the title check the
    /// archive happily hands back a different film ("Fighter (2024)" ->
    /// "Street Fighter (2026)") — the worst possible bug here.
    async fn rank_archives(
        &self,
        movie_title: &str,
        label: &str,
    ) -> Vec<(String, String)> {
        let want = quality_res(label);
        let norm = normalize_title(movie_title);
        let mut scored: Vec<(f64, (String, String))> = self
            .search_hblinks(&norm)
            .await
            .into_iter()
            .filter(|(t, _)| {
                let got = quality_res(t);
                match (want, got) {
                    (Some(w), Some(g)) => w == g,
                    (Some(_), None) => false,
                    _ => true,
                }
            })
            .filter_map(|(t, u)| {
                let sc = Self::score(&norm, &t, None);
                if sc >= 0.75 {
                    Some((sc, (t, u)))
                } else {
                    None
                }
            })
            .collect();
        scored.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
        scored.into_iter().map(|(_, c)| c).collect()
    }

    /// Resolve an obfuscated link: archive -> hubcloud -> final, size-verified.
    /// The top candidates are walked **concurrently** — each one is a three-hop
    /// chain, and doing them one after another was the slowest thing here.
    async fn resolve_via_archive(
        &self,
        movie_title: &str,
        label: &str,
    ) -> (String, Vec<Link>) {
        let ranked = self.rank_archives(movie_title, label).await;
        self.resolve_ranked(ranked, label).await
    }

    /// The second half of the archive path, for when the ranking is already in
    /// flight (hedged against the direct chain).
    async fn resolve_ranked(
        &self,
        ranked: Vec<(String, String)>,
        label: &str,
    ) -> (String, Vec<Link>) {
        if ranked.is_empty() {
            return (String::new(), vec![]);
        }
        let expected = parse_size_label(label);
        let mut set = JoinSet::new();
        for (i, (title, url)) in ranked.iter().take(3).cloned().enumerate() {
            let agent = self.clone();
            set.spawn(async move {
                let hub = agent.archive_to_hubcloud(&url).await?;
                let (gen, size) = agent.hubcloud_info(&hub).await;
                Some((i, title, url, hub, gen?, size))
            });
        }
        let mut found: Vec<(usize, String, String, String, String, Option<f64>)> = Vec::new();
        while let Some(res) = set.join_next().await {
            if let Ok(Some(item)) = res {
                found.push(item);
            }
        }
        if found.is_empty() {
            return (String::new(), vec![]);
        }
        found.sort_by_key(|(i, ..)| *i);

        // prefer the candidate whose real size matches the movie-page label
        let fits = |size: &Option<f64>| match (expected, *size) {
            (Some(e), Some(s)) if e > 0.0 => (s - e).abs() / e <= 0.20,
            _ => false,
        };
        let first_pick = found
            .iter()
            .position(|(_, _, _, _, _, size)| fits(size))
            .unwrap_or(0);

        for (n, (_, title, url, hub, gen, size)) in found.iter().enumerate().skip(first_pick) {
            let links = self.verify_all(self.resolve_gen(gen, hub).await).await;
            if links.is_empty() {
                continue;
            }
            let method = if fits(size) {
                format!("archive:{}", first(title, 60))
            } else {
                format!("archive (size differs):{}", first(title, 50))
            };
            let _ = (n, url);
            return (method, links);
        }
        (String::new(), vec![])
    }

    async fn resolve_option(
        &self,
        movie_title: &str,
        href: &str,
        server: &str,
        label: &str,
    ) -> (String, Vec<Link>) {
        // Start the archive ranking at the same time as the direct chain: the
        // hblinks search is the slowest call in the whole resolve, and a dead
        // mirror used to pay for it *after* the chain had already failed.
        // In-flight dedupe makes all qualities of one movie share a single
        // search, and the result is cached on disk for the next run.
        let hedge = {
            let agent = self.clone();
            let title = movie_title.to_string();
            let label = label.to_string();
            tokio::spawn(async move { agent.rank_archives(&title, &label).await })
        };
        let ranked = || async {
            hedge.await.unwrap_or_default()
        };

        let direct = if server.contains("hubdrive") {
            match self.hubdrive_to_hubcloud(href).await {
                Some(hub) => Some(("hubdrive".to_string(), self.resolve_final(&hub).await)),
                None => None,
            }
        } else if server.contains("hubcloud") {
            Some(("hubcloud".to_string(), self.resolve_final(href).await))
        } else if server.contains("hubcdn") {
            match self.hubcdn_to_hubcloud(href).await {
                Some(hub) => Some(("hubcdn".to_string(), self.resolve_final(&hub).await)),
                None => None,
            }
        } else {
            None
        };

        if let Some((method, links)) = direct {
            let live = self.verify_all(links).await;
            if !live.is_empty() {
                return (method, live);
            }
            // every mirror for this quality is dead -> the ranking is ready
            let (amethod, alinks) = self.resolve_ranked(ranked().await, label).await;
            if !alinks.is_empty() {
                return (format!("{method} (dead) -> {amethod}"), alinks);
            }
            return (method, vec![]);
        }
        self.resolve_ranked(ranked().await, label).await
    }

    // ------------------------------------------------------------- resolve
    /// Parse a movie page and resolve every (or one) quality concurrently.
    pub async fn resolve_page(
        &self,
        movie_url: &str,
        quality: Option<&str>,
    ) -> ResolveResult {
        let Some(html) = self.get(movie_url, None).await else {
            return ResolveResult {
                error: Some(format!("could not fetch {movie_url}")),
                ..Default::default()
            };
        };
        let mut title = RE_H1
            .captures(&html)
            .map(|m| clean_text(&m[1]))
            .filter(|t| !t.is_empty())
            .or_else(|| RE_TITLE.captures(&html).map(|m| clean_text(&m[1])))
            .unwrap_or_default();
        if !title.is_empty() {
            title = normalize_title(&title);
        }

        let mut options: Vec<(String, String, String)> = Vec::new(); // label, href, server
        for cap in RE_ANCHOR.captures_iter(&html) {
            let href = cap[2].to_string();
            let label = clean_text(&cap[4]);
            if !RE_QUALITY_LABEL.is_match(&label) {
                continue;
            }
            let host = href.split("://").nth(1).unwrap_or("").split('/').next().unwrap_or("");
            let host = host.split('?').next().unwrap_or("").to_string();
            if !["hubdrive", "hubcdn", "greenmotors", "hubcloud", "gamerxyt"]
                .iter()
                .any(|s| host.contains(s))
            {
                continue;
            }
            if options.iter().any(|(_, h, _)| h == &href) {
                continue;
            }
            options.push((label, href, host));
        }
        if options.is_empty() {
            return ResolveResult {
                error: Some("no download options found on page".into()),
                url: Some(movie_url.into()),
                ..Default::default()
            };
        }
        if let Some(want) = quality.map(quality_res).flatten() {
            options.retain(|(label, _, _)| quality_res(label) == Some(want));
            if options.is_empty() {
                return ResolveResult {
                    error: Some(format!("no option matching quality {quality:?}")),
                    url: Some(movie_url.into()),
                    ..Default::default()
                };
            }
        }

        let started = Instant::now();
        let timing = std::env::var("HDTUI_TIMING").is_ok();
        let mut set = JoinSet::new();
        for (label, href, server) in options {
            let agent = self.clone();
            let title = title.clone();
            set.spawn(async move {
                let t = Instant::now();
                let (method, links) =
                    agent.resolve_option(&title, &href, &server, &label).await;
                (label, server, method, links, t.elapsed())
            });
        }

        let mut qualities = Vec::new();
        while let Some(res) = set.join_next().await {
            if let Ok((label, server, method, links, took)) = res {
                if timing {
                    eprintln!(
                        "[timing] {:>28} {:>16} {:?} -> {} live link(s) via {} (all: {:?})",
                        first(&label, 28), first(&server, 16), took, links.len(),
                        first(&method, 40), started.elapsed()
                    );
                }
                let best = pick_best(&links);
                qualities.push(Quality {
                    label,
                    server,
                    resolved_via: if method.is_empty() { "failed".into() } else { method },
                    links,
                    best,
                });
            }
        }
        qualities.sort_by(|a, b| {
            let av = quality_res(&a.label)
                .and_then(|r| r.parse::<i32>().ok())
                .unwrap_or(0);
            let bv = quality_res(&b.label)
                .and_then(|r| r.parse::<i32>().ok())
                .unwrap_or(0);
            bv.cmp(&av)
        });

        ResolveResult {
            title: Some(title),
            url: Some(movie_url.into()),
            qualities,
            ..Default::default()
        }
    }

    /// Resolve one hubdrive / hubcloud / hubcdn link directly.
    pub async fn resolve_server_link(&self, server_url: &str) -> ResolveResult {
        let hub = if server_url.contains("hubdrive") || server_url.contains("hubcdn") {
            self.hubdrive_to_hubcloud(server_url).await
        } else if server_url.contains("hubcloud") {
            Some(server_url.to_string())
        } else {
            None
        };
        let Some(hub) = hub else {
            return ResolveResult {
                error: Some("unsupported server link (need hubdrive/hubcloud/hubcdn)".into()),
                url: Some(server_url.into()),
                ..Default::default()
            };
        };
        let links = self.verify_all(self.resolve_final(&hub).await).await;
        let best = pick_best(&links);
        ResolveResult {
            url: Some(server_url.into()),
            qualities: vec![Quality {
                label: "single server link".into(),
                server: server_url
                    .split("://")
                    .nth(1)
                    .unwrap_or("")
                    .split('/')
                    .next()
                    .unwrap_or("")
                    .into(),
                resolved_via: "direct".into(),
                links,
                best,
            }],
            ..Default::default()
        }
    }

    /// No movie page needed: resolve straight from the hblinks archive.
    pub async fn resolve_archive(&self, title: &str, quality: Option<&str>) -> Vec<Quality> {
        let norm = normalize_title(title);
        let toks: Vec<String> = RE_TOKEN.find_iter(&norm).map(|m| m.as_str().to_string()).collect();
        let mut queries = vec![norm.clone()];
        if toks.len() > 3 {
            queries.push(toks[..3].join(" "));
        }
        if toks.len() > 2 {
            queries.push(toks[..2].join(" "));
        }

        let mut candidates: Vec<(String, String)> = Vec::new();
        let mut seen = std::collections::HashSet::new();
        for q in &queries {
            for (t, u) in self.search_hblinks(q).await {
                if seen.contains(&u) {
                    continue;
                }
                if Self::score(&norm, &t, None) < 0.7 {
                    continue;
                }
                seen.insert(u.clone());
                candidates.push((t, u));
            }
        }
        candidates.sort_by(|a, b| {
            let sa = Self::score(&norm, &a.0, None);
            let sb = Self::score(&norm, &b.0, None);
            sb.partial_cmp(&sa).unwrap_or(std::cmp::Ordering::Equal)
        });

        let mut out = Vec::new();
        for (title, url) in candidates.iter().take(8) {
            if let Some(want) = quality.map(quality_res).flatten() {
                if quality_res(title) != Some(want) {
                    continue;
                }
            }
            let Some(hub) = self.archive_to_hubcloud(url).await else { continue };
            let links = self.verify_all(self.resolve_final(&hub).await).await;
            if links.is_empty() {
                continue;
            }
            out.push(Quality {
                label: title.clone(),
                server: "hblinks archive".into(),
                resolved_via: format!("archive:{}", first(title, 60)),
                best: pick_best(&links),
                links,
            });
        }
        out
    }

    /// Full name/id/url -> links pipeline, including the archive fallback.
    pub async fn resolve(&self, query: &str, quality: Option<&str>) -> ResolveResult {
        let mut result = match self.find_movie(query).await {
            Ok((candidates, imdb, domain)) => {
                let mut r = ResolveResult {
                    imdb,
                    domain,
                    ..Default::default()
                };
                r.matches = candidates.clone();
                let weak = candidates.first().map(|m| m.score).unwrap_or(0.0) < 0.65;
                if candidates.is_empty() || weak {
                    let title = r.imdb.as_ref().map(|i| i.title.clone()).unwrap_or_else(|| query.to_string());
                    let quals = self.resolve_archive(&title, quality).await;
                    if !quals.is_empty() {
                        r.qualities = quals;
                        r.url = None;
                        return r;
                    }
                    if candidates.is_empty() {
                        r.error = Some("no match found on the site or the archive".into());
                        return r;
                    }
                }
                let pick = &candidates[0];
                let res = if pick.source == "ttv" {
                    let mut r = self.resolve_tt(&pick.url).await;
                    r.title.get_or_insert_with(|| pick.title.clone());
                    r
                } else if ["hubdrive.", "hubcloud.", "hubcdn."]
                    .iter()
                    .any(|s| pick.url.contains(s))
                    && !pick.url.contains("hdhub4u")
                {
                    self.resolve_server_link(&pick.url).await
                } else {
                    self.resolve_page(&pick.url, quality).await
                };
                r.title = res.title.clone();
                r.url = res.url.clone();
                r.qualities = res.qualities.clone();
                r.error = res.error.clone();
                if r.qualities.iter().all(|q| q.links.is_empty()) {
                    let title = r
                        .title
                        .clone()
                        .or_else(|| Some(pick.title.clone()))
                        .unwrap_or_default();
                    let quals = self.resolve_archive(&title, quality).await;
                    if !quals.is_empty() {
                        r.qualities = quals;
                    }
                }
                r
            }
            Err(e) => ResolveResult {
                error: Some(e),
                ..Default::default()
            },
        };
        result.matches.truncate(10);
        result
    }

    // ------------------------------------------------------------ download
    /// Download `url` (splitting across `mirrors` of the same file). If that
    /// fails, each of `fallbacks` is tried in turn — a dead mirror must never
    /// be the end of the road.
    pub async fn download(
        &self,
        url: &str,
        filename: Option<&str>,
        ranged: bool,
        referer: Option<&str>,
        output_dir: &str,
        mirrors: &[String],
        fallbacks: &[String],
    ) -> Result<String, String> {
        let cf_session = self.cf_session_for(url);
        tokio::fs::create_dir_all(output_dir)
            .await
            .map_err(|e| e.to_string())?;
        let name = output_name(filename, url);
        let mut attempts: Vec<Vec<String>> = vec![std::iter::once(url.to_string())
            .chain(mirrors.iter().cloned())
            .collect()];
        for f in fallbacks {
            if f != url && !mirrors.contains(f) {
                attempts.push(vec![f.clone()]);
            }
        }
        let mut last_err = String::from("no download attempt was made");
        let cf = cf_session.await;
        for (i, urls) in attempts.iter().enumerate() {
            if i > 0 {
                println!("  retrying with the next mirror...");
            }
            match Self::download_once(urls, &name, ranged, referer, output_dir, cf.clone()).await {
                Ok(path) => return Ok(path),
                Err(e) => last_err = e,
            }
        }
        Err(last_err)
    }

    async fn download_once(
        urls: &[String],
        filename: &str,
        ranged: bool,
        referer: Option<&str>,
        output_dir: &str,
        cf: Option<(String, String)>,
    ) -> Result<String, String> {
        let primary = &urls[0];
        let dest = format!("{output_dir}/{filename}");
        let aria = which("aria2c");
        let status = if aria {
            // a server that ignores Range (Google Drive) breaks aria2c's
            // splitting entirely, so those go down one connection
            let conns = if ranged { "16" } else { "1" };
            let split = if ranged { "32" } else { "1" };
            let mut cmd = tokio::process::Command::new("aria2c");
            cmd.args([
                "-x", conns, "--max-connection-per-server", conns,
                "--split", split, "--min-split-size", "1M",
                "-k", "1M", "--continue=true", "--auto-file-renaming=false",
                "--file-allocation=none", "--max-tries=5",
                "--connect-timeout", "10", "--timeout", "30",
                "-d", output_dir, "-o", filename,
                "--referer", referer.unwrap_or(primary),
            ]);
            if let Some((cookie, ua)) = &cf {
                cmd.arg(format!("--header=Cookie: {cookie}"));
                cmd.arg(format!("--user-agent={ua}"));
            }
            cmd.arg(primary);
            if ranged {
                for u in &urls[1..] {
                    cmd.arg(u);
                }
            }
            cmd.kill_on_drop(true);
            cmd.status().await.map_err(|e| e.to_string())?
        } else {
            let mut cmd = tokio::process::Command::new("curl");
            cmd.args(["-L", "--retry", "5", "--retry-delay", "3", "-o", &dest, primary]);
            if ranged {
                cmd.arg("-C").arg("-");
            }
            if let Some(r) = referer {
                cmd.args(["-e", r]);
            }
            if let Some((cookie, ua)) = &cf {
                cmd.arg(format!("-H Cookie: {cookie}"));
                cmd.arg(format!("-A {ua}"));
            }
            cmd.kill_on_drop(true);
            cmd.status().await.map_err(|e| e.to_string())?
        };
        if !status.success() {
            return Err(if aria {
                "aria2c did not finish successfully".to_string()
            } else {
                "curl did not finish successfully".to_string()
            });
        }
        // a saved landing page is not a movie: reject tiny HTML payloads
        if let Ok(meta) = tokio::fs::metadata(&dest).await {
            if meta.len() < 64 * 1024 {
                if let Ok(bytes) = tokio::fs::read(&dest).await {
                    let head = String::from_utf8_lossy(&bytes[..bytes.len().min(512)]).to_lowercase();
                    if head.contains("<html") || head.contains("<!doctype") {
                        let _ = tokio::fs::remove_file(&dest).await;
                        return Err("server returned an HTML page, not the file".into());
                    }
                }
            }
        }
        Ok(dest)
    }
}

static RE_TT_GO_LINK: LazyLock<Regex> =
    re!(r#"go\.todaytvseries1\.com/full\?[^"']*url=([A-Za-z0-9+/=%]+)"#);
static RE_TT_LIST_LINK: LazyLock<Regex> =
    re!(r#"href="(/tv-series/[0-9]+-[a-z0-9-/]+)""#);

/// base64 (url-safe padding tolerant) -> String
fn b64_decode(s: &str) -> Option<String> {
    use base64::Engine as _;
    let clean: String = s.chars().filter(|c| !c.is_whitespace()).collect();
    let mut buf = clean.clone();
    while buf.len() % 4 != 0 {
        buf.push('=');
    }
    let bytes = base64::engine::general_purpose::STANDARD.decode(buf.as_bytes()).ok()?;
    String::from_utf8(bytes).ok()
}

/// "Prd.Pjd.S01E06.72HC.rar" -> "720p (HEVC)" style label
fn tt_quality_label(file: &str) -> String {
    let lower = file.to_lowercase();
    for (pat, label) in [
        ("2160", "2160p"),
        ("1080", "1080p"),
        ("72hc", "720p (H.264)"),
        ("720", "720p"),
        ("480", "480p"),
    ] {
        if lower.contains(pat) {
            return label.to_string();
        }
    }
    if lower.contains("18hc") {
        return "1080p".to_string();
    }
    "unknown quality".to_string()
}

/// episode-aware natural sort: S01E02 after S01E01, E09 before E10
fn natural_cmp(a: &str, b: &str) -> std::cmp::Ordering {
    let num = |s: &str, pat: &str| -> i64 {
        match s.to_lowercase().find(pat) {
            None => 0,
            Some(i) => {
                let rest = &s[i + pat.len()..];
                let digits: String =
                    rest.chars().take_while(|c| c.is_ascii_digit()).collect();
                digits.parse().unwrap_or(0)
            }
        }
    };
    let (ae, be) = (num(a, "e"), num(b, "e"));
    ae.cmp(&be).then_with(|| a.cmp(b))
}

fn chrono_now() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

fn first(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

/// "fighter-2024-hindi-webrip-full-movie" -> "Fighter 2024 Hindi Webrip Full Movie"
fn slug_to_title(slug: &str) -> String {
    slug.split('-')
        .filter(|w| !w.is_empty())
        .map(|w| {
            let mut c = w.chars();
            match c.next() {
                Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
                None => String::new(),
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn urlencode(s: &str) -> String {
    let mut out = String::new();
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char)
            }
            _ => out.push_str(&format!("%{:02X}", b)),
        }
    }
    out
}

/// Prefer the server's own file name, then the URL's, then a sane default.
fn output_name(filename: Option<&str>, url: &str) -> String {
    let clean = |s: &str| -> String {
        s.chars()
            .map(|c| if "/\\:*?\"<>|".contains(c) { '_' } else { c })
            .collect::<String>()
            .trim()
            .to_string()
    };
    if let Some(f) = filename {
        let f = clean(f);
        if !f.is_empty() && f.contains('.') {
            return f;
        }
    }
    let u = clean(&url_filename(url));
    if u.contains('.') && u != "download.bin" {
        return u;
    }
    filename.map(|f| clean(f)).filter(|f| !f.is_empty()).unwrap_or(u)
}

/// Where the catalog/domain caches live: $XDG_CACHE_HOME/hdtui, else
/// ~/.cache/hdtui (works on macOS and Linux alike), else the temp dir.
fn cache_dir() -> PathBuf {
    if let Some(d) = std::env::var_os("HDTUI_CACHE_DIR") {
        if !d.is_empty() {
            return PathBuf::from(d);
        }
    }
    if let Some(d) = std::env::var_os("XDG_CACHE_HOME") {
        if !d.is_empty() {
            return PathBuf::from(d).join("hdtui");
        }
    }
    if let Some(h) = std::env::var_os("HOME") {
        return PathBuf::from(h).join(".cache").join("hdtui");
    }
    std::env::temp_dir().join("hdtui-cache")
}

fn which(prog: &str) -> bool {
    std::env::var("PATH")
        .map(|p| {
            p.split(':').any(|d| {
                let p = std::path::Path::new(d).join(prog);
                p.exists()
            })
        })
        .unwrap_or(false)
}

pub fn which_aria2() -> bool {
    which("aria2c")
}

/// Levenshtein-free similarity: SequenceMatcher-style ratio approximation
/// (2 * matches / (len1 + len2)) over the longest matching blocks.
fn str_ratio(a: &str, b: &str) -> f64 {
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    if a.is_empty() || b.is_empty() {
        return if a.is_empty() && b.is_empty() { 1.0 } else { 0.0 };
    }
    // difflib.SequenceMatcher equivalent: greedy longest-block matching
    let mut matches = 0usize;
    let mut ai = 0usize;
    let mut bi = 0usize;
    while ai < a.len() && bi < b.len() {
        // find the longest common block starting anywhere in the remainder
        let mut best_len = 0usize;
        let mut best_a = 0usize;
        let mut best_b = 0usize;
        for i in ai..a.len() {
            for j in bi..b.len() {
                let mut l = 0usize;
                while i + l < a.len() && j + l < b.len() && a[i + l] == b[j + l] {
                    l += 1;
                }
                if l > best_len {
                    best_len = l;
                    best_a = i;
                    best_b = j;
                }
            }
        }
        if best_len < 2 {
            break;
        }
        matches += best_len;
        ai = best_a + best_len;
        bi = best_b + best_len;
    }
    2.0 * matches as f64 / (a.len() + b.len()) as f64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn live_search_and_resolve() {
        let a = Agent::new();
        let (matches, imdb, domain) = a.find_movie("jailer 2").await.expect("find_movie");
        println!("domain: {:?}, imdb: {:?}, matches: {}", domain, imdb, matches.len());
        assert!(!matches.is_empty(), "no search matches");

        let r = a.resolve("tt33318732", Some("1080p")).await;
        println!("error: {:?}", r.error);
        for q in &r.qualities {
            println!("  {} | {} | {} links, best: {:?}",
                q.label, q.resolved_via, q.links.len(),
                q.best.as_ref().map(|b| b.name.clone()));
        }
        assert!(r.error.is_none(), "resolve error: {:?}", r.error);
        assert!(
            r.qualities.iter().any(|q| !q.links.is_empty()),
            "no links resolved"
        );
    }

    #[tokio::test]
    async fn live_server_link() {
        let a = Agent::new();
        let r = a.resolve_server_link("https://hubdrive.blog/file/2286128661").await;
        assert!(!r.qualities[0].links.is_empty(), "server link resolve failed");
    }

    #[tokio::test]
    async fn bench_phases() {
        // keep the benchmark's cache inside the temp dir (the sandbox blocks ~/.cache)
        let dir = std::env::temp_dir().join("hdtui-bench-cache");
        std::env::set_var("HDTUI_CACHE_DIR", &dir);
        let _ = std::fs::remove_dir_all(&dir);
        // --- cold: no disk cache, fresh process equivalent
        let t = Instant::now();
        let a = Agent::new();
        let _ = a.find_domain().await;
        let domain_ms = t.elapsed();
        let t = Instant::now();
        let cat = a.catalog().await;
        let catalog_cold = t.elapsed();
        let t = Instant::now();
        let (m, _, _) = a.find_movie("fighter").await.unwrap();
        let search_cold = t.elapsed();
        println!("cold domain {:?}, cold catalog {:?} ({} posts), first search {:?}",
                 domain_ms, catalog_cold, cat.as_ref().map(|c| c.len()).unwrap_or(0), search_cold,);
        let top = m[0].url.clone();

        // --- warm: what the user actually sees from the second run onward
        let t = Instant::now();
        let b = Agent::new();
        let _ = b.find_domain().await;
        let b_cat = b.catalog().await.map(|c| c.len()).unwrap_or(0);
        let warm_start = t.elapsed();
        let t = Instant::now();
        let _ = b.find_movie("fighter").await.unwrap();
        let search_warm = t.elapsed();
        println!("warm domain+catalog {:?} ({} posts), warm search {:?}",
                 warm_start, b_cat, search_warm);

        // --- resolve: page fetch, then every quality (prefetched by the search)
        tokio::time::sleep(Duration::from_millis(1500)).await; // let the prefetch land
        let t = Instant::now();
        let r = b.resolve_page(&top, Some("1080p")).await;
        let resolve = t.elapsed();
        println!("resolve 1080p {:?} -> {} quality, {} live links",
                 resolve, r.qualities.len(), r.qualities.iter().map(|q| q.links.len()).sum::<usize>());
        let t = Instant::now();
        let _ = b.find_movie("jailer 2").await.unwrap();
        println!("another search {:?}", t.elapsed());
        assert!(search_warm < Duration::from_millis(600), "warm search too slow: {search_warm:?}");
    }

    #[tokio::test]
    async fn live_download_starts() {
        // the download path must really pull bytes, with the server's file name
        let a = Agent::new();
        let url = "https://new17.hdhub4u.cl/fighter-2024-hindi-webrip-full-movie/";
        let r = a.resolve_page(url, Some("1080p")).await;
        let q = r.qualities.iter().find(|q| !q.links.is_empty()).expect("no live links");
        let best = q.best.clone().expect("no best link");
        let dir = std::env::temp_dir().join("hdtui-dl-test");
        let dir_s = dir.to_string_lossy().to_string();
        let _ = tokio::fs::remove_dir_all(&dir).await;
        println!("downloading {} as {:?}", best.url, best.filename);
        let task = tokio::spawn(async move {
            a.download(&best.url, best.filename.as_deref(), best.ranged, Some(url), &dir_s, &[], &[]).await
        });
        tokio::time::sleep(Duration::from_secs(8)).await;
        task.abort();
        let mut entries = tokio::fs::read_dir(&dir).await.expect("no output dir");
        let mut biggest: u64 = 0;
        let mut names = Vec::new();
        while let Ok(Some(e)) = entries.next_entry().await {
            let m = e.metadata().await.unwrap();
            names.push(e.file_name().to_string_lossy().to_string());
            biggest = biggest.max(m.len());
        }
        println!("partial files: {names:?} ({biggest} bytes)");
        let _ = tokio::fs::remove_dir_all(&dir).await;
        assert!(biggest > 1_000_000, "download did not pull data: {biggest} bytes");
        assert!(
            names.iter().any(|n| n.ends_with(".mkv")),
            "wrong file name: {names:?}"
        );
    }

    #[tokio::test]
    async fn live_jailer_short_query() {
        // "jailer" must still surface the site's Jailer 2 post instead of
        // dead-ending because IMDb canonicalised to Jailer (2023)
        let a = Agent::new();
        let (matches, _, _) = a.find_movie("jailer").await.expect("find_movie");
        for m in matches.iter().take(3) {
            println!("  {:.2} {} -> {}", m.score, m.title, m.url);
        }
        assert!(!matches.is_empty(), "jailer dead-ended");
        assert!(matches[0].url.contains("jailer"), "top: {}", matches[0].url);
    }

    #[tokio::test]
    async fn live_links_are_downloadable() {
        // every link offered for a quality must answer a ranged GET with a file
        let a = Agent::new();
        let url = "https://new17.hdhub4u.cl/fighter-2024-hindi-webrip-full-movie/";
        let r = a.resolve_page(url, Some("1080p")).await;
        assert!(r.error.is_none(), "resolve error: {:?}", r.error);
        for q in &r.qualities {
            println!("{} -> {} link(s) via {}", q.label, q.links.len(), q.resolved_via);
            for l in &q.links {
                println!("   [{}] {} ({:?})", l.name, l.url, l.filename);
                let agent = Agent::new();
                let ok = agent
                    .verify_link(l.clone())
                    .await;
                assert!(ok.is_some(), "offered a dead link: {}", l.url);
            }
        }
    }

    #[tokio::test]
    async fn live_fighter_2024() {
        // "fighter" must pick the 2024 film, not Street Fighter
        let a = Agent::new();
        let (matches, imdb, _) = a.find_movie("fighter").await.expect("find_movie");
        println!("imdb: {:?}", imdb);
        for m in matches.iter().take(5) {
            println!("  {:.2} {} -> {}", m.score, m.title, m.url);
        }
        assert!(!matches.is_empty(), "no matches");
        assert!(
            matches[0].url.contains("fighter-2024"),
            "top match was: {} ({})",
            matches[0].title, matches[0].url
        );
    }

    #[tokio::test]
    async fn live_fuzzy_search() {
        // typo: "figher" must be corrected through IMDb and end in links
        let a = Agent::new();
        let r = a.resolve("figher", None).await;
        println!("imdb: {:?}", r.imdb);
        println!("matches: {:?}", r.matches.iter().map(|m| (m.score, first(&m.title, 60))).collect::<Vec<_>>());
        println!("title: {:?}, error: {:?}", r.title, r.error);
        for q in r.qualities.iter().take(5) {
            println!("  {} | {} | {} links", q.label, q.resolved_via, q.links.len());
        }
        assert!(r.error.is_none(), "error: {:?}", r.error);
        assert!(r.imdb.is_some(), "IMDb correction did not fire");
        let title = r.imdb.as_ref().unwrap().title.to_lowercase();
        assert!(title.contains("fighter"), "interpreted as: {}", title);
        assert!(
            r.qualities.iter().any(|q| !q.links.is_empty()),
            "no links resolved end-to-end"
        );
    }

    #[tokio::test]
    async fn live_gd_backed_page() {
        // This page's only mirrors are 10Gbps/PixelServer buttons that end on an
        // HTML interstitial carrying a Google Drive link. They used to resolve
        // to nothing at all; they must now come back as real, fetchable files.
        let a = Agent::new();
        let url = "https://new17.hdhub4u.cl/thor-ragnarok-2017-bluray-hindi-dual-audio-x264-full-movie/";
        let r = a.resolve_page(url, Some("1080p")).await;
        assert!(r.error.is_none(), "resolve error: {:?}", r.error);
        let q = r.qualities.iter().find(|q| !q.links.is_empty()).expect("no links at all");
        println!("{} via {} -> {} link(s)", q.label, q.resolved_via, q.links.len());
        for l in &q.links {
            println!("   [{}] {:?}", l.name, l.filename);
            assert!(l.filename.is_some(), "no file name for {}", l.url);
        }
        // and the file really streams
        let best = q.best.clone().unwrap();
        let dir = std::env::temp_dir().join("hdtui-gd-test");
        let dir_s = dir.to_string_lossy().to_string();
        let _ = tokio::fs::remove_dir_all(&dir).await;
        let agent = Agent::new();
        let task = tokio::spawn(async move {
            agent
                .download(&best.url, best.filename.as_deref(), best.ranged, None, &dir_s, &[], &[])
                .await
        });
        tokio::time::sleep(Duration::from_secs(8)).await;
        task.abort();
        let mut biggest: u64 = 0;
        if let Ok(mut entries) = tokio::fs::read_dir(&dir).await {
            while let Ok(Some(e)) = entries.next_entry().await {
                biggest = biggest.max(e.metadata().await.map(|m| m.len()).unwrap_or(0));
            }
        }
        let _ = tokio::fs::remove_dir_all(&dir).await;
        println!("pulled {biggest} bytes in 8s");
        assert!(biggest > 1_000_000, "google drive mirror did not stream: {biggest} bytes");
    }
}

/// Per-token fuzzy similarity: each query token's best match among the
/// title's tokens, averaged. Catches typos ("figher" ~ "Fighter" = 0.92).
fn token_fuzzy(query: &str, title: &str) -> f64 {
    let qt: Vec<String> = RE_TOKEN
        .find_iter(&query.to_lowercase())
        .map(|m| m.as_str().to_string())
        .collect();
    if qt.is_empty() {
        return 0.0;
    }
    let nt = normalize_title(title).to_lowercase();
    let tt: Vec<String> = RE_TOKEN.find_iter(&nt).map(|m| m.as_str().to_string()).collect();
    if tt.is_empty() {
        return 0.0;
    }
    let sum: f64 = qt
        .iter()
        .map(|t| tt.iter().map(|x| str_ratio(t, x)).fold(0.0f64, f64::max))
        .sum();
    sum / qt.len() as f64
}

/// Candidate domains, ordered by how likely they are to be live: the number
/// the site last used (17) first, then its neighbours outward.
fn candidates() -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut push = |d: String| {
        if !out.contains(&d) {
            out.push(d);
        }
    };
    let mut numbers: Vec<i32> = (13..33).collect();
    numbers.sort_by_key(|n| (n - 17).abs());
    for tld in ["cl", "com", "in", "es", "icu", "mx", "one", "fyi"] {
        for n in &numbers {
            push(format!("new{n}.hdhub4u.{tld}"));
        }
    }
    for tld in ["cl", "es", "in", "icu", "mx", "com"] {
        push(format!("hdhub4u.{tld}"));
    }
    out
}



#[cfg(test)]
mod tt_tests {
    use super::*;

    #[tokio::test]
    async fn ttv_search_and_resolve() {
        let a = Agent::new();
        let (matches, imdb, _) = a.find_movie("pride and prejudice netflix").await.expect("find");
        println!("matches: {}", matches.len());
        for m in matches.iter().take(3) {
            println!("  {:.2} [{}] {}", m.score, m.source, first(&m.title, 60));
        }
        let tt = matches.iter().find(|m| m.source == "ttv")
            .expect("no ttv match for a netflix-series query");
        // the full resolve() picks the top match (hdhub here, same title) and
        // must still produce working links
        let r = a.resolve("pride and prejudice netflix", None).await;
        println!("resolve() error: {:?}", r.error);
        assert!(r.error.is_none());
        assert!(
            r.qualities.iter().any(|q| !q.links.is_empty()),
            "resolve() produced no links"
        );
        // and the ttv provider itself resolves end-to-end
        let r2 = a.resolve_tt(&tt.url).await;
        println!("ttv qualities:");
        for q in &r2.qualities {
            println!("  {} -> {} links, first: {:?}",
                q.label, q.links.len(), q.links.first().map(|l| first(&l.name, 50)));
        }
        assert!(!r2.qualities.is_empty(), "no ttv qualities");
        assert!(r2.qualities.iter().all(|q| !q.links.is_empty()));
        // the first link must be a direct renewgap URL
        let l = &r2.qualities[0].links[0];
        assert!(l.url.contains("renewgap.com"), "not direct: {}", l.url);
    }
}

#[cfg(test)]
mod cf_tests {
    use super::*;

    #[tokio::test]
    async fn flaresolverr_multi() {
        let a = Agent::new();
        if std::env::var("HDTUI_FLARESOLVERR").is_err() {
            println!("skipping: HDTUI_FLARESOLVERR not set");
            return;
        }
        let cases: [(&str, &str, Option<&str>); 3] = [
            ("best-moviez.ws", "https://best-moviez.ws/", Some("Best-MovieZ")),
            ("free-movies.to", "https://free-movies.to/", Some("Free movie")),
            ("tuktukcinemas.com", "https://tuktukcinemas.com/", None),
        ];
        for (host, url, expect) in cases {
            match a.get(url, None).await {
                Some(h) => println!(
                    "{host}: {} bytes; title-match: {:?}",
                    h.len(),
                    expect.map(|e| h.contains(e))
                ),
                None => println!("{host}: FAILED"),
            }
        }
    }


    #[tokio::test]
    async fn flaresolverr_psa() {
        println!("cache dir: {:?}", cache_dir());
        if std::env::var("HDTUI_FLARESOLVERR").is_err() {
            println!("skipping: HDTUI_FLARESOLVERR not set");
            return;
        }
        let a = Agent::new();
        let html = a.get("https://psarips.is/", None).await.expect("psa");
        println!("psa len: {}", html.len());
        // session file should exist now
        println!("session cached: {:?}", a.load_cf_session("psarips.is").await.is_some());
        assert!(html.contains("PSArips") || html.len() > 50_000);
    }
}
