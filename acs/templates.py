"""Caption style templates (CapCut-like). Every template is a plain dict, so users can add their own
in user_templates.json next to the app (same keys).

Keys:
  font      Latin font family          size   text height as a fraction of the short video side
  bold, italic, upper                  color  text colour  hi  highlight colour (word / karaoke modes)
  outline   outline colour  ow outline width (fraction of font size, 0 = none)
  shadow    shadow colour   sd shadow distance (fraction of size)  sa shadow alpha 0..1
  glow      glow colour     gw glow width (fraction of size)
  box       box colour      ba box opacity 0..1  (background box behind the line)
  fill_alpha 0..1 text fill opacity (0 = outline only, "monoline")
  mode      line | word (highlight the spoken word) | karaoke (fill as spoken) | single (one word at a time)
            | reveal (words appear one by one)
  anim      none | pop | bounce | fade | slide | zoom | slam | flicker | reveal_up | jitter | wave
            (how the whole caption comes in; jitter and wave keep moving)
  word_in   none | pop | rise | drop | fade | spin | stretch | slam | slide | flip | glitch
            each word comes in with its own motion when it is spoken (words not spoken yet are hidden)
  word_loop none | wave | float   words keep moving gently while the caption is on screen
  anim_out  none | fade | drop | rise | shrink   how the caption leaves (when there is a gap before the next one)
  hi_scale  scale of the spoken word (word mode)
  pos       bottom | middle | top
  font_ar / font_hi  optional Urdu-Arabic / Devanagari font for this template
  kw_color  colour of the key words (marked with "Highlight key words")
  hi_box    word mode: a rounded pill in this colour behind the spoken word (hi = the word's colour on it)
  hi_anim   instant | smooth | pop | scale | underline | box | glide (the pill slides from word to word)
  skew      lean the letters (-0.16 = a bold italic look for fonts without italics, like Anton)
"""
import json
import os

from .paths import ROOT

CATEGORIES = ["Mine", "Animated", "2026 Trends", "Trending", "With Sound", "Cinematic", "Documentary", "Gaming", "Meme",
              "NEW", "Hits", "Viral", "Podcast", "Classic", "Word", "Glow", "Lyrics", "Basic", "Aesthetic",
              "Monoline", "Urdu/Hindi", "Recently Used"]

DEFAULT = dict(font="Noto Sans", size=0.065, bold=True, italic=False, upper=False, color="#FFFFFF",
               hi="#FFE600", outline="#000000", ow=0.10, shadow=None, sd=0.0, sa=0.6, glow=None, gw=0.0,
               box=None, ba=0.75, fill_alpha=1.0, mode="line", anim="none", hi_scale=1.0, hi_anim="instant",
               word_highlight=True, pos="bottom", font_ar=None, font_hi=None, sample=None, kw_color=None,
               hi_box=None, skew=0.0, emoji=False, emoji_pos="after", emoji_anim="pop", emoji_exit="fade",
               emoji_loop="none", emoji_size=1.0, emoji_rot=0.0, emoji_opacity=1.0, emoji_spacing=0.25,
               emoji_anim_dur=0.28, emoji_anim_speed=1.0, emoji_anim_delay=0.0, emoji_anim_intensity=1.0,
               emoji_anim_ease="ease_out", emoji_anim_loop=True, emoji_x=0.5, emoji_y=0.5,
               letter_spacing=0.0, word_spacing=1.0, line_spacing=0.08, max_words_line=0, max_lines=0,
               cap_width=0.88, sfx=None, word_in="none", word_loop="none", anim_out="none")

_T = []


def T(tid, name, cats, **kw):
    d = dict(DEFAULT)
    d.update(kw)
    d.update(id=tid, name=name, cats=list(cats))
    _T.append(d)


# ---------------- Classic ----------------
T("classic_white", "Classic White", ["Classic", "Hits"])
T("classic_yellow", "Classic Yellow", ["Classic"], color="#FFE600")
T("classic_shadow", "Soft Shadow", ["Classic"], ow=0.0, shadow="#000000", sd=0.06, sa=0.8)
T("classic_impact", "Impact", ["Classic", "Hits", "With Sound"], font="Anton", upper=True, ow=0.12, size=0.075, sfx="impact")
T("classic_cinema", "Cinema", ["Classic"], font="Noto Sans", bold=False, ow=0.05, shadow="#000000", sd=0.04,
  size=0.055)
T("classic_serif", "Serif Story", ["Classic", "Aesthetic", "Documentary"], font="Playfair Display", ow=0.06, size=0.065)
T("classic_box", "Black Box", ["Classic", "Basic"], box="#000000", ba=0.85, ow=0.0)
T("classic_glass", "Glass Box", ["Classic", "NEW"], box="#000000", ba=0.45, ow=0.0, font="Poppins")
T("classic_news", "News Red", ["Classic"], box="#D7141A", ba=1.0, ow=0.0, font="Oswald", upper=True)
T("classic_subtitle", "Subtitle Yellow", ["Classic", "Basic"], color="#FFE600", bold=False, ow=0.07,
  size=0.055)

# ---------------- Word (spoken word highlighted) ----------------
T("word_hormozi", "Bold Highlight", ["Word", "Trending", "Hits", "With Sound"], font="Montserrat", upper=True, sfx="pop",
  hi="#4CFF4C", mode="word", anim="pop", hi_scale=1.12, ow=0.14, size=0.075)
T("word_beast", "Beast Bounce", ["Word", "Trending", "Hits"], font="Luckiest Guy", upper=True,
  hi="#FFE600", mode="word", anim="bounce", hi_scale=1.18, ow=0.16, size=0.08,
  shadow="#000000", sd=0.06, sa=0.9)
T("word_yellow", "Yellow Word", ["Word", "Trending"], font="Poppins", hi="#FFE600", mode="word",
  anim="pop", hi_scale=1.1)
T("word_green", "Green Word", ["Word"], font="Poppins", hi="#2EF07A", mode="word", anim="pop")
T("word_red", "Red Word", ["Word", "NEW"], font="Anton", upper=True, hi="#FF3B3B", mode="word",
  anim="zoom", hi_scale=1.15, size=0.075)
T("word_cyan", "Cyan Word", ["Word"], font="Montserrat", hi="#00E5FF", mode="word", anim="slide")
T("word_pink", "Pink Word", ["Word", "Aesthetic"], font="Poppins", hi="#FF4FD8", mode="word", anim="pop",
  hi_scale=1.1)
T("word_single", "One Word Pop", ["Word", "Trending", "NEW"], font="Anton", upper=True, mode="single",
  anim="pop", size=0.10, ow=0.12, pos="middle")
T("word_single_yellow", "One Word Yellow", ["Word", "Hits"], font="Bangers", upper=True, mode="single",
  anim="bounce", size=0.11, color="#FFE600", ow=0.12, pos="middle")
T("word_reveal", "Typewriter", ["Word", "NEW", "With Sound"], font="Roboto Mono", mode="reveal", anim="none", ow=0.08,
  bold=True, sfx="typing")
