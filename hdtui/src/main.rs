//! hdtui — interactive menus for the HDHub4u bypass and Netflix downloader.
//!
//! The resolution logic lives in `hdhub_agent.py` (JSON); this TUI drives it
//! and gives every step a menu: search → match → qualities → links → download.

use dialoguer::{theme::ColorfulTheme, Input, Select};
use serde::Deserialize;
use serde_json::Value;
use std::io::Write;
use std::process::Command;
use std::{env, path::PathBuf};

#[derive(Deserialize, Clone)]
struct Match {
    #[serde(default)]
    title: String,
    url: String,
    #[serde(default)]
    score: f64,
}

#[derive(Deserialize, Clone)]
struct Link {
    name: String,
    url: String,
}

#[derive(Deserialize, Clone)]
struct Quality {
    label: String,
    #[serde(default)]
    server: String,
    #[serde(default)]
    resolved_via: String,
    #[serde(default)]
    links: Vec<Link>,
    #[serde(default)]
    best: Option<Link>,
}

#[derive(Deserialize)]
struct Search {
    #[serde(default)]
    domain: Option<String>,
    #[serde(default)]
    matches: Vec<Match>,
}

#[derive(Deserialize)]
struct Resolve {
    #[serde(default)]
    title: Option<String>,
    #[serde(default)]
    url: Option<String>,
    #[serde(default)]
    qualities: Vec<Quality>,
    #[serde(default)]
    error: Option<String>,
}

// ----------------------------------------------------------------- helpers
fn find_script(name: &str) -> Option<PathBuf> {
    let mut roots = Vec::new();
    if let Ok(d) = env::current_dir() {
        roots.push(d);
    }
    if let Ok(exe) = env::current_exe() {
        if let Some(d) = exe.parent() {
            roots.push(d.to_path_buf());
        }
    }
    for root in roots {
        let mut dir = Some(root);
        for _ in 0..6 {
            let Some(d) = dir else { break };
            let p = d.join(name);
            if p.exists() {
                return Some(p);
            }
            dir = d.parent().map(|x| x.to_path_buf());
        }
    }
    None
}

fn agent_json(args: &[&str]) -> Result<Value, String> {
    let script = find_script("hdhub_agent.py")
        .ok_or("hdhub_agent.py not found next to this tool")?;
    let out = Command::new("python3")
        .arg(&script)
        .args(args)
        .output()
        .map_err(|e| format!("could not run python3: {e}"))?;
    let stdout = String::from_utf8_lossy(&out.stdout).to_string();
    if out.status.success() {
        serde_json::from_str(&stdout)
            .map_err(|e| format!("agent returned bad JSON: {e}\n{}", first(&stdout, 300)))
    } else {
        Err(format!(
            "agent failed: {}",
            first(&String::from_utf8_lossy(&out.stderr), 300)
        ))
    }
}

