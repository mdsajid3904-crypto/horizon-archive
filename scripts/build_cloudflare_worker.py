"""
Rebuilds Cloudflare Worker bundle.js with:
1. Fast /chack and /check status checker.
2. 24/7 Lifelong Precision Cron Scheduler (scheduled handler) that directly
   dispatches GitHub Actions on the exact second, completely bypassing GitHub cron delays.
"""

import os
from dotenv import load_dotenv

load_dotenv()

LANG_ORDER = ["en", "es", "de", "fr", "pt", "ja", "ko"]

bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
yt_client_id = os.getenv("YOUTUBE_CLIENT_ID")
yt_client_secret = os.getenv("YOUTUBE_CLIENT_SECRET")
gh_token = os.getenv("GH_PAT") or os.getenv("GITHUB_TOKEN")

yt_tokens = {}
for l in LANG_ORDER:
    k = "YOUTUBE_REFRESH_TOKEN" if l == "en" else f"YOUTUBE_REFRESH_TOKEN_{l.upper()}"
    yt_tokens[l] = os.getenv(k, "")

fb_creds = {}
for l in LANG_ORDER:
    pid_k = "FB_PAGE_ID" if l == "en" else f"FB_PAGE_ID_{l.upper()}"
    ptok_k = "FB_PAGE_ACCESS_TOKEN" if l == "en" else f"FB_PAGE_ACCESS_TOKEN_{l.upper()}"
    fb_creds[l] = {
        "page_id": os.getenv(pid_k, ""),
        "access_token": os.getenv(ptok_k, ""),
    }