T("word_reveal_box", "Typewriter Box", ["Word", "Basic"], font="Roboto Mono", mode="reveal", box="#000000",
  ba=0.8, ow=0.0)
T("word_scale", "Big Spoken Word", ["Word", "Trending"], font="Montserrat", upper=True, hi="#FFFFFF",
  color="#BBBBBB", mode="word", anim="pop", hi_scale=1.3, ow=0.12)
T("word_purple_box", "Purple Box Word", ["Word", "NEW"], font="Poppins", hi="#C77DFF", box="#000000",
  ba=0.6, ow=0.0, mode="word", anim="pop")
T("word_comic", "Comic Word", ["Word", "Hits"], font="Bangers", upper=True, hi="#FF8A00", mode="word",
  anim="bounce", size=0.085, ow=0.14, hi_scale=1.15)

# ---------------- Trending Caption FX Pack (10 Viral Styles) ----------------
FXP = ["Trending", "Viral", "NEW", "Hits", "Word"]
T("fx_jitter", "Jitter", FXP, font="Roboto Mono", bold=True, size=0.078, color="#FFFFFF", hi="#FFFFFF",
  box="#D80B18", ba=0.96, glow="#FF1E2D", gw=0.35, ow=0.0, shadow="#000000", sd=0.04, sa=0.6,
  mode="word", anim="jitter", hi_scale=1.10, sample="Jitter")
T("fx_superb", "Superb", FXP + ["Glow"], font="Montserrat", bold=True, upper=True, size=0.084,
  color="#C4B5FD", hi="#FFFFFF", glow="#7C3AED", gw=0.42, outline="#4C1D95", ow=0.07,
  shadow="#000000", sd=0.05, sa=0.7, mode="word", anim="pop", hi_scale=1.12, sample="SUPERB")
T("fx_big_b", "Big B", FXP + ["Glow"], font="Montserrat", bold=True, upper=True, size=0.092,
  color="#F5D0FE", hi="#FFFFFF", glow="#C026D3", gw=0.32, outline="#1F1625", ow=0.11,
  shadow="#000000", sd=0.06, sa=0.75, mode="word", anim="zoom", hi_scale=1.14, sample="BIG B")
T("fx_bouncy", "Bouncy", FXP + ["Glow"], font="Montserrat", bold=True, skew=-0.16, upper=True,
  size=0.084, color="#D9F99D", hi="#A3E635", glow="#65A30D", gw=0.38, outline="#1A2E05", ow=0.04,
  shadow="#000000", sd=0.05, sa=0.7, mode="word", anim="bounce", hi_scale=1.14, sample="BOUNCY")
T("fx_sliding", "Sliding", FXP + ["Glow"], font="Poppins", bold=True, size=0.078,
  color="#EAB308", hi="#FEF08A", glow="#CA8A04", gw=0.34, outline="#000000", ow=0.06,
  shadow="#000000", sd=0.05, sa=0.7, mode="word", anim="slide", hi_scale=1.08, sample="Sliding Caption")
T("fx_marketing", "Marketing", FXP + ["Cinematic", "Aesthetic", "Glow"], font="Playfair Display", bold=True,
  italic=True, size=0.082, color="#38BDF8", hi="#E0F2FE", glow="#0284C7", gw=0.38, outline="#082F49", ow=0.04,
  shadow="#000000", sd=0.04, sa=0.65, mode="word", anim="fade", hi_scale=1.08, sample="Marketing")
T("fx_candy_wave", "Candy Wave", FXP + ["Glow"], font="Anton", bold=True, size=0.088,
  color="#F5D0FE", hi="#F472B6", glow="#D946EF", gw=0.48, outline="#701A75", ow=0.06,
  shadow="#000000", sd=0.05, sa=0.7, mode="word", anim="wave", hi_scale=1.10, sample="Candy Wave")
T("fx_death", "Death", FXP + ["Gaming", "Glow"], font="Permanent Marker", bold=True, upper=True, size=0.088,
  color="#EF4444", hi="#FF1E1E", glow="#991B1B", gw=0.45, outline="#1A0000", ow=0.10,
  shadow="#000000", sd=0.06, sa=0.8, mode="word", anim="jitter", hi_scale=1.10, sample="DEATH")
T("fx_hook_caption", "Hook Caption", FXP + ["Glow"], font="Montserrat", bold=True, skew=-0.16,
  size=0.086, color="#4ADE80", hi="#FFFFFF", glow="#22C55E", gw=0.44, outline="#052E16", ow=0.04,
  shadow="#000000", sd=0.05, sa=0.75, mode="word", anim="pop", hi_scale=1.14, sample="Hook Caption")
T("fx_reveal_up", "Reveal Up", FXP + ["Glow"], font="Poppins", bold=True, size=0.080,
  color="#FB923C", hi="#FFEDD5", glow="#EA580C", gw=0.36, outline="#431407", ow=0.06,
  shadow="#000000", sd=0.05, sa=0.7, mode="word", anim="reveal_up", hi_scale=1.10, sample="Reveal Up")

# ---------------- Emoji (a fitting emoji after the words that have one, key words coloured) ----------------
T("emoji_pop", "Emoji Pop", ["Trending", "NEW", "Hits", "Viral"], font="Montserrat", upper=True, mode="word",
  hi="#FFE600", kw_color="#3BFF5E", anim="pop", hi_scale=1.08, ow=0.14, shadow="#000000", sd=0.06, sa=0.5,
  size=0.075, emoji=True, sample="Make money 💰 fast")
T("emoji_bubble", "Emoji Bubble", ["NEW", "Viral", "Podcast"], font="Poppins", mode="word", hi="#FFFFFF",
  hi_box="#FF4FA3", kw_color="#FFD84D", ow=0.0, shadow="#000000", sd=0.04, sa=0.7, size=0.065, anim="bounce",
  emoji=True, sample="I love ❤️ this")

# ---------------- Podcast / Shorts (the looks of viral podcast and talking-head shorts) ----------------
P = ["Podcast"]
T("pod_bold_pop", "Bold Pop", P + ["Trending", "NEW"], font="Montserrat", upper=True, mode="word", hi="#FFE600",
  kw_color="#3BFF5E", anim="pop", hi_scale=1.08, ow=0.15, shadow="#000000", sd=0.07, sa=0.55, size=0.075)
T("pod_violet_pill", "Violet Pill", P + ["Word", "NEW"], font="Poppins", mode="word", hi="#FFFFFF",
  hi_box="#7B5CFF", kw_color="#FFD84D", ow=0.0, shadow="#000000", sd=0.04, sa=0.7, size=0.06)
T("pod_yellow_pill", "Yellow Pill", P + ["Word", "Hits"], font="Montserrat", upper=True, mode="word",
  hi="#000000", hi_box="#FFD400", kw_color="#FFD400", ow=0.12, size=0.065, anim="pop")
