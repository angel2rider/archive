//! Native port of the HDHub4u bypass chain (formerly hdhub4u_bypass.py +
//! hdhub_agent.py). One static binary, no Python, no pip — reqwest + regex.
//!
//! movie page -> hubdrive/hubcdn -> hubcloud -> gamerxyt -> final direct links
//! obfuscated links -> hblinks.lol archive fallback (size-verified)

use regex::Regex;
use serde_json::Value;
use std::sync::{Arc, LazyLock};
use std::time::Duration;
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
#[derive(Clone, Debug)]
pub struct Match {
    pub title: String,
    pub url: String,
    pub score: f64,
}

#[derive(Clone, Debug)]
pub struct Link {
    pub name: String,
    pub url: String,
    /// real file name from Content-Disposition once verified
    pub filename: Option<String>,
    /// total file size from Content-Range once verified
    pub size: Option<u64>,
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
static RE_DL_NAME: LazyLock<Regex> = re!(r"(?i)Download\s*\[([^\]]+)\]");
static RE_QUALITY_LABEL: LazyLock<Regex> = re!(r"\d{3,4}p|4K|2160p");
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

fn first_match<'a>(re: &Regex, text: &'a str) -> Option<&'a str> {
    re.find(text).map(|m| m.as_str())
}

// -------------------------------------------------------------------- agent
#[derive(Clone)]
pub struct Agent {
    http: reqwest::Client,
    domain: Arc<AsyncMutex<Option<String>>>,
    catalog: Arc<AsyncMutex<Option<Arc<Vec<(String, String)>>>>>,
}

impl Agent {
    pub fn new() -> Self {
        let http = reqwest::Client::builder()
            .user_agent(UA)
            .gzip(true)
            .timeout(Duration::from_secs(30))
            .build()
            .expect("reqwest client");
        Self {
            http,
            domain: Arc::new(AsyncMutex::new(None)),
            catalog: Arc::new(AsyncMutex::new(None)),
        }
    }

    async fn get(&self, url: &str, referer: Option<&str>) -> Option<String> {
        let mut req = self.http.get(url);
        if let Some(r) = referer {
            req = req.header("Referer", r);
        }
        match req.send().await {
            Ok(resp) if resp.status().is_success() => resp.text().await.ok(),
            _ => None,
        }
    }

    /// Probe every known HDHub4u domain in parallel; first live one wins.
    pub async fn find_domain(&self) -> Option<String> {
        let cached = self.domain.lock().await.clone();
        if let Some(d) = cached {
            return Some(d);
        }
        let mut set = JoinSet::new();
        for d in candidates() {
            let http = self.http.clone();
            set.spawn(async move {
                let url = format!("https://{d}/");
                match http
                    .get(&url)
                    .timeout(Duration::from_secs(5))
                    .send()
                    .await
                {
                    Ok(r) if r.status().is_success() => {
                        let ok = r
                            .text()
                            .await
                            .map(|t| t.to_lowercase().contains("hdhub4u"))
                            .unwrap_or(false);
                        if ok {
                            Some(d)
                        } else {
                            None
                        }
                    }
                    _ => None,
                }
            });
        }
        let found = loop {
            match set.join_next().await {
                None => break None,
                Some(Ok(Some(d))) => break Some(d),
                Some(Ok(None)) | Some(Err(_)) => continue,
            }
        };
        if let Some(d) = &found {
            *self.domain.lock().await = Some(d.clone());
        }
        found
    }

    pub async fn imdb_to_title(&self, imdb_id: &str) -> Option<ImdbInfo> {
        let imdb_id = imdb_id.trim().to_lowercase();
        if !imdb_id.starts_with("tt") || imdb_id.len() < 3 {
            return None;
        }
        let c = imdb_id.as_bytes()[2] as char;
        let url = format!("https://v2.sg.media-imdb.com/suggestion/{c}/{imdb_id}.json");
        let text = self.get(&url, None).await?;
        let v: Value = serde_json::from_str(&text).ok()?;
        for d in v.get("d")?.as_array()? {
            if d.get("id")?.as_str()?.eq_ignore_ascii_case(&imdb_id) {
                return Some(ImdbInfo {
                    id: imdb_id,
                    title: d.get("l")?.as_str()?.to_string(),
                    year: d.get("y").and_then(|y| y.as_i64()),
                });
            }
        }
        None
    }

