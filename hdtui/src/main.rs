//! hdtui — interactive menus for the HDHub4u bypass and Netflix downloader.
//! Fully standalone: the whole bypass chain is ported to Rust (src/agent.rs);
//! only aria2c/curl (optional) and the shell are invoked for downloads.

use agent::Agent;
use dialoguer::{theme::ColorfulTheme, Input, Select};
use std::io::Write;
use std::process::Command;
use std::{env, path::PathBuf};

mod agent;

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

fn first(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn pause() {
    println!("\nPress Enter to continue...");
    let mut line = String::new();
    let _ = std::io::stdin().read_line(&mut line);
}

// -------------------------------------------------------------- resolving
async fn resolve_flow(agent: &agent::Agent, result: agent::ResolveResult) -> dialoguer::Result<()> {
    if let Some(err) = &result.error {
        println!("\n[!] {err}\n");
        return Ok(());
    }
    let quals: Vec<&agent::Quality> = result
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
                    "{:<46} {:<16} {} link(s), best: {}",
                    first(&q.label, 46),
                    first(&q.server, 16),
                    q.links.len(),
                    best_name
                )
            })
            .collect();
        let pick = choose("Pick a quality", &items)?;
        let Some(i) = pick else { return Ok(()) };
        quality_menu(agent, quals[i], result.url.as_deref()).await?;
    }
}

async fn quality_menu(agent: &agent::Agent, quality: &agent::Quality, page_url: Option<&str>) -> dialoguer::Result<()> {
    if quality.links.is_empty() {
        println!(
            "\n[!] '{}' via {} resolved but every mirror is dead (checked live).\n",
            quality.label, quality.server
        );
        return Ok(());
    }
    let best = quality
        .best
        .clone()
        .unwrap_or_else(|| quality.links[0].clone());
    loop {
        println!(
            "\n{}  ({} links, via {})",
            quality.label,
            quality.links.len(),
            quality.resolved_via
        );
        for l in &quality.links {
            let mark = if l.url == best.url { "  <-- best" } else { "" };
            let file = l
                .filename
                .as_deref()
                .map(|f| format!("  ({f})"))
                .unwrap_or_default();
            println!("  - [{}] {}{}{}", l.name, l.url, file, mark);
        }
        let mirrors = agent::mirror_urls(&quality.links, &best.url, 3);
        let options = vec![
            "Download best link (aria2c, mirror-split)".to_string(),
            "Download a specific link".to_string(),
            "Copy best link to clipboard".to_string(),
            "Copy best link as aria2c command".to_string(),
            "Back".to_string(),
        ];
        let pick = choose("What now?", &options)?;
        match pick {
            None | Some(4) => return Ok(()),
            Some(0) => {
                let fallbacks = other_urls(&quality.links, &best.url, &mirrors);
                do_download(agent, &best.url, best.filename.as_deref(), best.ranged, page_url, &mirrors, &fallbacks).await;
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
                    let fallbacks = other_urls(&quality.links, &l.url, &[]);
                    do_download(agent, &l.url, l.filename.as_deref(), l.ranged, page_url, &[], &fallbacks).await;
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
                let cmd = if agent::which_aria2() {
                    format!(
                        "aria2c -x 16 --max-connection-per-server 16 --split 32 \
                         --min-split-size 1M -d downloads {}",
                        all.iter()
                            .map(|u| format!("'{u}'"))
                            .collect::<Vec<_>>()
                            .join(" ")
                    )
                } else {
                    format!("curl -L -C - -o downloads/ '{}'", best.url)
                };
                let ok = copy_to_clipboard(&cmd);
                println!(
                    "{}",
                    if ok { "aria2c command copied." } else { "pbcopy failed." }
                );
            }
            _ => {}
        }
    }
}

/// Every other live link of the quality, tried in order if the first fails.
fn other_urls(links: &[agent::Link], best: &str, mirrors: &[String]) -> Vec<String> {
    links
        .iter()
        .map(|l| l.url.clone())
        .filter(|u| u != best && !mirrors.contains(u))
        .collect()
}

async fn do_download(
    agent: &agent::Agent,
    url: &str,
    filename: Option<&str>,
    ranged: bool,
    referer: Option<&str>,
    mirrors: &[String],
    fallbacks: &[String],
) {
    match agent
        .download(url, filename, ranged, referer, "./downloads", mirrors, fallbacks)
        .await
    {
        Ok(path) => println!("\nDownload complete -> {path}"),
        Err(e) => println!("\nDownload failed: {e}"),
    }
}

// ------------------------------------------------------------------ flows
async fn find_movie_flow(agent: &Agent, provider: ProviderFilter) -> dialoguer::Result<()> {
    let query = ask("Movie name or IMDb id (e.g. jailer 2 / tt33318732)")?;
    if query.trim().is_empty() {
        return Ok(());
    }
    println!("\nSearching {}...", provider.label());
    let Ok((candidates, imdb, domain)) =
        agent.find_movie_in(query.trim(), provider.ids()).await
    else {
        println!("\n[!] nothing found. Try the exact title.\n");
        return Ok(());
    };
    if candidates.is_empty() {
        println!(
            "\n[!] no matches on {}. Try the exact title.\n",
            domain.as_deref().unwrap_or("the site")
        );
        return Ok(());
    }
    if let Some(i) = &imdb {
        println!("\nIMDb: {} ({}), {}", i.title, i.year.unwrap_or(0), i.id);
    }
    println!("site: {}", domain.as_deref().unwrap_or("?"));
    let items: Vec<String> = candidates
        .iter()
        .map(|m| {
            let tag = match m.source {
                "ttv" => "[ttv] ",
                _ => "[hdhub] ",
            };
            format!("{:.2}  {}{}", m.score, tag, first(&m.title, 84))
        })
        .collect();
    let pick = choose("Pick a match", &items)?;
    let Some(i) = pick else { return Ok(()) };
    println!("Resolving every quality concurrently (no timers are opened)...");
    resolve_flow(agent, agent.resolve_page(&candidates[i].url, None).await).await
}