T("pod_news", "News Small", P + ["Basic"], font="Noto Sans", bold=False, ow=0.0, shadow="#000000", sd=0.05,
  sa=0.95, size=0.045, kw_color="#2ECC71")
T("pod_viral_italic", "Viral Italic", P + ["Trending", "Hits"], font="Anton", upper=True, skew=-0.16,
  kw_color="#FFE14D", ow=0.11, shadow="#000000", sd=0.06, sa=0.5, size=0.09, anim="pop")
T("pod_react_red", "Red Keyword", P + ["Trending"], font="Montserrat", upper=True, kw_color="#FF3B30",
  ow=0.15, shadow="#000000", sd=0.07, sa=0.6, size=0.072, anim="pop")
T("pod_ember", "Ember Word", P + ["Aesthetic"], font="Poppins", mode="word", hi="#FF8A1F", hi_scale=1.35,
  ow=0.0, shadow="#000000", sd=0.05, sa=0.75, size=0.06, anim="pop")
T("pod_dark_pill", "Dark Pill", P + ["Word"], font="Poppins", mode="word", hi="#FFFFFF", hi_box="#111111",
  ow=0.0, shadow="#000000", sd=0.04, sa=0.6, size=0.055)
T("pod_lime_chip", "Lime Chip", P + ["Word", "NEW"], font="Poppins", color="#111111", box="#FFFFFF", ba=0.97,
  ow=0.0, mode="word", hi="#111111", hi_box="#B6FF3B", size=0.058, anim="pop")
T("pod_gold_caps", "Gold Caps", P + ["Hits"], font="Anton", upper=True, kw_color="#FFC83D", glow="#B8860B",
  gw=0.18, ow=0.1, size=0.08, anim="zoom")
T("pod_indigo_word", "Indigo Glow Word", P + ["Glow"], font="Montserrat", upper=True, mode="single",
  color="#FFFFFF", kw_color="#D6D6FF", glow="#5B5BFF", gw=0.35, ow=0.04, outline="#3D3DFF", size=0.085, pos="middle", anim="pop")
T("pod_midnight", "Midnight Blue", P + ["Glow"], font="Playfair Display", italic=True, mode="word", hi="#9CC2FF", kw_color="#FFE9A6",
  glow="#2E6BFF", gw=0.25, ow=0.03, outline="#1B3F99", size=0.065, anim="fade")
T("pod_sky_pill", "Sky Pill", P + ["Basic"], font="Baloo 2", color="#0B3D91", kw_color="#FF6A00", box="#FFFFFF", ba=0.97, ow=0.0,
  size=0.065, anim="bounce")
T("pod_pastel_type", "Pastel Type", P + ["Aesthetic"], font="Poppins", mode="reveal", color="#2A4D8F", kw_color="#7B5CFF",
  box="#DCEBFF", ba=0.92, ow=0.0, size=0.058)
T("pod_amber_one", "Amber One Word", P + ["Word"], font="Bebas Neue", upper=True, mode="single",
  color="#FFB020", ow=0.08, shadow="#000000", sd=0.06, sa=0.6, size=0.11, pos="middle", anim="zoom")
T("pod_neon_talk", "Neon Talk", P + ["Glow", "Trending"], font="Anton", upper=True, mode="single",
  color="#FFFFFF", kw_color="#C8FFF2", glow="#00FFC8", gw=0.4, ow=0.04, outline="#00C79A", size=0.1, pos="middle", anim="bounce")
T("pod_two_tier", "Two Tier", P + ["NEW"], font="Montserrat", mode="word", hi="#FFFFFF", color="#D9D9D9",
  hi_scale=1.25, kw_color="#00E5FF", ow=0.1, size=0.065, anim="pop")

# ---------------- Glow ----------------
T("glow_pink", "Neon Pink", ["Glow", "Trending"], color="#FFFFFF", glow="#FF2FB9", gw=0.35, ow=0.04,
  outline="#FF2FB9", font="Montserrat", anim="fade")
T("glow_blue", "Neon Blue", ["Glow", "Hits"], color="#E8FBFF", glow="#00B7FF", gw=0.35, ow=0.04,
  outline="#00B7FF", font="Montserrat", anim="fade")
T("glow_green", "Neon Green", ["Glow"], color="#EFFFF0", glow="#22FF66", gw=0.35, ow=0.04, outline="#22FF66",
  font="Poppins")
T("glow_yellow", "Neon Yellow", ["Glow"], color="#FFFDE8", glow="#FFD400", gw=0.35, ow=0.04,
  outline="#FFD400", font="Poppins")
T("glow_purple", "Neon Purple", ["Glow", "NEW"], color="#F6EDFF", glow="#9D4DFF", gw=0.4, ow=0.04,
  outline="#9D4DFF", font="Teko", size=0.085, upper=True)
T("glow_fire", "Fire Glow", ["Glow", "Trending"], color="#FFF3C4", glow="#FF5A00", gw=0.4, ow=0.05,
  outline="#C02800", font="Anton", upper=True, anim="zoom")
T("glow_ice", "Ice Glow", ["Glow", "Aesthetic"], color="#FFFFFF", glow="#9FE7FF", gw=0.3, ow=0.0,
  font="Playfair Display", italic=True)
T("glow_gold", "Gold Glow", ["Glow", "Hits"], color="#FFE9A6", glow="#E0A100", gw=0.3, ow=0.05,
  outline="#7A5200", font="Playfair Display")
T("glow_red", "Red Alert", ["Glow"], color="#FFFFFF", glow="#FF1E1E", gw=0.35, ow=0.04, outline="#FF1E1E",
  font="Oswald", upper=True, anim="pop")
T("glow_word", "Neon Word", ["Glow", "Word", "Trending"], color="#FFFFFF", hi="#00FFF0", glow="#00A8FF",
  gw=0.3, ow=0.04, outline="#0077FF", font="Montserrat", mode="word", anim="pop", hi_scale=1.12)

# ---------------- Lyrics (karaoke) ----------------
T("lyric_fill_blue", "Karaoke Blue", ["Lyrics", "Trending"], mode="karaoke", hi="#33B5FF", font="Poppins",
  anim="fade")
T("lyric_fill_pink", "Karaoke Pink", ["Lyrics"], mode="karaoke", hi="#FF5BC8", font="Poppins", anim="fade")
T("lyric_fill_gold", "Karaoke Gold", ["Lyrics", "Hits"], mode="karaoke", hi="#FFC400", font="Montserrat")
T("lyric_lobster", "Lobster Song", ["Lyrics", "Aesthetic"], font="Lobster", bold=False, ow=0.06,
  shadow="#000000", sd=0.05, anim="fade", size=0.075)
T("lyric_pacifico", "Pacifico Song", ["Lyrics", "Aesthetic"], font="Pacifico", bold=False, ow=0.05,
  color="#FFF4E0", anim="fade", size=0.07)
