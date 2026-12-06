/**
 * Horizon Archive - 24/7 Serverless Telegram Status Bot (Cloudflare Worker)
 * Responds to /chack and /check instantly with live stats from all 14 channels.
 */

const LANG_ORDER = ["en", "es", "de", "fr", "pt", "ja", "ko"];

const FLAGS = {
  en: "🇺🇸",
  es: "🇪🇸",
  de: "🇩🇪",
  fr: "🇫🇷",
  pt: "🇵🇹",
  ja: "🇯🇵",
  ko: "🇰🇷",
};

const YT_NAMES = {
  en: "Horizon Archive",
  es: "Español",
  de: "Deutsch",
  fr: "Français",
  pt: "Português",
  ja: "日本語",
  ko: "한국어",
};

const FB_NAMES = {
  en: "Horizon Archive",
  es: "Español",
  de: "Deutsch",
  fr: "Français",
  pt: "Português",
  ja: "日本語",
  ko: "한국어",
};

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("Horizon Archive Status Worker is Running", { status: 200 });
    }

    try {
      const update = await request.json();
      const message = update.message;
      if (!message || !message.text) {
        return new Response("OK", { status: 200 });
      }

      const text = message.text.trim().toLowerCase();
      const chatId = message.chat.id;

      if (text === "/chack" || text === "/check" || text === "/status" || text === "chack" || text === "check") {
        // Run asynchronously in the background so Telegram doesn't timeout
        // (Cloudflare Worker waitUntil)
        ctx.waitUntil(handleStatusCheck(chatId, env));
      }

      return new Response("OK", { status: 200 });
    } catch (err) {
      return new Response("Error: " + err.message, { status: 200 });
    }
  },
};

