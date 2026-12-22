"""Learn from the user's own YouTube videos: where viewers left.

YouTube Analytics gives, for each published video, the share of viewers still watching at each 1% of the video
(dimension elapsedVideoTimeRatio, metric audienceWatchRatio). From that the brain learns lessons such as
"in this channel's videos many viewers leave after 8 s of intro" and the editor shows them before the next export.

Signing in is in youtube_auth.py (Google's sign-in for desktop apps). It needs a Google OAuth client for MrCaptions
(a free Google Cloud project with the YouTube Analytics API and YouTube Data API turned on). Until the build has one,
this part stays off: `lessons_from_curve` still works on any curve, so it is fully tested without an account.
"""
import json
import urllib.parse
import urllib.request

API = "https://youtubeanalytics.googleapis.com/v2/reports"
STEEP = 0.04      # a drop of 4 points of the audience within 2% of the video is "people left here"


def lessons_from_curve(duration, curve, video_id=""):
    """curve: [(ratio 0..1, watch_ratio 0..1+), ...] sorted by ratio. Returns lessons for BrainStore.add_lesson:
        intro_max  - seconds before the first big early drop (or 10 s when the start holds well)
        drop_at    - other steep drops (seconds, with how many left)"""
    pts = sorted((float(r), float(w)) for r, w in curve or [] if r is not None and w is not None)
    if duration <= 0 or len(pts) < 5:
        return []
    out = []
    start = pts[0][1] or 1.0
    # intro: where the curve has lost most of what it loses in the first 30% (the classic early cliff)
    early = [(r, w) for r, w in pts if r <= 0.3]
    if early:
        total_drop = start - early[-1][1]
        if total_drop > 0.05:
            for r, w in early:
                if start - w >= total_drop * 0.6:
                    out.append({"rule": "intro_max", "value": round(max(2.0, r * duration), 1),
                                "drop": round(start - w, 3), "source": "youtube", "video": video_id})
                    break
    for (r0, w0), (r1, w1) in zip(pts, pts[1:]):
        if r0 <= 0.3:
            continue
        if r1 - r0 <= 0.025 and w0 - w1 >= STEEP:
            t = r0 * duration
            out.append({"rule": "drop_at", "t": round(t, 1), "drop": round(w0 - w1, 3), "source": "youtube",
                        "video": video_id, "why": "Last time %d%% of viewers left here" % round((w0 - w1) * 100)})
    return out


def fetch_curve(access_token, video_id, start="2020-01-01", end=None, timeout=20, opener=urllib.request.urlopen):
    """Audience retention of one video, as [(ratio, watch_ratio)]. Needs a signed-in token with the
    yt-analytics.readonly scope."""
    import datetime
    end = end or datetime.date.today().isoformat()
    q = urllib.parse.urlencode({"ids": "channel==MINE", "startDate": start, "endDate": end,
                                "metrics": "audienceWatchRatio", "dimensions": "elapsedVideoTimeRatio",
                                "filters": "video==%s" % video_id})
    req = urllib.request.Request(API + "?" + q, headers={"Authorization": "Bearer " + access_token})
    with opener(req, timeout=timeout) as r:
        d = json.load(r)
    return [(row[0], row[1]) for row in d.get("rows") or []]


def enabled(settings):
    """Learning from the channel is on: the switch is on, this build can sign in, and the user did."""
    from . import youtube_auth as A
    s = settings or {}
    return bool(s.get("brain_youtube", False) and A.available(s) and A.signed_in())