T("lyric_soft", "Soft Lyric", ["Lyrics"], font="Playfair Display", italic=True, ow=0.0, shadow="#000000",
  sd=0.04, sa=0.7, anim="fade")
T("lyric_word_glow", "Glow Karaoke", ["Lyrics", "Glow", "NEW"], mode="karaoke", hi="#FF7AF2", glow="#B000FF",
  gw=0.25, ow=0.04, font="Montserrat")

# ---------------- Basic ----------------
T("basic_plain", "Plain", ["Basic"], ow=0.0, bold=False, shadow="#000000", sd=0.03, sa=0.5)
T("basic_small", "Small Clean", ["Basic"], size=0.048, ow=0.07)
T("basic_white_box", "White Box", ["Basic", "NEW"], color="#000000", box="#FFFFFF", ba=0.95, ow=0.0,
  font="Poppins")
T("basic_yellow_box", "Yellow Box", ["Basic"], color="#000000", box="#FFE600", ba=1.0, ow=0.0,
  font="Poppins")
T("basic_mono", "Mono", ["Basic", "Monoline"], font="Roboto Mono", bold=False, ow=0.07)
T("basic_top", "Top Title", ["Basic"], pos="top", font="Oswald", upper=True)
T("basic_middle", "Center Big", ["Basic", "Hits"], pos="middle", size=0.085, font="Anton", upper=True,
  anim="pop")

# ---------------- Aesthetic ----------------
T("aes_pastel", "Pastel Pink", ["Aesthetic", "Trending"], font="Pacifico", bold=False, color="#FFD6E8",
  outline="#B03A75", ow=0.06, anim="fade")
T("aes_cream", "Cream Serif", ["Aesthetic"], font="Playfair Display", italic=True, color="#FFF1D6", ow=0.0,
  shadow="#3A2A10", sd=0.04, sa=0.7)
T("aes_lower", "lowercase soft", ["Aesthetic", "NEW"], font="Poppins", bold=False, ow=0.0, shadow="#000000",
  sd=0.03, sa=0.5, size=0.055, anim="slide")
T("aes_marker", "Marker", ["Aesthetic", "Hits"], font="Permanent Marker", bold=False, ow=0.08,
  color="#FFFFFF", anim="pop")
T("aes_lilac_box", "Lilac Box", ["Aesthetic"], font="Poppins", color="#2B1145", box="#E6D4FF", ba=0.95,
  ow=0.0)
T("aes_mint", "Mint Word", ["Aesthetic", "Word"], font="Poppins", hi="#8CFFD4", mode="word", anim="fade",
  ow=0.06)

# ---------------- Monoline (outline only / thin) ----------------
T("mono_outline", "Outline Only", ["Monoline", "Trending"], font="Anton", upper=True, fill_alpha=0.0,
  outline="#FFFFFF", ow=0.05, size=0.085, anim="zoom")
T("mono_outline_yellow", "Outline Yellow", ["Monoline"], font="Bebas Neue", fill_alpha=0.0,
  outline="#FFE600", ow=0.05, size=0.09)
T("mono_thin", "Thin Oswald", ["Monoline"], font="Oswald", bold=False, upper=True, ow=0.04)
T("mono_teko", "Teko Line", ["Monoline", "NEW"], font="Teko", upper=True, ow=0.05, size=0.08)
T("mono_word", "Outline Word", ["Monoline", "Word"], font="Anton", upper=True, fill_alpha=0.0,
  outline="#FFFFFF", ow=0.05, size=0.085, mode="word", hi="#FFE600", hi_scale=1.1)
T("mono_bebas", "Bebas Clean", ["Monoline", "Basic"], font="Bebas Neue", ow=0.06, size=0.085)

# ---------------- Viral (more Shorts / Reels looks) ----------------
V = ["Viral", "NEW"]
T("vir_green_box", "Green Box Word", V + ["Word"], font="Montserrat", upper=True, mode="word", hi="#000000",
  hi_box="#3BFF5E", ow=0.12, size=0.068, anim="pop")
T("vir_red_box", "Red Box Word", V + ["Word"], font="Montserrat", upper=True, mode="word", hi="#FFFFFF",
  hi_box="#FF2D2D", ow=0.12, size=0.068, anim="pop")
T("vir_blue_box", "Blue Box Word", V + ["Word"], font="Poppins", mode="word", hi="#FFFFFF", hi_box="#1E7BFF",
  ow=0.0, shadow="#000000", sd=0.05, sa=0.7, size=0.062, anim="pop")
T("vir_orange_pop", "Orange Pop", V + ["Trending"], font="Luckiest Guy", upper=True, mode="word", hi="#FF8A00",
  hi_scale=1.2, ow=0.16, shadow="#000000", sd=0.06, sa=0.9, size=0.08, anim="bounce")
T("vir_mrb_yellow", "Big Yellow Caps", V + ["Hits"], font="Luckiest Guy", upper=True, color="#FFE600",
  ow=0.16, shadow="#000000", sd=0.07, sa=0.9, size=0.085, anim="bounce")
T("vir_white_caps", "White Heavy Caps", V, font="Anton", upper=True, ow=0.14, shadow="#000000", sd=0.07,
  sa=0.8, size=0.09, anim="pop")
T("vir_green_caps", "Green Heavy Caps", V, font="Anton", upper=True, color="#3BFF5E", ow=0.14,
  shadow="#000000", sd=0.07, sa=0.8, size=0.09, anim="pop")
T("vir_one_red", "One Word Red", V + ["Word"], font="Anton", upper=True, mode="single", color="#FF3B3B",
  ow=0.12, size=0.11, pos="middle", anim="zoom")
T("vir_one_green", "One Word Green", V + ["Word"], font="Bebas Neue", upper=True, mode="single",
  color="#3BFF5E", ow=0.1, shadow="#000000", sd=0.06, sa=0.7, size=0.12, pos="middle", anim="pop")
T("vir_one_white_box", "One Word Box", V + ["Word"], font="Montserrat", upper=True, mode="single",
  color="#000000", box="#FFFFFF", ba=1.0, ow=0.0, size=0.08, pos="middle", anim="pop")
T("vir_reveal_yellow", "Word by Word Yellow", V, font="Montserrat", upper=True, mode="reveal",
  color="#FFE600", ow=0.13, size=0.07, anim="pop")
T("vir_reveal_white", "Word by Word", V + ["Trending"], font="Poppins", mode="reveal", ow=0.11,
  shadow="#000000", sd=0.05, sa=0.6, size=0.066)
T("vir_karaoke_green", "Karaoke Green", V + ["Lyrics"], mode="karaoke", hi="#3BFF5E", font="Montserrat",
  upper=True, ow=0.12, size=0.07)
T("vir_karaoke_red", "Karaoke Red", V + ["Lyrics"], mode="karaoke", hi="#FF3B3B", font="Anton", upper=True,
  ow=0.12, size=0.08)
T("vir_comic_blue", "Comic Blue", V + ["Word"], font="Bangers", upper=True, mode="word", hi="#33C2FF",
  anim="bounce", size=0.09, ow=0.15, hi_scale=1.18)