fn first(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn choose(prompt: &str, items: &[String]) -> dialoguer::Result<Option<usize>> {
    Select::with_theme(&ColorfulTheme::default())
        .with_prompt(prompt)
        .items(items)
        .default(0)
        .interact_opt()
}

fn ask(prompt: &str) -> dialoguer::Result<String> {
    Input::with_theme(&ColorfulTheme::default())
        .with_prompt(prompt)
        .allow_empty(true)
        .interact_text()
}

fn copy_to_clipboard(text: &str) -> bool {
    Command::new("pbcopy")
        .stdin(std::process::Stdio::piped())
        .spawn()
        .and_then(|mut c| {
            c.stdin
                .as_mut()
                .unwrap()
                .write_all(text.as_bytes())
        })
        .is_ok()
}

fn aria2_available() -> bool {
    Command::new("aria2c")
        .arg("--version")
        .output()
        .map(|o| o.status.success())
        .unwrap_or(false)
}

/// Pull the filename out of a direct URL (R2 disposition param or path tail)
/// so sibling links serving the same file can be used as mirrors.
fn url_filename(url: &str) -> String {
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

/// Sibling links that serve the exact same file -> aria2c splits across
/// their hosts (16 connections each instead of 16 total).
fn mirror_urls(links: &[Link], best_url: &str, limit: usize) -> Vec<String> {
    let target = url_filename(best_url);
    links
        .iter()
        .filter(|l| l.url != best_url && url_filename(&l.url) == target)
        .take(limit - 1)
        .map(|l| l.url.clone())
        .collect()
}

fn pause() {
    println!("\nPress Enter to continue...");
    let mut line = String::new();
    let _ = std::io::stdin().read_line(&mut line);
}

// -------------------------------------------------------------- resolving
fn resolve_query(query: &str, quality: Option<&str>) -> Result<Resolve, String> {
    let mut args: Vec<String> = vec![
        "resolve".into(),
        query.into(),
        "-o".into(),
        "./downloads".into(),
    ];
    if let Some(q) = quality {
        args.push("-q".into());
        args.push(q.into());
    }
    let refs: Vec<&str> = args.iter().map(|s| s.as_str()).collect();
    let v = agent_json(&refs)?;
    serde_json::from_value(v).map_err(|e| format!("unexpected agent output: {e}"))
}

fn quality_menu(quality: &Quality, page_url: Option<&str>) -> dialoguer::Result<()> {
    if quality.links.is_empty() {
        println!(
            "\n[!] '{}' via {} resolved but returned no links.\n",
            quality.label, quality.server
        );
        return Ok(());
    }
    let best = quality
        .best
        .clone()
        .unwrap_or_else(|| quality.links[0].clone());
    loop {
        println!("\n{}  ({} links, via {})", quality.label, quality.links.len(), quality.resolved_via);
        for l in &quality.links {
            let mark = if l.url == best.url { "  <-- best" } else { "" };
            println!("  - [{}] {}{}", l.name, l.url, mark);
        }
        let options = vec![
            "Download best link (aria2c / curl)".to_string(),
            "Download a specific link".to_string(),
            "Copy best link to clipboard".to_string(),
            "Copy best link as aria2c command".to_string(),
            "Back".to_string(),
        ];
        let pick = choose("What now?", &options)?;
        let mirrors = mirror_urls(&quality.links, &best.url, 3);
        match pick {
            None | Some(4) => return Ok(()),
            Some(0) => {
                download_url(&best.url, page_url, &mirrors);
                pause();
            }
            Some(1) => {
                let items: Vec<String> = quality
                    .links
                    .iter()
                    .map(|l| format!("[{}] {}", l.name, first(&l.url, 80)))
                    .collect();
                if let Ok(Some(i)) = choose("Which link?", &items) {
                    let l = &quality.links[i];
                    download_url(&l.url, page_url, &[]);
                    pause();
                }
            }
            Some(2) => {
                let ok = copy_to_clipboard(&best.url);
                println!("{}", if ok { "Copied." } else { "pbcopy failed." });
            }
            Some(3) => {
                let mut all = vec![best.url.clone()];
                all.extend(mirrors.iter().cloned());
                let cmd = if aria2_available() {
                    format!(
                        "aria2c -x 16 --max-connection-per-server 16 --split 32 \
                         --min-split-size 1M -d downloads {}",
                        all.iter().map(|u| format!("'{u}'")).collect::<Vec<_>>().join(" ")
                    )
                } else {
                    format!("curl -L -C - -o downloads/ '{}' ", best.url)
                };
                let ok = copy_to_clipboard(&cmd);
                println!("{}", if ok { "aria2c command copied." } else { "pbcopy failed." });
            }
            _ => {}
        }
    }
}

fn download_url(url: &str, referer: Option<&str>, mirrors: &[String]) {
    std::fs::create_dir_all("./downloads").ok();
    let filename = url_filename(url);
    if aria2_available() {
        let mut cmd = Command::new("aria2c");
        cmd.args(["-x", "16", "--max-connection-per-server", "16",
                  "--split", "32", "--min-split-size", "1M",
                  "-k", "1M", "--continue=true", "--auto-file-renaming=false",
                  "--file-allocation=none", "--max-tries=5",
                  "--connect-timeout", "10", "--timeout", "30",
                  "-d", "downloads", "-o", &filename]);
        if let Some(r) = referer {
            cmd.arg(format!("--referer={r}"));
        }
        cmd.arg(url);
        for u in mirrors {
            if u != url {
                cmd.arg(u);
            }
        }
        let status = cmd.status();
        match status {
            Ok(s) if s.success() => println!("\nDownload complete."),
            _ => println!("\nDownload did not finish (see output above)."),
        }
    } else {
        println!("aria2c not found — falling back to curl");
        let mut cmd = Command::new("curl");
        cmd.args(["-L", "-C", "-", "--retry", "5", "--retry-delay", "3"]);
        if let Some(r) = referer {
            cmd.args(["-e", r]);
        }
        let out = cmd
            .args(["-o", "./downloads/file.bin", url])
            .status();
        match out {
            Ok(s) if s.success() => println!("\nDownload complete (saved as file.bin)."),
            _ => println!("\nDownload did not finish."),
        }
    }
}

fn resolve_flow(result: Resolve) -> dialoguer::Result<()> {
    if let Some(err) = result.error {
        println!("\n[!] {err}\n");
        return Ok(());
    }
    let quals: Vec<&Quality> = result
        .qualities
        .iter()
        .filter(|q| !q.links.is_empty())
        .collect();
    if quals.is_empty() {
        println!("\n[!] resolved, but no quality produced links (links expire in 5–8 h; re-resolve on 403)\n");
        return Ok(());
    }
    let title = result
        .title
        .clone()
        .unwrap_or_else(|| "resolved".to_string());
    println!("\n=== {title} ===");
    loop {
        let items: Vec<String> = quals
            .iter()
            .map(|q| {
                let best_name = q
                    .best
                    .as_ref()
                    .map(|b| b.name.as_str())
                    .unwrap_or("-");
                format!(
                    "{:<46} {:<14} {} link(s), best: {}",
                    first(&q.label, 46),
                    first(&q.server, 14),
                    q.links.len(),
                    best_name
                )
            })
            .collect::<Vec<_>>();
        let pick = choose("Pick a quality", &items)?;
        let Some(i) = pick else { return Ok(()) };
        let page_url = result.url.clone();
        quality_menu(quals[i], page_url.as_deref())?;
    }
}

// ------------------------------------------------------------------ flows
fn find_movie_flow() -> dialoguer::Result<()> {
    let query = ask("Movie name or IMDb id (e.g. jailer 2 / tt33318732)")?;
    if query.trim().is_empty() {
        return Ok(());
    }
    println!("\nSearching...");
    let v = match agent_json(&["search", query.trim(), "--json"]) {
        Ok(v) => v,
        Err(e) => {
            println!("\n[!] {e}\n");
            return Ok(());
        }
    };
    let search: Search = serde_json::from_value(v.clone()).unwrap_or(Search {
        domain: None,
        matches: Vec::new(),
    });
    if search.matches.is_empty() {
        println!("\n[!] no matches on {}. Try the exact title, or use the archive flow.\n",
            search.domain.as_deref().unwrap_or("the site"));
        return Ok(());
    }
    if let Some(imdb) = v.get("imdb") {
        println!(
            "\nIMDb: {} ({})",
            imdb.get("title").and_then(|t| t.as_str()).unwrap_or("?"),
            imdb.get("year").and_then(|y| y.as_i64()).unwrap_or(0)
        );
    }
    println!("site: {}", search.domain.as_deref().unwrap_or("?"));
    let items: Vec<String> = search
        .matches
        .iter()
        .map(|m| format!("{:.2}  {}", m.score, first(&m.title, 90)))
        .collect();
    let pick = choose("Pick a match", &items)?;
    let Some(i) = pick else { return Ok(()) };
    let url = search.matches[i].url.clone();
    println!("Resolving every quality (10–30 s, no timers are opened)...");
    match resolve_query(&url, None) {
        Ok(r) => resolve_flow(r)?,
        Err(e) => println!("\n[!] {e}\n"),
    }
    Ok(())
}

fn page_url_flow() -> dialoguer::Result<()> {
    let url = ask("Movie page URL")?;
    if url.trim().is_empty() {
        return Ok(());
    }
    println!("Resolving every quality...");
    match resolve_query(url.trim(), None) {
        Ok(r) => resolve_flow(r)?,
        Err(e) => println!("\n[!] {e}\n"),
    }
    Ok(())
}

fn server_link_flow() -> dialoguer::Result<()> {
    let url = ask("hubdrive / hubcloud / hubcdn link")?;
    if url.trim().is_empty() {
        return Ok(());
    }
    println!("Resolving...");
    match resolve_query(url.trim(), None) {
        Ok(r) => resolve_flow(r)?,
        Err(e) => println!("\n[!] {e}\n"),
    }
    Ok(())
}

fn netflix_flow() -> dialoguer::Result<()> {
    let url = ask("Netflix title URL (https://www.netflix.com/title/...)")?;
    if url.trim().is_empty() {
        return Ok(());
    }
    let quality_opts = vec![
        "best".to_string(),
        "2160 (4K)".to_string(),
        "1440".to_string(),
        "1080".to_string(),
        "720".to_string(),
    ];
    let pick = choose("Quality", &quality_opts)?.unwrap_or(0);
    let quality = match pick {
        0 => None,
        n => Some(quality_opts[n].split(' ').next().unwrap_or("2160").to_string()),
    };
    let season = ask("Season number (blank = just this title)")?;
    let episode = if season.trim().is_empty() {
        String::new()
    } else {
        ask("Episode number (blank = whole season)")?
    };

    let script = find_script("download-netflix.sh")
        .ok_or("download-netflix.sh not found next to this tool");
    let Ok(script) = script else {
        println!("\n[!] download-netflix.sh not found\n");
        return Ok(());
    };

    let mut cmd = Command::new("bash");
    cmd.arg(&script).arg(url.trim());
    if let Some(q) = &quality {
        cmd.args(["--quality", q]);
    }
    if !season.trim().is_empty() {
        cmd.args(["--season", season.trim()]);
    }
    if !episode.trim().is_empty() {
        cmd.args(["--episode", episode.trim()]);
    }
    println!();
    match cmd.status() {
        Ok(s) if s.success() => println!("\nNetflix download finished."),
        _ => println!("\nNetflix download failed — see the messages above (cookies expire every 20–30 days)."),
    }
    pause();
    Ok(())
}

fn serve_flow() -> dialoguer::Result<()> {
    let port = ask("Port (blank = 8377)")?;
    let port = if port.trim().is_empty() {
        "8377".to_string()
    } else {
        port.trim().to_string()
    };
    println!(
        "\nStarting the JSON API on http://127.0.0.1:{port} ...\n\
         /resolve?q=...   /search?q=...   /download?q=...   /status   /openapi.json\n\
         Press Ctrl+C to stop."
    );
    let script = find_script("hdhub_agent.py");
    let Some(script) = script else {
        println!("\n[!] hdhub_agent.py not found\n");
        return Ok(());
    };
    let _ = Command::new("python3")
        .arg(&script)
        .args(["serve", "--port", &port])
        .status();
    Ok(())
}

// ------------------------------------------------------------------- main
fn main() {
    loop {
        println!();
        let options = vec![
            "Find a movie / show (name or IMDb id)".to_string(),
            "Resolve a movie page URL".to_string(),
            "Resolve a server link (hubdrive / hubcloud / hubcdn)".to_string(),
            "Netflix download".to_string(),
            "Start the JSON API server (for apps / agents)".to_string(),
            "Quit".to_string(),
        ];
        let pick = match choose("HDHub TUI", &options) {
            Ok(p) => p,
            Err(_) => break, // Esc / Ctrl-C quits
        };
        let run = match pick {
            None => break,
            Some(0) => find_movie_flow(),
            Some(1) => page_url_flow(),
            Some(2) => server_link_flow(),
            Some(3) => netflix_flow(),
            Some(4) => serve_flow(),
            _ => break,
        };
        if run.is_err() {
            println!("\n[!] menu cancelled\n");
        }
    }
}