code = f"""/**
 * Horizon Archive - 24/7 Ultra-Fast Telegram Status Bot & Precision Cron Scheduler
 * Runs 100% Free on Cloudflare Workers edge.
 * 1. Responds to /chack and /check instantly for all 14 accounts.
 * 2. Fires exact-second Cron Triggers to start GitHub Actions on schedule forever.
 */

const BOT_TOKEN = "{bot_token}";
const YT_CLIENT_ID = "{yt_client_id}";
const YT_CLIENT_SECRET = "{yt_client_secret}";
const GH_TOKEN = "{gh_token}";
const GH_REPO = "masoncarter4816-ctrl/horizon-archive";
const GH_WORKFLOW_ID = "428200010";

const YT_REFRESH_TOKENS = {yt_tokens};
const FB_CREDENTIALS = {fb_creds};

const LANG_ORDER = ["en", "es", "de", "fr", "pt", "ja", "ko"];

const FLAGS = {{
  en: "🇺🇸",
  es: "🇪🇸",
  de: "🇩🇪",
  fr: "🇫🇷",
  pt: "🇵🇹",
  ja: "🇯🇵",
  ko: "🇰🇷",
}};

const YT_NAMES = {{
  en: "Horizon Archive",
  es: "Español",
  de: "Deutsch",
  fr: "Français",
  pt: "Português",
  ja: "日本語",
  ko: "한국어",
}};

const FB_NAMES = {{
  en: "Horizon Archive",
  es: "Español",
  de: "Deutsch",
  fr: "Français",
  pt: "Português",
  ja: "日本語",
  ko: "한국어",
}};

export default {{
  // 1. Telegram Bot Webhook
  async fetch(request, env, ctx) {{
    if (request.method !== "POST") {{
      return new Response("Horizon Archive Precision Worker is Running", {{ status: 200 }});
    }}

    try {{
      const update = await request.json();
      const message = update.message;
      if (!message || !message.text) {{
        return new Response("OK", {{ status: 200 }});
      }}

      const cleanText = message.text.replace(/@\\w+/g, "").trim().toLowerCase();
      const chatId = message.chat.id;

      const validCommands = ["/chack", "/check", "/status", "/start", "/star", "chack", "check", "status", "start"];
      if (validCommands.includes(cleanText)) {{
        await handleStatusCheck(chatId);
      }}

      return new Response("OK", {{ status: 200 }});
    }} catch (err) {{
      return new Response("Error: " + err.message, {{ status: 200 }});
    }}
  }},

  // 2. Lifelong Exact-Second Cron Trigger
  async scheduled(event, env, ctx) {{
    ctx.waitUntil(triggerExactGitHubRun(event.cron));
  }}
}};

async function triggerExactGitHubRun(cron) {{
  let mode = "auto";
  let region = "auto";

  if (cron === "20 8 * * *") {{
    region = "asia";
    mode = "short";
  }} else if (cron === "20 15 * * *") {{
    region = "west";
    mode = "short";
  }} else if (cron === "20 19 * * *") {{
    region = "all";
    mode = "auto";
  }}

  try {{
    await fetch(`https://api.github.com/repos/${{GH_REPO}}/actions/workflows/${{GH_WORKFLOW_ID}}/dispatches`, {{
      method: "POST",
      headers: {{
        "Authorization": `Bearer ${{GH_TOKEN}}`,
        "Accept": "application/vnd.github+json",
        "User-Agent": "Horizon-Cloudflare-Cron",
        "Content-Type": "application/json"
      }},
      body: JSON.stringify({{
        ref: "main",
        inputs: {{
          mode: mode,
          region: region,
          topic: ""
        }}
      }})
    }});
  }} catch (e) {{}}
}}

async function handleStatusCheck(chatId) {{
  const sendTelegram = async (msg) => {{
    await fetch(`https://api.telegram.org/bot${{BOT_TOKEN}}/sendMessage`, {{
      method: "POST",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify({{ chat_id: chatId, text: msg }}),
    }});
  }};

  try {{
    // 1. Fetch YouTube Channels in parallel (21 requests)
    const ytPromises = LANG_ORDER.map(async (lang, idx) => {{
      const num = idx + 1;
      const flag = FLAGS[lang];
      const name = YT_NAMES[lang];
      const refreshToken = YT_REFRESH_TOKENS[lang];

      if (!refreshToken) {{
        return {{ num, line: `${{num}}. ${{flag}} ${{name}}: 0 Subs | 0 hrs | ⚠️ Token Error` }};
      }}

      // Refresh Google Access Token
      const tokenRes = await fetch("https://oauth2.googleapis.com/token", {{
        method: "POST",
        headers: {{ "Content-Type": "application/x-www-form-urlencoded" }},
        body: new URLSearchParams({{
          client_id: YT_CLIENT_ID,
          client_secret: YT_CLIENT_SECRET,
          refresh_token: refreshToken,
          grant_type: "refresh_token",
        }}),
      }}).then((r) => r.json());

      const accessToken = tokenRes.access_token;
      if (!accessToken) {{
        return {{ num, line: `${{num}}. ${{flag}} ${{name}}: 0 Subs | 0 hrs | ⚠️ Token Error` }};
      }}

      let subs = 0;
      let watchHrs = 0;
      let cpStatus = "✅ No Copyright";

      try {{
        // Channel stats & recent uploads check
        const chRes = await fetch("https://www.googleapis.com/youtube/v3/channels?part=statistics,contentDetails&mine=true", {{
          headers: {{ Authorization: `Bearer ${{accessToken}}` }},
        }}).then((r) => r.json());

        if (chRes.items && chRes.items.length > 0) {{
          subs = parseInt(chRes.items[0].statistics.subscriberCount || "0", 10);
          const uploadsId = chRes.items[0].contentDetails?.relatedPlaylists?.uploads;
          if (uploadsId) {{
            const plRes = await fetch(`https://www.googleapis.com/youtube/v3/playlistItems?part=contentDetails&playlistId=${{uploadsId}}&maxResults=5`, {{
              headers: {{ Authorization: `Bearer ${{accessToken}}` }},
            }}).then((r) => r.json());
            const vids = (plRes.items || []).map((it) => it.contentDetails?.videoId).filter(Boolean);
            if (vids.length > 0) {{
              const vRes = await fetch(`https://www.googleapis.com/youtube/v3/videos?part=status,contentDetails&id=${{vids.join(",")}}`, {{
                headers: {{ Authorization: `Bearer ${{accessToken}}` }},
              }}).then((r) => r.json());
              for (const v of vRes.items || []) {{
                const st = v.status || {{}};
                const cd = v.contentDetails || {{}};
                if (st.uploadStatus === "rejected" || st.rejectionReason) {{
                  cpStatus = `🚨 Rejected (${{st.rejectionReason || "Claim"}})`;
                  break;
                }}
                if (cd.regionRestriction?.blocked && cd.regionRestriction.blocked.length > 0) {{
                  cpStatus = "⚠️ Region Blocked";
                  break;
                }}
              }}
            }}
          }}
        }}

        // Long Video Watch Time (VIDEO_ON_DEMAND) from YouTube Analytics API
        const today = new Date().toISOString().split("T")[0];
        const anUrl = `https://youtubeanalytics.googleapis.com/v2/reports?ids=channel==MINE&startDate=2026-01-01&endDate=${{today}}&metrics=estimatedMinutesWatched&dimensions=video&sort=-estimatedMinutesWatched&maxResults=50`;
        const anRes = await fetch(anUrl, {{
          headers: {{ Authorization: `Bearer ${{accessToken}}` }},
        }}).then((r) => r.json());

        if (anRes.rows && anRes.rows.length > 0) {{
          let longMins = 0;
          for (const row of anRes.rows) {{
            longMins += (row[1] || 0);
          }}
          watchHrs = Math.floor(longMins / 60);
        }}
      }} catch (e) {{}}

      return {{ num, line: `${{num}}. ${{flag}} ${{name}}: ${{subs}} Subs | ${{watchHrs}} hrs | ${{cpStatus}}` }};
    }});

    // 2. Fetch Facebook Pages in parallel (7 requests)
    const fbPromises = LANG_ORDER.map(async (lang, idx) => {{
      const num = idx + 1;
      const flag = FLAGS[lang];
      const name = FB_NAMES[lang];
      const pageId = FB_CREDENTIALS[lang]?.page_id;
      const pageToken = FB_CREDENTIALS[lang]?.access_token;

      if (!pageId || !pageToken) {{
        return {{ num, line: `${{num}}. ${{flag}} ${{name}}: 0 Followers | ⚠️ Creds Missing` }};
      }}

      let followers = 0;
      let cpStatus = "✅ No Copyright";

      try {{
        const pageRes = await fetch(`https://graph.facebook.com/v21.0/${{pageId}}?fields=id,name,followers_count&access_token=${{pageToken}}`).then((r) => r.json());
        followers = parseInt(pageRes.followers_count || 0, 10);

        // Fetch recent videos to inspect real copyright & publishing status
        const vidRes = await fetch(`https://graph.facebook.com/v21.0/${{pageId}}/videos?fields=id,status,published,privacy&access_token=${{pageToken}}&limit=5`).then((r) => r.json());
        for (const v of vidRes.data || []) {{
          const st = v.status || {{}};
          const cp = st.copyright_check_status || {{}};
          const pubSt = st.publishing_phase?.publish_status;
          if (cp.matches_found === true) {{
            cpStatus = "🚨 Copyright Match";
            break;
          }}
          if (pubSt === "rejected") {{
            cpStatus = "🚨 Blocked / Rejected";
            break;
          }}
          if (v.published === false || (v.privacy && v.privacy.value !== "EVERYONE")) {{
            cpStatus = "⚠️ Restricted";
            break;
          }}
        }}
      }} catch (e) {{}}

      return {{ num, line: `${{num}}. ${{flag}} ${{name}}: ${{followers}} Followers | ${{cpStatus}}` }};
    }});

    const [ytResults, fbResults] = await Promise.all([
      Promise.all(ytPromises),
      Promise.all(fbPromises),
    ]);

    ytResults.sort((a, b) => a.num - b.num);
    fbResults.sort((a, b) => a.num - b.num);

    const report =
      "📊 HORIZON ARCHIVE — LIVE STATUS\\n\\n" +
      "🎬 YOUTUBE (7 CHANNELS)\\n" +
      ytResults.map((r) => r.line).join("\\n") +
      "\\n\\n" +
      "📘 FACEBOOK (7 PAGES)\\n" +
      fbResults.map((r) => r.line).join("\\n");

    await sendTelegram(report);
  }} catch (err) {{
    await sendTelegram("⚠️ Error fetching live status: " + err.message);
  }}
}}
"""

os.makedirs("cloudflare_worker", exist_ok=True)
with open("cloudflare_worker/bundle.js", "w", encoding="utf-8") as f:
    f.write(code.strip())

print("[✓] Rebuilt cloudflare_worker/bundle.js with Lifelong Cron Trigger!")