T("vir_marker_word", "Marker Word", V + ["Aesthetic"], font="Permanent Marker", mode="word", hi="#FFE600",
  ow=0.1, size=0.072, anim="pop", bold=False)
T("vir_teko_word", "Teko Word", V + ["Word"], font="Teko", upper=True, mode="word", hi="#00E5FF",
  hi_scale=1.2, ow=0.08, size=0.095, anim="pop")
T("vir_oswald_red", "Oswald Red Key", V, font="Oswald", upper=True, kw_color="#FF3B3B", ow=0.12,
  shadow="#000000", sd=0.05, sa=0.7, size=0.075, anim="pop")
T("vir_italic_green", "Italic Green Key", V + ["Trending"], font="Anton", upper=True, skew=-0.16,
  kw_color="#3BFF5E", ow=0.12, shadow="#000000", sd=0.06, sa=0.6, size=0.09, anim="pop")
T("vir_black_pill", "Black Pill Line", V + ["Basic"], font="Poppins", box="#000000", ba=0.92, ow=0.0,
  size=0.056, kw_color="#FFE600", anim="fade")
T("vir_purple_glow", "Purple Glow Word", V + ["Glow"], font="Montserrat", upper=True, mode="word",
  hi="#FFFFFF", color="#E6D9FF", glow="#9D4DFF", gw=0.35, ow=0.04, outline="#7A2BFF", size=0.072, anim="pop")
T("vir_gold_word", "Gold Word", V + ["Hits"], font="Montserrat", upper=True, mode="word", hi="#FFC83D",
  glow="#B8860B", gw=0.15, ow=0.12, hi_scale=1.12, size=0.072, anim="pop")
T("vir_top_bold", "Top Bold", V, font="Anton", upper=True, pos="top", ow=0.14, size=0.08, anim="pop")
T("vir_middle_word", "Center Word Pop", V + ["Word"], font="Montserrat", upper=True, mode="word",
  hi="#FFE600", hi_scale=1.25, ow=0.14, size=0.08, pos="middle", anim="pop")

# ---------------- Urdu / Hindi ----------------
UR = "یہ اردو کیپشن ہے"
HI = "यह हिंदी कैप्शन है"
T("ur_jameel", "Jameel Noori", ["Urdu/Hindi", "Trending", "Hits"], font_ar="Jameel Noori Nastaleeq", ow=0.08,
  size=0.065, sample=UR, anim="pop")
T("ur_jameel_word", "Jameel Word", ["Urdu/Hindi", "Word", "Trending"], font_ar="Jameel Noori Nastaleeq",
  mode="word", hi="#FFE600", anim="pop", ow=0.09, size=0.065, sample=UR)
T("ur_jameel_box", "Jameel Box", ["Urdu/Hindi", "Classic"], font_ar="Jameel Noori Nastaleeq", box="#000000",
  ba=0.75, ow=0.0, size=0.06, sample=UR)
T("ur_jameel_glow", "Jameel Neon", ["Urdu/Hindi", "Glow"], font_ar="Jameel Noori Nastaleeq", glow="#00E5FF",
  gw=0.3, ow=0.03, outline="#00B7FF", size=0.065, sample=UR)
T("ur_jameel_gold", "Jameel Gold", ["Urdu/Hindi", "Aesthetic"], font_ar="Jameel Noori Nastaleeq",
  color="#FFD54A", outline="#3A2600", ow=0.08, shadow="#000000", sd=0.05, size=0.065, sample=UR, anim="fade")
T("ur_nastaliq", "Urdu Nastaliq", ["Urdu/Hindi", "Trending"], font_ar="Noto Nastaliq Urdu", ow=0.08,
  size=0.06, sample=UR)
T("ur_nastaliq_gold", "Urdu Gold", ["Urdu/Hindi"], font_ar="Noto Nastaliq Urdu", color="#FFD54A", ow=0.08,
  size=0.06, sample=UR, anim="fade")
T("ur_nastaliq_box", "Urdu Box", ["Urdu/Hindi"], font_ar="Noto Nastaliq Urdu", box="#000000", ba=0.75,
  ow=0.0, size=0.055, sample=UR)
T("ur_word", "Urdu Word Highlight", ["Urdu/Hindi", "Word", "NEW"], font_ar="Noto Nastaliq Urdu", mode="word",
  hi="#4CFF4C", anim="pop", ow=0.09, size=0.06, sample=UR)
T("ur_naskh", "Urdu Naskh Bold", ["Urdu/Hindi"], font_ar="Noto Naskh Arabic", ow=0.1, size=0.065, sample=UR)
T("ur_lalezar", "Urdu Display", ["Urdu/Hindi", "Hits"], font_ar="Lalezar", color="#FFE600", ow=0.1,
  size=0.07, sample=UR, anim="pop")
T("ur_glow", "Urdu Neon", ["Urdu/Hindi", "Glow"], font_ar="Noto Nastaliq Urdu", glow="#00B7FF", gw=0.3,
  ow=0.03, outline="#00B7FF", size=0.06, sample=UR)
T("hi_baloo", "Hindi Bold", ["Urdu/Hindi", "Trending"], font_hi="Baloo 2", font="Baloo 2", ow=0.1,
  size=0.07, sample=HI)
T("hi_baloo_yellow", "Hindi Yellow Pop", ["Urdu/Hindi", "Hits"], font_hi="Baloo 2", font="Baloo 2",
  color="#FFE600", ow=0.1, size=0.075, anim="pop", sample=HI)
T("hi_word", "Hindi Word Highlight", ["Urdu/Hindi", "Word"], font_hi="Baloo 2", font="Baloo 2",
  mode="word", hi="#FF4FD8", anim="pop", hi_scale=1.12, ow=0.1, sample=HI)
T("hi_hind_box", "Hindi Box", ["Urdu/Hindi"], font_hi="Hind", font="Hind", box="#000000", ba=0.8, ow=0.0,
  sample=HI)
T("hi_glow", "Hindi Neon", ["Urdu/Hindi", "Glow"], font_hi="Baloo 2", font="Baloo 2", glow="#FF2FB9",
  gw=0.3, ow=0.03, outline="#FF2FB9", sample=HI)
T("hi_karaoke", "Hindi Karaoke", ["Urdu/Hindi", "Lyrics"], font_hi="Baloo 2", font="Baloo 2",
  mode="karaoke", hi="#33B5FF", sample=HI)

# ---------------- Advanced & Cinematic ----------------
T("cine_netflix", "Netflix Clean", ["Cinematic", "NEW", "Classic", "With Sound"], font="Noto Sans", size=0.056, bold=False,
  color="#F5F5F5", ow=0.04, outline="#000000", shadow="#000000", sd=0.05, sa=0.85, sfx="whoosh")
T("cine_gold", "Cinema Gold", ["Cinematic", "Aesthetic", "Documentary"], font="Playfair Display", size=0.062, bold=True,
  color="#FFD97D", ow=0.06, outline="#141008", shadow="#000000", sd=0.05, sa=0.8)