    /// Full post catalog from the WordPress sitemaps (cached for the session).
    /// The site's `?s=` search now 302s to the homepage for guests, so the
    /// sitemap is the reliable index. Returns [(url, title-from-slug)].
    async fn catalog(&self) -> Option<Arc<Vec<(String, String)>>> {
        {
            let cached = self.catalog.lock().await;
            if let Some(c) = cached.as_ref() {
                return Some(c.clone());
            }
        }
        let domain = self.find_domain().await?;
        let index = self.get(&format!("https://{domain}/sitemap.xml"), None).await?;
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
        let mut entries: Vec<(String, String)> = Vec::new();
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
                entries.push((loc, title));
            }
        }
        if entries.is_empty() {
            return None;
        }
        let arc = Arc::new(entries);
        *self.catalog.lock().await = Some(arc.clone());
        Some(arc)
    }

    async fn search_hblinks(&self, query: &str) -> Vec<(String, String)> {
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
        let q = normalize_title(query_title).to_lowercase();
        let t = normalize_title(candidate_title).to_lowercase();
        if q.is_empty() || t.is_empty() {
            return 0.0;
        }
        let qtok: Vec<String> = RE_TOKEN.find_iter(&q).map(|m| m.as_str().to_string()).collect();
        let ttok: std::collections::HashSet<String> =
            RE_TOKEN.find_iter(&t).map(|m| m.as_str().to_string()).collect();
        let base = if !qtok.is_empty() && qtok.iter().all(|k| ttok.contains(k)) {
            // every query token is in the title — but a title with extra
            // content words is a different movie ("fighter" vs "street
            // fighter"), so penalise non-metadata extras
            let extras = ttok
                .iter()
                .filter(|k| {
                    !qtok.contains(k) && !META_TOKENS.contains(&k.as_str()) && !RE_YEAR.is_match(k)
                })
                .count();
            0.92 - 0.05 * extras.min(4) as f64
        } else {
            let ratio = str_ratio(&q, &t);
            let coverage = if qtok.is_empty() {
                0.0
            } else {
                qtok.iter().filter(|k| ttok.contains(*k)).count() as f64 / qtok.len() as f64
            };
            (ratio * (1.0 + 0.35 * coverage)).min(1.0)
        };
        let mut base = base;
        let qyear_str = year
            .map(|y| y.to_string())
            .or_else(|| RE_YEAR.find(query_title).map(|m| m.as_str().to_string()));
        if let Some(y) = year {
            if RE_YEAR.is_match(candidate_title)
                && RE_YEAR.find(candidate_title).unwrap().as_str() == y.to_string()
            {
                base = (base + 0.05).min(1.0);
            }
        }
        // A year that disagrees with the query's year is a strong signal we
        // have the wrong title — but only when the user actually typed a year.
        // A year that came from IMDb canonicalisation ("jailer" -> Jailer 2023)
        // is a guess, so it only nudges the score: the site's "Jailer 2 (2026)"
        // must still show up rather than dead-ending the search.
        if let Some(qy) = &qyear_str {
            if let Some(cy) = RE_YEAR.find(candidate_title) {
                if qy != cy.as_str() {
                    base -= if year.is_some() && !RE_YEAR.is_match(query_title) { 0.10 } else { 0.35 };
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
                vec![Match { title: String::new(), url: query_title, score: 1.0 }],
                imdb,
                self.domain.lock().await.clone(),
            ));
        }

        // The site's ?s= search is dead for guests (302 -> homepage), so match
        // against the full sitemap catalog. IMDb canonicalisation always runs:
        // "fighter" -> "Fighter (2024)" so the 2024 film beats "Street Fighter".
        let Some(catalog) = self.catalog().await else {
            return Ok((vec![], imdb, self.domain.lock().await.clone()));
        };
        let domain = self.domain.lock().await.clone();

        let canon = self.imdb_suggest_name(&query_title).await;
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

        let mut scored: Vec<Match> = catalog
            .iter()
            .filter_map(|(url, title)| {
                let raw = Self::score(&query_title, title, imdb.as_ref().and_then(|i| i.year));
                let canon_score = canon
                    .as_ref()
                    .map(|c| Self::score(&c.title, title, c.year))
                    .unwrap_or(0.0);
                let score = raw.max(canon_score);
                if score >= 0.65 {
                    Some(Match { title: title.clone(), url: url.clone(), score })
                } else {
                    None
                }
            })
            .collect();
        scored.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
        scored.truncate(20);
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
        let mut links = Vec::new();
        for cap in RE_ANCHOR.captures_iter(html) {
            let inner = &cap[4];
            let url = cap[2].to_string(); // the href itself
            if RE_JS_URL.is_match(&url) {
                continue;
            }
            let Some(name) = RE_DL_NAME.captures(inner) else { continue };
            links.push(Link {
                name: RE_WS.replace_all(&name[1], " ").trim().to_string(),
                url,
                filename: None,
                size: None,
            });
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
        link.url = Self::normalize_direct_url(&link.url)?;
        let resp = self
            .http
            .get(&link.url)
            .header(reqwest::header::RANGE, "bytes=0-0")
            .send()
            .await
            .ok()?;
        let status = resp.status();
        if !(status.is_success() || status == reqwest::StatusCode::PARTIAL_CONTENT) {
            return None;
        }
        let headers = resp.headers();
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
        // an HTML body without a file name is a landing page, not a download
        if ctype.starts_with("text/html") && cdisp.is_none() {
            return None;
        }
        // follow redirects to the real file host (gpdl -> workers.dev -> ...)
        link.url = resp.url().to_string();
        if let Some(cd) = cdisp {
            if let Some(f) = filename_from_disposition(&cd) {
                link.filename = Some(f);
            }
        }
        link.size = size;
        Some(link)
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
        let links = Self::extract_final_links(&html);
        links
            .into_iter()
            .filter(|l| FINAL_HOSTS.iter().any(|k| l.url.contains(k)))
            .collect()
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
    async fn resolve_via_archive(
        &self,
        movie_title: &str,
        label: &str,
    ) -> (String, Vec<Link>) {
        let ranked = self.rank_archives(movie_title, label).await;
        if ranked.is_empty() {
            return (String::new(), vec![]);
        }
        let expected = parse_size_label(label);
        let mut fallback: Option<((String, String), String)> = None;
        for cand in ranked.iter().take(5) {
            let Some(hub) = self.archive_to_hubcloud(&cand.1).await else {
                continue;
            };
            let (gen, size) = self.hubcloud_info(&hub).await;
            let Some(gen) = gen else { continue };
            if fallback.is_none() {
                fallback = Some((cand.clone(), gen.clone()));
            }
            if let (Some(e), Some(s)) = (expected, size) {
                if (s - e).abs() / e <= 0.20 {
                    let links = self.verify_all(self.resolve_gen(&gen, &hub).await).await;
                    if !links.is_empty() {
                        return (format!("archive:{}", first(&cand.0, 60)), links);
                    }
                }
            }
        }
        match fallback {
            Some((cand, gen)) => (
                format!("archive (size differs):{}", first(&cand.0, 50)),
                self.verify_all(self.resolve_gen(&gen, &cand.1).await).await,
            ),
            None => (String::new(), vec![]),
        }
    }

    async fn resolve_option(
        &self,
        movie_title: &str,
        href: &str,
        server: &str,
        label: &str,
    ) -> (String, Vec<Link>) {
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
            // every mirror for this quality is dead -> try the archive
            let (amethod, alinks) = self.resolve_via_archive(movie_title, label).await;
            if !alinks.is_empty() {
                return (format!("{method} (dead) -> {amethod}"), alinks);
            }
            return (method, vec![]);
        }
        self.resolve_via_archive(movie_title, label).await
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

        let mut set = JoinSet::new();
        for (label, href, server) in options {
            let agent = self.clone();
            let title = title.clone();
            set.spawn(async move {
                let (method, links) =
                    agent.resolve_option(&title, &href, &server, &label).await;
                (label, server, method, links)
            });
        }

        let mut qualities = Vec::new();
        while let Some(res) = set.join_next().await {
            if let Ok((label, server, method, links)) = res {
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
                let is_server = ["hubdrive.", "hubcloud.", "hubcdn."]
                    .iter()
                    .any(|s| pick.url.contains(s))
                    && !pick.url.contains("hdhub4u");
                let res = if is_server {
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
        url: &str,
        filename: Option<&str>,
        referer: Option<&str>,
        output_dir: &str,
        mirrors: &[String],
        fallbacks: &[String],
    ) -> Result<String, String> {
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
        for (i, urls) in attempts.iter().enumerate() {
            if i > 0 {
                println!("  retrying with the next mirror...");
            }
            match Self::download_once(urls, &name, referer, output_dir).await {
                Ok(path) => return Ok(path),
                Err(e) => last_err = e,
            }
        }
        Err(last_err)
    }

    async fn download_once(
        urls: &[String],
        filename: &str,
        referer: Option<&str>,
        output_dir: &str,
    ) -> Result<String, String> {
        let primary = &urls[0];
        let dest = format!("{output_dir}/{filename}");
        let aria = which("aria2c");
        let status = if aria {
            let mut cmd = tokio::process::Command::new("aria2c");
            cmd.args([
                "-x", "16", "--max-connection-per-server", "16",
                "--split", "32", "--min-split-size", "1M",
                "-k", "1M", "--continue=true", "--auto-file-renaming=false",
                "--file-allocation=none", "--max-tries=5",
                "--connect-timeout", "10", "--timeout", "30",
                "-d", output_dir, "-o", filename,
                "--referer", referer.unwrap_or(primary), primary,
            ]);
            for u in &urls[1..] {
                cmd.arg(u);
            }
            cmd.kill_on_drop(true);
            cmd.status().await.map_err(|e| e.to_string())?
        } else {
            let mut cmd = tokio::process::Command::new("curl");
            cmd.args(["-L", "-C", "-", "--retry", "5", "--retry-delay", "3",
                      "-o", &dest, primary]);
            if let Some(r) = referer {
                cmd.args(["-e", r]);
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
            Agent::download(&best.url, best.filename.as_deref(), Some(url), &dir_s, &[], &[]).await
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

fn candidates() -> Vec<String> {
    let mut out = vec!["new17.hdhub4u.cl".to_string()];
    for n in 13..32 {
        for tld in ["cl", "com", "es", "in", "icu", "mx", "one", "fyi"] {
            let d = format!("new{n}.hdhub4u.{tld}");
            if !out.contains(&d) {
                out.push(d);
            }
        }
    }
    for tld in ["cl", "es", "in", "icu", "mx", "com"] {
        out.push(format!("hdhub4u.{tld}"));
    }
    out
}