async function handleStatusCheck(chatId, env) {
  const botToken = env.TELEGRAM_BOT_TOKEN;
  const sendTelegram = async (msg) => {
    await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chatId, text: msg }),
    });
  };

  try {
    // 1. Fetch YouTube Channels in parallel
    const ytPromises = LANG_ORDER.map(async (lang, idx) => {
      const num = idx + 1;
      const flag = FLAGS[lang];
      const name = YT_NAMES[lang];
      const rfKey = lang === "en" ? "YOUTUBE_REFRESH_TOKEN" : `YOUTUBE_REFRESH_TOKEN_${lang.toUpperCase()}`;
      const refreshToken = env[rfKey];

      if (!refreshToken) {
        return { num, line: `${num}. ${flag} ${name}: 0 Subs | 0 hrs | ⚠️ Token Error` };
      }

      // Refresh Google Access Token
      const tokenRes = await fetch("https://oauth2.googleapis.com/token", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          client_id: env.YOUTUBE_CLIENT_ID,
          client_secret: env.YOUTUBE_CLIENT_SECRET,
          refresh_token: refreshToken,
          grant_type: "refresh_token",
        }),
      }).then((r) => r.json());

      const accessToken = tokenRes.access_token;
      if (!accessToken) {
        return { num, line: `${num}. ${flag} ${name}: 0 Subs | 0 hrs | ⚠️ Token Error` };
      }

      let subs = 0;
      let watchHrs = 0;
      let cpStatus = "✅ No Copyright";

      try {
        // Channel stats & uploads playlist
        const chRes = await fetch("https://www.googleapis.com/youtube/v3/channels?part=statistics,contentDetails&mine=true", {
          headers: { Authorization: `Bearer ${accessToken}` },
        }).then((r) => r.json());

        if (chRes.items && chRes.items.length > 0) {
          subs = parseInt(chRes.items[0].statistics.subscriberCount || "0", 10);
          const uploadsId = chRes.items[0].contentDetails?.relatedPlaylists?.uploads;
          if (uploadsId) {
            const plRes = await fetch(`https://www.googleapis.com/youtube/v3/playlistItems?part=contentDetails&playlistId=${uploadsId}&maxResults=5`, {
              headers: { Authorization: `Bearer ${accessToken}` },
            }).then((r) => r.json());

            const vids = (plRes.items || []).map((it) => it.contentDetails.videoId);
            if (vids.length > 0) {
              const vRes = await fetch(`https://www.googleapis.com/youtube/v3/videos?part=status,contentDetails&id=${vids.join(",")}`, {
                headers: { Authorization: `Bearer ${accessToken}` },
              }).then((r) => r.json());

              for (const v of vRes.items || []) {
                if (v.status?.uploadStatus === "rejected" || v.status?.rejectionReason) {
                  cpStatus = "⚠️ Restricted";
                  break;
                }
              }
            }
          }
        }

        // YouTube Analytics API for Long Video watch time (VIDEO_ON_DEMAND)
        const today = new Date().toISOString().split("T")[0];
        const anUrl = `https://youtubeanalytics.googleapis.com/v2/reports?ids=channel==MINE&startDate=2026-01-01&endDate=${today}&metrics=estimatedMinutesWatched&dimensions=video&sort=-estimatedMinutesWatched&maxResults=200`;
        const anRes = await fetch(anUrl, {
          headers: { Authorization: `Bearer ${accessToken}` },
        }).then((r) => r.json());

        if (anRes.rows && anRes.rows.length > 0) {
          const vidIds = anRes.rows.filter((r) => r[1] > 0).map((r) => r[0]);
          if (vidIds.length > 0) {
            const vRes = await fetch(`https://www.googleapis.com/youtube/v3/videos?part=contentDetails&id=${vidIds.join(",")}`, {
              headers: { Authorization: `Bearer ${accessToken}` },
            }).then((r) => r.json());

            let longMins = 0;
            for (const item of vRes.items || []) {
              const durStr = item.contentDetails?.duration || "";
              const match = durStr.match(/PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?/);
              let durSec = 0;
              if (match) {
                const h = parseInt(match[1] || "0", 10);
                const m = parseInt(match[2] || "0", 10);
                const s = parseInt(match[3] || "0", 10);
                durSec = h * 3600 + m * 60 + s;
              }
              if (durSec > 60) {
                const row = anRes.rows.find((r) => r[0] === item.id);
                if (row) longMins += row[1];
              }
            }
            watchHrs = Math.floor(longMins / 60);
          }
        }
      } catch (e) {
        // Silently preserve 0 hrs fallback if analytics is disabled
      }

      return { num, line: `${num}. ${flag} ${name}: ${subs} Subs | ${watchHrs} hrs | ${cpStatus}` };
    });

    // 2. Fetch Facebook Pages in parallel
    const fbPromises = LANG_ORDER.map(async (lang, idx) => {
      const num = idx + 1;
      const flag = FLAGS[lang];
      const name = FB_NAMES[lang];
      const pidKey = lang === "en" ? "FB_PAGE_ID" : `FB_PAGE_ID_${lang.toUpperCase()}`;
      const ptokKey = lang === "en" ? "FB_PAGE_ACCESS_TOKEN" : `FB_PAGE_ACCESS_TOKEN_${lang.toUpperCase()}`;
      const pageId = env[pidKey];
      const pageToken = env[ptokKey];

      if (!pageId || !pageToken) {
        return { num, line: `${num}. ${flag} ${name}: 0 Followers | ⚠️ Creds Missing` };
      }

      let followers = 0;
      let cpStatus = "✅ No Copyright";

      try {
        // Page followers
        const pageRes = await fetch(`https://graph.facebook.com/v19.0/${pageId}?fields=id,name,followers_count&access_token=${pageToken}`).then((r) => r.json());
        followers = parseInt(pageRes.followers_count || 0, 10);

        // Video status
        const vidRes = await fetch(`https://graph.facebook.com/v19.0/${pageId}/videos?fields=id,status&access_token=${pageToken}&limit=5`).then((r) => r.json());
        for (const v of vidRes.data || []) {
          if (v.status?.copyright_check_status?.matches_found === true) {
            cpStatus = "⚠️ Claim Found";
            break;
          }
        }
      } catch (e) {
        // fallback
      }

      return { num, line: `${num}. ${flag} ${name}: ${followers} Followers | ${cpStatus}` };
    });

    const [ytResults, fbResults] = await Promise.all([
      Promise.all(ytPromises),
      Promise.all(fbPromises),
    ]);

    ytResults.sort((a, b) => a.num - b.num);
    fbResults.sort((a, b) => a.num - b.num);

    const report =
      "📊 HORIZON ARCHIVE — LIVE STATUS\n\n" +
      "🎬 YOUTUBE (7 CHANNELS)\n" +
      ytResults.map((r) => r.line).join("\n") +
      "\n\n" +
      "📘 FACEBOOK (7 PAGES)\n" +
      fbResults.map((r) => r.line).join("\n");

    await sendTelegram(report);
  } catch (err) {
    await sendTelegram("⚠️ Error fetching live status: " + err.message);
  }
}