T("cine_vox", "Vox Documentary", ["Cinematic", "Documentary", "Trending", "Word"], font="Montserrat", size=0.064, bold=True,
  mode="word", color="#FFFFFF", hi="#12DCEB", box="#14171C", ba=0.82, ow=0.0)
T("cine_noir", "Noir Film", ["Cinematic", "Classic"], font="Playfair Display", size=0.060, italic=True,
  color="#E8E8E8", ow=0.05, shadow="#000000", sd=0.06, sa=0.9)
T("adv_cyber", "Cyber Cyan", ["Cinematic", "Glow", "Viral", "With Sound"], font="Montserrat", upper=True, size=0.072,
  mode="word", color="#FFFFFF", hi="#12DCEB", glow="#12DCEB", gw=0.28, ow=0.06, anim="pop", hi_scale=1.18, sfx="glitch")
T("adv_split", "Dual Tone Pop", ["Viral", "Trending", "Word"], font="Poppins", upper=True, size=0.068,
  mode="word", color="#FFFFFF", hi="#0B140A", hi_box="#5BFF3A", ow=0.04, anim="bounce")
T("adv_minimal", "Minimalist Studio", ["Aesthetic", "Cinematic", "Basic"], font="Poppins", size=0.052, bold=False,
  color="#EAECEF", ow=0.0, shadow="#000000", sd=0.03, sa=0.65)
T("adv_podcast", "Podcast Studio", ["Podcast", "Hits", "Word"], font="Montserrat", upper=True, size=0.068,
  mode="word", color="#FFFFFF", hi="#FFFFFF", hi_box="#FF6B35", ow=0.06, anim="pop")
T("gaming_energy", "Gaming Energy", ["Gaming", "Trending", "NEW", "With Sound"], font="Anton", upper=True, size=0.076,
  mode="word", color="#FFFFFF", hi="#12DCEB", hi_box="#6D28D9", ow=0.10, glow="#7C3AED", gw=0.22, anim="pop",
  hi_scale=1.22, sfx="impact")
T("meme_reaction", "Meme Reaction", ["Meme", "Viral", "NEW", "With Sound"], font="Anton", upper=True, size=0.074,
  mode="word", color="#FFFFFF", hi="#FF9F1C", outline="#000000", ow=0.14, anim="bounce", hi_scale=1.20, sfx="ding")
T("ur_cine", "Urdu Cinema", ["Urdu/Hindi", "Cinematic"], font_ar="Noto Nastaliq Urdu", size=0.068,
  mode="word", color="#FFFFFF", hi="#FFD97D", ow=0.08, shadow="#000000", sd=0.05, sa=0.85,
  sample="یہ ایک سنیما اسٹائل اردو کیپشن ہے")
T("hi_cine", "Hindi Cinema", ["Urdu/Hindi", "Cinematic"], font_hi="Baloo 2", font="Baloo 2", size=0.066,
  mode="word", color="#FFFFFF", hi="#12DCEB", ow=0.08, shadow="#000000", sd=0.05, sa=0.85, sample=HI)

# ---------------- Remotion-Inspired Kinetic & Theme Presets (mixed into existing categories) ----------------
T("rem_hustle", "Hustle", ["Trending", "Viral", "Word", "Hits"], font="Montserrat", bold=True, italic=True, skew=-0.10,
  upper=True, size=0.078, mode="word", hi_anim="pop", anim="pop", hi_scale=1.18, color="#FFFFFF", hi="#FFD700",
  ow=0.14, shadow="#000000", sd=0.06, sa=0.85, sample="HUSTLE EVERY SINGLE DAY")
T("rem_grape", "Grape", ["Trending", "NEW", "Word", "Aesthetic"], font="Poppins", bold=True, size=0.068,
  mode="word", hi_anim="box", anim="pop", color="#FFFFFF", hi="#FFFFFF", hi_box="#7C3AED", ow=0.0,
  shadow="#000000", sd=0.04, sa=0.65, sample="Smooth grape highlight")
T("rem_poppin", "Poppin", ["Trending", "Word", "NEW", "Hits"], font="Poppins", bold=True, upper=True, size=0.074,
  mode="word", hi_anim="smooth", anim="bounce", hi_scale=1.12, color="#FFFFFF", hi="#38BDF8",
  ow=0.12, shadow="#000000", sd=0.05, sa=0.75, sample="POPPIN CLEAN STYLE")
T("rem_aarit", "Aarit", ["Cinematic", "Glow", "NEW", "Viral"], font="Montserrat", bold=True, upper=True, size=0.072,
  mode="karaoke", anim="zoom", color="#E2E8F0", hi="#00F000", glow="#16D94A", gw=0.22, ow=0.08,
  sample="CINEMATIC SWEEP")
T("rem_soft_ai", "Soft AI", ["Aesthetic", "NEW", "Basic", "Podcast"], font="Poppins", bold=False, size=0.062,
  mode="word", hi_anim="smooth", anim="fade", color="#E2E8F0", hi="#FFFFFF", box="#0F172A", ba=0.55,
  ow=0.0, sample="Soft frosted AI captions")
T("rem_gaming_stream", "Gaming Stream", ["Gaming", "Glow", "Trending", "NEW"], font="Anton", bold=True, upper=True,
  size=0.078, mode="word", hi_anim="pop", anim="pop", hi_scale=1.20, color="#FFFFFF", hi="#00FF9D",
  glow="#00FF9D", gw=0.30, ow=0.10, sample="CLUTCH PLAY LIVE!")
T("rem_karaoke_gold", "Karaoke Gold", ["Lyrics", "Trending", "Hits"], font="Montserrat", bold=True, size=0.072,
  mode="karaoke", anim="none", color="#FFFFFF", hi="#FFD700", ow=0.12, shadow="#000000", sd=0.05, sa=0.8,
  sample="Smooth karaoke sweep")
T("rem_pop_bounce", "Pop Bounce", ["Word", "Viral", "Hits"], font="Montserrat", bold=True, upper=True, size=0.076,
  mode="word", hi_anim="pop", anim="bounce", hi_scale=1.18, color="#FFFFFF", hi="#5BFF3A", ow=0.14,
  sample="POP BOUNCE ENERGY")
T("rem_beast_pro", "Beast Pro", ["Trending", "Hits", "Word", "Gaming"], font="Luckiest Guy", bold=True, upper=True,
  size=0.082, mode="word", hi_anim="scale", anim="bounce", hi_scale=1.22, color="#FFFFFF", hi="#FFE600",
  ow=0.16, shadow="#000000", sd=0.07, sa=0.92, sample="BEAST MODE ON")

# ---------------- Animated (one-click motion templates: every word moves in as it is spoken) ----------------
A = ["Animated", "NEW"]
T("anim_pop_words", "Pop Words", A + ["Trending", "Word"], font="Montserrat", upper=True, size=0.076, mode="word",
  word_in="pop", hi="#FFE600", ow=0.14, shadow="#000000", sd=0.06, sa=0.7, anim_out="fade", sfx="pop",
  sample="Every word pops")