async fn page_url_flow(agent: &Agent) -> dialoguer::Result<()> {
    let url = ask("Movie page URL")?;
    let url = url.trim().to_string();
    if url.is_empty() {
        return Ok(());
    }
    // a movie *name* belongs in the search menu, not here
    if !url.starts_with("http") {
        println!(
            "\n[!] \"{url}\" is not a URL — use \"Find a movie / show\" to search by name.\n"
        );
        return Ok(());
    }
    println!("Resolving every quality concurrently...");
    resolve_flow(agent, agent.resolve_page(&url, None).await).await
}

async fn server_link_flow(agent: &Agent) -> dialoguer::Result<()> {
    let url = ask("hubdrive / hubcloud / hubcdn link")?;
    if url.trim().is_empty() {
        return Ok(());
    }
    println!("Resolving...");
    resolve_flow(agent, agent.resolve_server_link(url.trim()).await).await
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

    let Some(script) = find_script("download-netflix.sh") else {
        println!("\n[!] download-netflix.sh not found next to this binary (Netflix support needs the project folder + yt-dlp)\n");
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
        _ => println!(
            "\nNetflix download failed — see the messages above (cookies expire every 20–30 days)."
        ),
    }
    pause();
    Ok(())
}

// ------------------------------------------------------------------- main
/// Provider choice for the search flow.
#[derive(Clone, Copy, PartialEq)]
enum ProviderFilter {
    All,
    HdHub,
    Ttv,
}

impl ProviderFilter {
    fn ids(self) -> Option<&'static [&'static str]> {
        match self {
            ProviderFilter::All => None,
            ProviderFilter::HdHub => Some(&["hdhub"]),
            ProviderFilter::Ttv => Some(&["ttv"]),
        }
    }
    fn label(self) -> &'static str {
        match self {
            ProviderFilter::All => "all providers",
            ProviderFilter::HdHub => "HDHub4u",
            ProviderFilter::Ttv => "TodayTVSeries",
        }
    }
}

async fn status_screen(agent: &Agent) -> dialoguer::Result<()> {
    let domain = agent.find_domain().await;
    let (hd, tt) = agent.catalog_counts().await;
    let solver = std::env::var("HDTUI_FLARESOLVERR").ok().filter(|v| !v.is_empty());
    let aria = agent::which_aria2();
    println!();
    println!("  site domain      : {}", domain.as_deref().unwrap_or("(offline)"));
    println!("  HDHub4u catalog  : {} titles", hd.unwrap_or(0));
    println!("  TodayTVSeries    : {} titles", tt.unwrap_or(0));
    println!("  archive fallback : hblinks.lol");
    println!(
        "  FlareSolverr     : {}",
        match &solver {
            Some(u) => u.clone(),
            None => "off (set HDTUI_FLARESOLVERR to unlock Cloudflare sites)".to_string(),
        }
    );
    println!("  downloader       : {}", if aria { "aria2c (16 conn/server, mirror-split)" } else { "curl (install aria2c for speed)" });
    println!("  output dir       : ./downloads");
    println!("  links expire     : 5-8 h (re-resolve on 403)");
    pause();
    Ok(())
}

#[tokio::main]
async fn main() {
    let agent = Agent::new();
    let solver_on = std::env::var("HDTUI_FLARESOLVERR")
        .map(|v| !v.trim().is_empty())
        .unwrap_or(false);
    println!("hdtui - providers: HDHub4u + TodayTVSeries - FlareSolverr: {}",
        if solver_on { "on" } else { "off" });
    let mut provider = ProviderFilter::All;
    // warm the session while the user reads the menu: live domain, cached
    // catalog, and open TLS to the hosts the resolve chain always hits
    {
        let warm = agent.clone();
        tokio::spawn(async move { warm.warm().await });
    }
    loop {
        println!();
        let options = vec![
            format!("Find a movie / show — searching {}", provider.label()),
            "Change search provider".to_string(),
            "Resolve a movie page URL".to_string(),
            "Resolve a server link (hubdrive / hubcloud / hubcdn)".to_string(),
            "Netflix download".to_string(),
            "Status".to_string(),
            "Quit".to_string(),
        ];
        let pick = match choose("HDHub TUI", &options) {
            Ok(p) => p,
            Err(_) => break, // Esc / Ctrl-C quits
        };
        let run = match pick {
            None => break,
            Some(0) => find_movie_flow(&agent, provider).await,
            Some(1) => {
                let opts = vec![
                    "All providers (HDHub4u + TodayTVSeries)".to_string(),
                    "HDHub4u only".to_string(),
                    "TodayTVSeries only (TV series, direct episode links)".to_string(),
                ];
                if let Ok(Some(i)) = choose("Search in", &opts) {
                    provider = match i {
                        1 => ProviderFilter::HdHub,
                        2 => ProviderFilter::Ttv,
                        _ => ProviderFilter::All,
                    };
                }
                Ok(())
            }
            Some(2) => page_url_flow(&agent).await,
            Some(3) => server_link_flow(&agent).await,
            Some(4) => netflix_flow(),
            Some(5) => status_screen(&agent).await,
            _ => break,
        };
        if run.is_err() {
            println!("\n[!] menu cancelled\n");
        }
    }
}
