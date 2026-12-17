"""More interface languages: each lang_<code>.py holds key -> text; a missing key shows the English text."""
from . import lang_ar, lang_es, lang_fr, lang_id, lang_pt, lang_tr

LANGS_MORE = [("ar", "العربية"), ("es", "Español"), ("pt-BR", "Português (BR)"), ("fr", "Français"),
              ("id", "Bahasa Indonesia"), ("tr", "Türkçe")]
MORE = {"ar": lang_ar.T, "es": lang_es.T, "pt-BR": lang_pt.T, "fr": lang_fr.T, "id": lang_id.T, "tr": lang_tr.T}