T("anim_rise_up", "Rise Up", A + ["Aesthetic"], font="Poppins", size=0.068, mode="word", word_in="rise",
  hi="#7DF9FF", ow=0.08, shadow="#000000", sd=0.05, sa=0.6, anim_out="rise", sample="Words rise up softly")
T("anim_drop_in", "Drop In", A + ["Viral", "Gaming"], font="Luckiest Guy", upper=True, size=0.082, mode="word",
  word_in="drop", hi="#FF9F1C", ow=0.16, shadow="#000000", sd=0.07, sa=0.9, anim_out="drop", sample="Drop it in")
T("anim_slam", "Slam", A + ["Viral", "Hits", "With Sound"], font="Anton", upper=True, mode="single", anim="slam",
  size=0.115, color="#FFFFFF", ow=0.10, shadow="#000000", sd=0.06, sa=0.85, pos="middle", sfx="impact",
  sample="Slam")
T("anim_glide_pill", "Glide Pill", A + ["Word", "Podcast"], font="Poppins", size=0.064, mode="word",
  hi_anim="glide", hi="#FFFFFF", hi_box="#6D4AFF", ow=0.0, shadow="#000000", sd=0.04, sa=0.7,
  sample="The pill follows you")
T("anim_lime_glide", "Lime Glide", A + ["Word", "Trending"], font="Montserrat", upper=True, size=0.07, mode="word",
  hi_anim="glide", hi="#0B0B0B", hi_box="#B6FF3B", ow=0.12, word_in="fade", sample="Glide word to word")
T("anim_story_fade", "Story Fade", A + ["Cinematic", "Documentary"], font="Playfair Display", italic=True,
  size=0.064, mode="reveal", word_in="fade", ow=0.0, shadow="#000000", sd=0.05, sa=0.85, anim_out="fade",
  sample="Once upon a time")
T("anim_spin_in", "Spin In", A + ["Meme"], font="Bangers", upper=True, size=0.085, mode="word", word_in="spin",
  hi="#FF4FD8", ow=0.14, shadow="#000000", sd=0.06, sa=0.8, sample="Spin every word")
T("anim_stretch", "Stretch Bounce", A + ["Viral", "Meme"], font="Bebas Neue", upper=True, size=0.09, mode="word",
  word_in="stretch", hi="#C6FF00", ow=0.12, shadow="#000000", sd=0.06, sa=0.8, sample="Squash and stretch")
T("anim_slide_box", "Slide Box", A + ["Basic", "Podcast"], font="Oswald", upper=True, size=0.064, mode="word",
  word_in="slide", hi="#FFD400", box="#000000", ba=0.82, ow=0.0, anim_out="shrink", sample="Slide in clean")
T("anim_flip_up", "Flip Up", A + ["Word"], font="Teko", upper=True, size=0.09, mode="word", word_in="flip",
  hi="#38BDF8", ow=0.12, shadow="#000000", sd=0.05, sa=0.8, sample="Flip every word")
T("anim_glitch", "Glitch", A + ["Gaming", "Trending"], font="Roboto Mono", upper=True, size=0.07, mode="word",
  word_in="glitch", hi="#FFFFFF", color="#D7FFE9", ow=0.08, shadow="#000000", sd=0.05, sa=0.8,
  sample="System glitch")
T("anim_neon_flicker", "Neon Flicker", A + ["Glow", "Cinematic"], font="Teko", upper=True, size=0.09, mode="word",
  anim="flicker", hi="#FFFFFF", color="#FF6BD5", glow="#FF2FB9", gw=0.42, ow=0.04, outline="#3B0030",
  anim_out="fade", sample="Neon lights on")
T("anim_wave_words", "Wave Words", A + ["Aesthetic", "Lyrics"], font="Lobster", bold=False, size=0.075, mode="word",
  word_loop="wave", hi="#FFD166", ow=0.10, shadow="#000000", sd=0.05, sa=0.7, sample="Ride the wave")
T("anim_float", "Float", A + ["Aesthetic"], font="Pacifico", bold=False, size=0.07, mode="reveal", word_in="rise",
  word_loop="float", ow=0.08, shadow="#000000", sd=0.05, sa=0.7, anim_out="fade", sample="Floating thoughts")


# ---------------- 2026 Trends (the caption looks short videos use most: one key word in colour, words that pop,
# phrase blocks, coloured bars, clean outlines, typewriter reveals) - our own designs ----------------
N = ["2026 Trends", "NEW", "Trending"]
T("tr_yellow_key", "Yellow Keyword", N + ["Word", "Viral"], font="Montserrat", upper=True, size=0.074, mode="word",
  hi="#FFD60A", ow=0.15, shadow="#000000", sd=0.06, sa=0.8, hi_anim="pop", hi_scale=1.08, sample="This is the KEY")
T("tr_red_key", "Red Keyword", N + ["Word", "Hits"], font="Poppins", upper=True, size=0.072, mode="word",
  hi="#FF3B30", ow=0.14, shadow="#000000", sd=0.05, sa=0.8, hi_anim="scale", hi_scale=1.12, sample="Don't MISS this")
T("tr_orange_bold", "Orange Bold", N + ["Word"], font="Anton", upper=True, size=0.086, mode="word", hi="#FF8A00",
  ow=0.12, shadow="#000000", sd=0.06, sa=0.85, skew=-0.10, sample="Big bold words")
T("tr_word_pop_clean", "Clean Word Pop", N + ["Animated", "Basic"], font="Poppins", size=0.068, mode="word",
  word_in="pop", hi="#FFFFFF", color="#FFFFFF", ow=0.10, shadow="#000000", sd=0.05, sa=0.65,
  sample="Clean and simple")
T("tr_bounce_one", "One Word Bounce", N + ["Animated", "Viral"], font="Luckiest Guy", upper=True, size=0.10,
  mode="single", anim="bounce", color="#FFFFFF", ow=0.16, shadow="#000000", sd=0.07, sa=0.9, pos="middle",
  sample="Bounce")
T("tr_phrase_block", "Phrase Block", N + ["Basic", "Podcast"], font="Montserrat", size=0.058, mode="line",
  box="#000000", ba=0.62, ow=0.0, max_words_line=5, max_lines=1, sample="Three to five words")
T("tr_solid_block", "Solid Block", N + ["Podcast"], font="Poppins", size=0.06, mode="line", box="#0E0E10", ba=0.95,
  ow=0.0, hi="#FFD60A", max_words_line=5, max_lines=1, sample="Readable on anything")
T("tr_yellow_bar", "Yellow Bar", N + ["Word"], font="Montserrat", upper=True, size=0.062, mode="word",
  color="#111111", hi="#111111", box="#FFD60A", ba=1.0, ow=0.0, max_words_line=4, max_lines=1,
  sample="Lower third look")
T("tr_white_bar", "White Bar", N + ["Basic"], font="Poppins", size=0.058, mode="line", color="#111111",
  box="#FFFFFF", ba=0.95, ow=0.0, max_words_line=5, max_lines=1, sample="Bright white bar")
T("tr_purple_pill", "Purple Pill", N + ["Word"], font="Poppins", size=0.064, mode="word", hi_anim="glide",
  hi="#FFFFFF", hi_box="#7B3FF2", ow=0.10, sample="Pill on the word")
T("tr_thin_outline", "Thin Outline", N + ["Basic", "Cinematic"], font="Noto Sans", size=0.06, mode="line",
  color="#F5F5F5", ow=0.06, outline="#000000", sample="Light text, thin edge")
T("tr_double_outline", "Double Outline", N + ["Viral"], font="Bangers", upper=True, size=0.085, mode="word",
  hi="#7CFF6B", ow=0.18, outline="#000000", glow="#000000", gw=0.30, sample="Thick and punchy")
T("tr_typewriter", "Typewriter", N + ["Documentary", "Cinematic"], font="Roboto Mono", size=0.056, mode="reveal",
  word_in="fade", ow=0.06, shadow="#000000", sd=0.04, sa=0.7, sample="One word at a time")
T("tr_reveal_serif", "Serif Reveal", N + ["Aesthetic", "Documentary"], font="Playfair Display", italic=True,
  size=0.062, mode="reveal", word_in="rise", ow=0.0, shadow="#000000", sd=0.05, sa=0.8, anim_out="fade",
  sample="Quiet, elegant reveal")
T("tr_karaoke_lime", "Lime Karaoke", N + ["Lyrics"], font="Montserrat", upper=True, size=0.068, mode="karaoke",
  hi="#B6FF3B", ow=0.12, shadow="#000000", sd=0.05, sa=0.7, sample="Sing it line by line")
T("tr_marker_note", "Marker Note", N + ["Aesthetic", "Meme"], font="Permanent Marker", size=0.07, mode="word",
  hi="#FF5DA2", ow=0.08, shadow="#000000", sd=0.05, sa=0.6, word_in="pop", sample="Hand-written vibe")


def _user_file():
    from .paths import USERDATA
    return os.path.join(USERDATA, "my_templates.json")


def _load_user():
    out = []
    for p in (os.path.join(ROOT, "user_templates.json"), _user_file()):
        out += _load_file(p)
    return out


def save_user(name, style):
    """Saves the current look as the user's own template (Mine). Returns its id."""
    import time as _t
    p = _user_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    try:
        cur = json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else []
    except Exception:
        cur = []
    tid = "mine_%d" % int(_t.time() * 1000)
    d = dict(style, id=tid, name=name, cats=["Mine"])
    cur.append(d)
    tmp = p + ".tmp"
    json.dump(cur, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    full = dict(DEFAULT)
    full.update(d)
    TEMPLATES.append(full)
    BY_ID[tid] = full
    return tid


def _load_file(p):
    if not os.path.isfile(p):
        return []
    try:
        out = []
        for i, u in enumerate(json.load(open(p, encoding="utf-8"))):
            d = dict(DEFAULT)
            d.update(u)
            d.setdefault("id", "user_%d" % i)
            d.setdefault("name", d["id"])
            d.setdefault("cats", ["NEW"])
            out.append(d)
        return out
    except Exception:
        return []


TEMPLATES = _T + _load_user()
BY_ID = {t["id"]: t for t in TEMPLATES}


def get(tid):
    if isinstance(tid, dict):  # an old project file can hold the whole template instead of its id
        tid = tid.get("id")
    try:
        return BY_ID.get(tid) or TEMPLATES[0]
    except TypeError:
        return TEMPLATES[0]


def in_category(cat, favorites=(), query="", recent=(), style_filter="all"):
    q = query.strip().lower()
    if cat == "Favorites":
        out = [t for t in TEMPLATES if t["id"] in favorites]
    elif cat == "Recently Used":
        by_id = {t["id"]: t for t in TEMPLATES}
        out = [by_id[tid] for tid in recent if tid in by_id]
    elif cat == "With Sound":
        out = [t for t in TEMPLATES if t.get("sfx")]
    elif cat in ("All", None, ""):
        out = list(TEMPLATES)
    else:
        out = [t for t in TEMPLATES if cat in t["cats"]]
    if style_filter and style_filter != "all":
        if style_filter == "word":
            out = [t for t in out if t.get("mode") in ("word", "single")]
        elif style_filter == "karaoke":
            out = [t for t in out if t.get("mode") == "karaoke"]
        elif style_filter == "anim":
            out = [t for t in out if t.get("anim") not in (None, "none")]
        elif style_filter == "box":
            out = [t for t in out if t.get("box") or t.get("hi_box")]
        elif style_filter == "emoji":
            out = [t for t in out if t.get("emoji")]
    if q:
        out = [t for t in out if q in t["name"].lower() or any(q in c.lower() for c in t["cats"])]
    return out


def template_metadata(t: dict) -> dict:
    """Return normalized template-driven behavior metadata for any caption template."""
    t = t or {}
    emoji_on = bool(t.get("emoji"))
    emoji_anim = str(t.get("emoji_anim") or "none")
    emoji_loop = str(t.get("emoji_loop") or "none")
    emoji_mode = "none" if not emoji_on else ("animated" if (emoji_anim != "none" or emoji_loop != "none") else "static")
    mode = str(t.get("mode") or "line")
    word_hi = bool(t.get("word_highlight", True)) and mode in ("word", "karaoke", "single", "reveal")
    sync_mode = "word" if mode in ("word", "karaoke", "single", "reveal") else "phrase"
    cats = set(t.get("cats") or [])
    badges: list[str] = []
    moving = (str(t.get("word_in") or "none") != "none" or str(t.get("word_loop") or "none") != "none"
              or str(t.get("anim_out") or "none") != "none" or t.get("hi_anim") == "glide")
    if moving or "Animated" in cats:
        badges.append("Animated")
    if emoji_on:
        badges.append("Animated Emoji" if emoji_mode == "animated" else "Emoji")
    if word_hi and emoji_mode == "animated":
        badges.append("Kinetic")
    elif word_hi:
        badges.append("Word Highlight")
    if "Cinematic" in cats or "Documentary" in cats:
        badges.append("Cinematic")
    elif not emoji_on and not word_hi and str(t.get("anim") or "none") == "none":
        badges.append("Minimal")
    return {
        "emoji_enabled": emoji_on,
        "emoji_mode": emoji_mode,
        "word_highlight": word_hi,
        "sync_mode": sync_mode,
        "entrance_anim": str(t.get("anim") or "none"),
        "hi_color": t.get("hi"),
        "pos": str(t.get("pos") or "bottom"),
        "badges": badges[:3],
    }


def template_badges(t: dict) -> list[str]:
    return template_metadata(t)["badges"]
