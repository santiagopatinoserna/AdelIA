"""The privacy policy must name every processor it closes the list on (audit 1.12).

`privacy.whereBody` ended with "Ningún dato va más allá de estos cuatro" while
Cloudflare terminated the TLS of adelia.godi.ai and the tunnel crossed its
network, so the health data of minors went through a fifth party the text never
named. A privacy policy with a false sentence turns an ordinary incident into a
notifiable one, and the sentence stayed false because nothing tied the number
to the list. This does: add a processor to PROCESSORS and the count in the
three catalogs has to change in the same commit.

It also pins the medical notice inside the "Un dia con AdelIA" block of the
landing (audit 1.2): the only "does not replace medical advice" used to live in
the footer, far from the fever and paracetamol it qualifies.

These are pure file reads, no database and no network.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MESSAGES_DIR = REPO_ROOT / "apps" / "web" / "messages"
DPIA = REPO_ROOT / "docs" / "legal" / "dpia-grabacion-consulta.md"
LOCALES = ["es", "en", "fr"]

#: Everyone `privacy.whereBody` names as a processor today. Telegram is
#: optional for the user but is still a party the data crosses. Anthropic was
#: added on 2026-11-03, before LLM_PROVIDER=anthropic was switched on in prod.
#: GitHub on 2026-11-24, before the first offsite backup (docs/BACKUPS.md): it
#: only ever holds ciphertext, and is declared all the same.
PROCESSORS = ["Anthropic", "Mistral", "Stripe", "Resend", "Cloudflare", "Telegram", "GitHub"]

#: The closing sentence per locale, with the number as a word.
CLOSING = {
    "es": re.compile(r"Ningún dato va más allá de estos (\w+)\."),
    "en": re.compile(r"Nothing goes further than these (\w+)\."),
    "fr": re.compile(r"Aucune donnée ne va plus loin que ces (\w+)-là\."),
}
NUMBER_WORDS = {
    "es": {4: "cuatro", 5: "cinco", 6: "seis", 7: "siete"},
    "en": {4: "four", 5: "five", 6: "six", 7: "seven"},
    "fr": {4: "quatre", 5: "cinq", 6: "six", 7: "sept"},
}
#: What Cloudflare does to the traffic and why the transfer is lawful, per locale.
CLOUDFLARE_ROLE = {
    "es": ["TLS", "red de distribución", "túnel", "Marco de Privacidad de Datos", "cláusulas contractuales tipo"],
    "en": ["TLS", "content delivery network", "tunnel", "Data Privacy Framework", "standard contractual clauses"],
    "fr": ["TLS", "réseau de diffusion", "tunnel", "Data Privacy Framework", "clauses contractuelles types"],
}
#: What Anthropic does, where, and why the transfer is lawful, per locale.
ANTHROPIC_ROLE = {
    "es": ["Claude", "fuera de la UE", "cláusulas contractuales tipo", "entrenar"],
    "en": ["Claude", "outside the EU", "standard contractual clauses", "train"],
    "fr": ["Claude", "hors de l’UE", "clauses contractuelles types", "entraîner"],
}
#: What GitHub holds (an encrypted backup it cannot read) and the transfer basis.
GITHUB_ROLE = {
    "es": ["copia de seguridad", "ciframos", "no puede leer", "Marco de Privacidad de Datos",
           "cláusulas contractuales tipo"],
    "en": ["backup", "encrypt", "cannot read", "Data Privacy Framework",
           "standard contractual clauses"],
    "fr": ["sauvegarde", "chiffre", "ne peut pas lire", "Data Privacy Framework",
           "clauses contractuelles types"],
}
#: The retention promise for backups: how long, and never the consultation audio.
#: The whole clause about the audio, not its three words: "audio de las
#: consultas" was in this section before any backup existed, so the bare term
#: passed with the promise deleted.
BACKUP_RETENTION = {
    "es": ["copia de seguridad", "30 días", "ninguna lleva el audio de las consultas"],
    "en": ["backup", "30 days", "none of them holds consultation audio"],
    "fr": ["sauvegarde", "30 jours", "aucune ne contient l’audio des consultations"],
}
#: The sentence /profesionales carried while every model ran in the EU. With the
#: consultation summary and extraction on Claude it is false, so it must be gone.
PROFESSIONALS_EU_ONLY = {
    "es": "se alojan y procesan en la Unión Europea",
    "en": "hosted and processed in the European Union",
    "fr": "hébergées et traitées dans l'Union européenne",
}
#: The phrase the audit asked to bring into the block, per locale.
NOT_A_SUBSTITUTE = {
    "es": "no sustituye el consejo médico",
    "en": "does not replace medical advice",
    "fr": "ne remplace pas l’avis médical",
}


def _catalog(locale: str) -> dict:
    return json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("locale", LOCALES)
def test_where_body_names_every_processor(locale):
    body = _catalog(locale)["privacy"]["whereBody"]
    missing = [name for name in PROCESSORS if name not in body]
    assert not missing, f"privacy.whereBody ({locale}) does not name {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_the_closing_count_matches_the_number_of_processors(locale):
    body = _catalog(locale)["privacy"]["whereBody"]
    found = CLOSING[locale].findall(body)
    assert len(found) == 1, f"privacy.whereBody ({locale}) must close the list exactly once"
    expected = NUMBER_WORDS[locale][len(PROCESSORS)]
    assert found[0] == expected, (
        f"privacy.whereBody ({locale}) says '{found[0]}' but {len(PROCESSORS)} processors "
        f"are named ({expected}). Change the sentence in the same commit as the list."
    )


@pytest.mark.parametrize("locale", LOCALES)
def test_cloudflare_is_declared_with_its_real_role_and_transfer_basis(locale):
    body = _catalog(locale)["privacy"]["whereBody"]
    start = body.index("Cloudflare")
    # The Cloudflare passage ends where the optional Telegram one starts.
    passage = body[start : body.index("Telegram", start)]
    missing = [term for term in CLOUDFLARE_ROLE[locale] if term not in passage]
    assert not missing, f"the Cloudflare passage ({locale}) lacks {missing}"


#: The month the policy carries after its latest change, per locale.
UPDATED_MONTH = {"es": "diciembre", "en": "December", "fr": "décembre"}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_policy_date_moves_with_the_policy(locale):
    # The Cloudflare declaration changed the policy on 2026-10-14, the
    # Anthropic one on 2026-11-03, and on 2026-11-08 the AI usage counter, the
    # consented visitor journeys with their cookies section and the clicks on
    # our short links. On 2026-11-24 the recording started to be kept on her
    # device until it uploads (lib/consulta-draft). On 2026-12-14 the baby
    # screen started to ask what she measured at birth and the weeks of the
    # pregnancy (services/birth.py), and the panel's microphone to send her
    # voice to the transcriber (POST /agent/dictation). On 2026-12-15 the policy
    # named the one microphone that is still the browser's, the public demo's.
    # On 2026-12-21 the notes of her days gained what her child does now, ticked
    # on Día a día (services/daily). A policy that changes under an older "last
    # updated" date is itself a misstatement.
    updated = _catalog(locale)["privacy"]["updated"]
    assert re.search(r"\b21\b", updated) and "2026" in updated and UPDATED_MONTH[locale] in updated, (
        f"privacy.updated ({locale}) does not carry the 2026-12-21 change: {updated}"
    )


#: What the baby screen asks about the day she was born, as the policy says it.
#: The weeks are the sensitive one: they say she was premature.
AT_BIRTH = {
    "es": ("si los das", "las semanas de gestación", "peso, talla y perímetro craneal"),
    "en": ("if you give them", "the weeks of gestation", "weight, length and head circumference"),
    "fr": ("si tu les donnes", "semaines d'aménorrhée", "poids, taille et périmètre crânien"),
}
#: The notes of her days, which the list of what is kept did not name until
#: 2026-12-14 although the diary had been storing them for months.
DAILY_NOTES = {
    "es": "lo que anotas de su día a día",
    "en": "what you note about their days",
    "fr": "ce que tu notes de ses journées",
}

#: What she ticks on Día a día, as the policy names it among those notes.
MILESTONES_TICKED = {"es": "lo que ya hace", "en": "what they do now",
                     "fr": "ce qu’il sait faire"}

REMINDERS = {"es": "los recordatorios que apuntas", "en": "the reminders you write",
             "fr": "les rappels que tu notes"}

#: Where the profile's own list starts in `privacy.whatBody`.
PROFILE_OPENING = {"es": "los perfiles de tus bebés", "en": "your baby's profiles",
                   "fr": "les profils de tes bébés"}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_policy_lists_what_is_asked_at_birth_and_the_notes_of_her_days(locale):
    what = _catalog(locale)["privacy"]["whatBody"]
    # Inside the parenthesis of the profile, where the other facts about the
    # child are: a reader looking for "what do you know about my baby" finds
    # them together, and reads that they are optional.
    profile = what[what.index("(", what.index(PROFILE_OPENING[locale])):]
    profile = profile[: profile.index(")")]
    for phrase in AT_BIRTH[locale]:
        assert phrase in profile, (locale, phrase)
    assert DAILY_NOTES[locale] in what, locale
    # And, since Día a día (2026-12-21), what she ticks that her child does:
    # named with the other notes, inside their parenthesis.
    notes = what[what.index("(", what.index(DAILY_NOTES[locale])):]
    assert MILESTONES_TICKED[locale] in notes[: notes.index(")")], locale
    # And the reminders either parent writes there (services/reminders).
    assert REMINDERS[locale] in notes[: notes.index(")")], locale


@pytest.mark.parametrize("locale", LOCALES)
def test_anthropic_is_declared_with_its_role_location_and_transfer_basis(locale):
    body = _catalog(locale)["privacy"]["whereBody"]
    start = body.index("Anthropic")
    # The Anthropic passage ends where the Mistral one starts.
    passage = body[start : body.index("Mistral", start)]
    missing = [term for term in ANTHROPIC_ROLE[locale] if term not in passage]
    assert not missing, f"the Anthropic passage ({locale}) lacks {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_github_is_declared_as_an_encrypted_backup_with_its_transfer_basis(locale):
    body = _catalog(locale)["privacy"]["whereBody"]
    start = body.index("GitHub")
    # The GitHub passage ends at the closing count.
    passage = body[start : CLOSING[locale].search(body).start()]
    missing = [term for term in GITHUB_ROLE[locale] if term not in passage]
    assert not missing, f"the GitHub passage ({locale}) lacks {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_the_retention_section_bounds_the_backups(locale):
    """Erasure is not instant in a backup: the policy says for how long a deleted
    record can survive in one, and that none carries the consultation audio
    (scripts/adelia_backup.py keeps 30 days and blob_archive leaves the audio out)."""
    body = _catalog(locale)["privacy"]["retentionBody"]
    missing = [term for term in BACKUP_RETENTION[locale] if term not in body]
    assert not missing, f"privacy.retentionBody ({locale}) lacks {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_the_professionals_page_no_longer_promises_eu_only_processing(locale):
    body = _catalog(locale)["professionals"]["whereBody"]
    assert "Anthropic" in body and "Mistral" in body
    assert PROFESSIONALS_EU_ONLY[locale] not in body


def test_the_dpia_declares_cloudflare_and_dates_the_change():
    text = DPIA.read_text(encoding="utf-8")
    assert "Cloudflare" in text
    # The addition is recorded after the 2026-08-19 sign-off, not folded into it.
    assert "## 7. Actualizaciones posteriores al cierre" in text
    assert text.index("## 7. Actualizaciones posteriores al cierre") > text.index("Firmado:")
    assert "2026-10-14" in text


def test_the_dpia_declares_anthropic_and_dates_the_change():
    text = DPIA.read_text(encoding="utf-8")
    updates = text.split("## 7. Actualizaciones posteriores al cierre")[-1]
    assert "Anthropic" in text.split("## 1. Descripción del tratamiento")[0]
    assert "2026-11-03" in updates and "Anthropic" in updates


def test_the_dpia_dates_the_offsite_backup_and_keeps_the_audio_out_of_it():
    updates = DPIA.read_text(encoding="utf-8").split(
        "## 7. Actualizaciones posteriores al cierre")[-1]
    # The row of the backup itself. The slice from the first 2026-11-24 to the end
    # of the file held three rows, and `"no" in entry` is true of any Spanish
    # text: the check passed with the sentence turned into its opposite.
    (row,) = [line for line in updates.splitlines() if "adelia_backup.py" in line]
    assert row.startswith("| 2026-11-24 |") and "GitHub" in row
    assert re.search(r"cifrados con age\b", row)
    assert "El audio de las consultas y las notas de voz no entran nunca en la copia" in row
    assert "excluye todo blob con tombstone y todo documento `source=consulta`" in row


#: The dictation of the signed-in app, as `privacy.retentionBody` promises it:
#: (AdelIA keeps none, what happens to the audio, what remains) and, next to it,
#: the one audio that IS kept, so the first sentence is not read as "no audio
#: ever". The subject is AdelIA since 2026-12-15: "it is never stored" was true of
#: us and said nothing of Mistral, which may keep it (MISTRAL_KEEPS below).
DICTATION = {
    "es": ("AdelIA no guarda en ningún momento el audio de lo que dictas",
           "lo envía a transcribir y lo descarta", "solo queda el texto que tú envías",
           "Un audio que subes tú como archivo se guarda como cualquier otro documento"),
    "en": ("AdelIA never stores the audio of what you dictate",
           "it sends it to be transcribed and discards it", "only the text you send remains",
           "An audio you upload yourself as a file is kept like any other document"),
    "fr": ("AdelIA ne conserve jamais l’audio de ce que tu dictes",
           "elle l’envoie à la transcription puis le supprime",
           "il ne reste que le texte que tu envoies",
           "Un audio que tu envoies toi-même comme fichier est conservé"),
}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_policy_says_dictation_is_transcribed_and_dropped(locale):
    body = _catalog(locale)["privacy"]["retentionBody"]
    for sentence in DICTATION[locale]:
        assert sentence in body, (locale, sentence)
    # The transcriber it goes to is one the policy already names, inside the EU.
    assert "Mistral" in _catalog(locale)["privacy"]["whereBody"]


#: What the transcriber may keep, whatever AdelIA deletes: thirty days of input and
#: output to watch for abuse (legal.mistral.ai, privacy policy, read 2026-12-15),
#: unless the organisation has zero data retention. The DPIA said since August that
#: the public policy stated it, and the public policy did not.
MISTRAL_KEEPS = {
    "es": ("Mistral", "hasta 30 días", "vigilar abusos"),
    "en": ("Mistral", "for up to 30 days", "monitor abuse"),
    "fr": ("Mistral", "jusqu’à 30 jours", "surveiller les abus"),
}


@pytest.mark.parametrize("locale", LOCALES)
def test_whoever_transcribes_may_keep_the_audio_and_both_pages_say_so(locale):
    cat = _catalog(locale)
    # The mother's page, for both audios, and the professional's, whose voice it is.
    for body in (cat["privacy"]["retentionBody"], cat["professionals"]["retentionBody"]):
        (said,) = [s for s in re.split(r"(?<=\.)\s", body) if "Mistral" in s]
        for phrase in MISTRAL_KEEPS[locale]:
            assert phrase in said, (locale, phrase)


#: How long AdelIA keeps the audio of a visit, in the same words on the mother's
#: page and on the professional's. Until 2026-12-15 the second one stopped at "48
#: hours at most" and left out the week a failed transcription gets: the person
#: whose voice it is read the shorter promise. The same day both said "as soon as
#: it is transcribed", and the code waits 48 hours after the transcript
#: (AUDIO_GRACE_PROCESSED), so the promise was more than the code kept.
VISIT_AUDIO = {
    "es": "48 horas después de transcribirlo, y como mucho 7 días después de subirlo aunque no se "
          "haya podido transcribir",
    "en": "48 hours after it is transcribed, and at most 7 days after upload even if it could not "
          "be transcribed",
    "fr": "48 heures après sa transcription, et au plus tard 7 jours après l’envoi même s’il n’a pas "
          "pu être transcrit",
}

#: The wording that promised deletion the moment the transcript exists.
VISIT_AUDIO_STALE = {
    "es": "en cuanto se transcribe",
    "en": "once it's transcribed",
    "fr": "dès qu’il est transcrit",
}


@pytest.mark.parametrize("locale", LOCALES)
def test_both_pages_promise_the_same_about_the_audio_of_a_visit(locale):
    from adelia.routers.documents import AUDIO_GRACE_PROCESSED, AUDIO_GRACE_UNPROCESSED

    cat = _catalog(locale)
    for page in ("privacy", "professionals"):
        body = cat[page]["retentionBody"]
        assert body.count(VISIT_AUDIO[locale]) == 1, (locale, page)
        assert VISIT_AUDIO_STALE[locale] not in body, (locale, page)
        # No second figure for it anywhere else in the section.
        assert len(re.findall(r"\b48\b", body)) == 1, (locale, page)
    # And they are the two windows of the code.
    assert AUDIO_GRACE_PROCESSED.total_seconds() == 48 * 3600
    assert AUDIO_GRACE_UNPROCESSED.days == 7


@pytest.mark.parametrize("locale, says, stale", [
    ("es", "AdelIA no guarda el audio", "El audio no se guarda"),
    ("en", "AdelIA does not keep the audio", "The audio is not kept"),
    ("fr", "AdelIA ne garde pas l’audio", "L’audio n’est pas conservé")])
def test_the_microphone_promises_for_adelia_and_for_nobody_else(locale, says, stale):
    listening = _catalog(locale)["agent"]["listening"]
    assert says in listening and stale not in listening


def test_the_dpia_dates_what_mistral_keeps():
    updates = DPIA.read_text(encoding="utf-8").split(
        "## 7. Actualizaciones posteriores al cierre")[-1]
    (row,) = [line for line in updates.splitlines() if "thirty (30) rolling days" in line]
    assert row.startswith("| 2026-12-15 |")
    for fact in ("el dictado", "las consultas", "`/v1/audio/transcriptions`", "ZDR",
                 "`professionals.retentionBody`"):
        assert fact in row, fact


def test_the_dpia_dates_the_dictation_and_says_the_audio_is_not_kept():
    updates = DPIA.read_text(encoding="utf-8").split(
        "## 7. Actualizaciones posteriores al cierre")[-1]
    (row,) = [line for line in updates.splitlines() if "`POST /agent/dictation`" in line]
    assert row.startswith("| 2026-12-14 |")
    assert "El audio del dictado no se guarda" in row
    for place in ("no se escribe en MinIO", "ni en la base de datos",
                  "ni en un fichero temporal", "no entra en ninguna copia"):
        assert place in row, place
    assert "Mistral AI (UE" in row
    # The clip is the old upload, and an audio sent through it is a document.
    assert "`source=web`" in row and "sin fecha de borrado" in row


#: The public demo has no account and keeps the browser's own recognition
#: (hooks/use-dictation): the one place where her voice goes to whoever makes the
#: browser. Its vendor is no processor of AdelIA's, so it is named after the list
#: and outside its count.
DEMO_MICROPHONE = {
    "es": ("el micro de la demo pública de la portada es el de tu navegador",
           "Google en Chrome, Apple en Safari", "a AdelIA le llega solo el texto"),
    "en": ("the microphone of the public demo on the home page is your browser's own",
           "Google for Chrome, Apple for Safari", "AdelIA only gets the text"),
    "fr": ("le micro de la démo publique de la page d’accueil est celui de ton navigateur",
           "Google pour Chrome, Apple pour Safari", "AdelIA ne reçoit que le texte"),
}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_policy_names_the_one_microphone_that_is_the_browsers(locale):
    body = _catalog(locale)["privacy"]["whereBody"]
    after_the_list = body[CLOSING[locale].search(body).end():]
    for phrase in DEMO_MICROPHONE[locale]:
        assert phrase in after_the_list, (locale, phrase)


def test_only_the_public_demo_uses_the_browsers_recognition():
    """Modo Consulta kept it one day after the DPIA called it an undeclared transfer
    (review of 2026-12-15). What the policy says of the demo alone is checked here
    against the code: a second file that asks for it has to be declared first."""
    web = REPO_ROOT / "apps" / "web"
    sources = [p for folder in ("app", "components", "hooks", "lib")
               for p in (web / folder).rglob("*.ts*")]
    asks = {p.relative_to(web).as_posix() for p in sources
            if re.search(r"\bwebkitSpeechRecognition\b", p.read_text(encoding="utf-8"))}
    assert asks == {"hooks/use-dictation.ts"}
    users = {p.relative_to(web).as_posix() for p in sources
             if '"@/hooks/use-dictation"' in p.read_text(encoding="utf-8")}
    assert users == {"components/demo-ask.tsx"}


def test_the_dpia_dates_the_single_microphone_and_the_limits_of_the_server():
    updates = DPIA.read_text(encoding="utf-8").split(
        "## 7. Actualizaciones posteriores al cierre")[-1]
    (row,) = [line for line in updates.splitlines() if "components/consulta-mode.tsx" in line]
    assert row.startswith("| 2026-12-15 |")
    for fact in ("2 MB", "150 segundos", "30 minutos", "5 minutos", "demo pública",
                 "grabar la consulta sigue siendo otra pantalla"):
        assert fact in row, fact


def test_the_dpia_dates_the_birth_data_and_says_where_it_is_kept():
    updates = DPIA.read_text(encoding="utf-8").split(
        "## 7. Actualizaciones posteriores al cierre")[-1]
    (row,) = [line for line in updates.splitlines() if "services/birth.py" in line]
    assert row.startswith("| 2026-12-14 |")
    for datum in ("peso, talla, perímetro craneal y semanas de gestación",
                  "`profiles.gestational_weeks`", "edad corregida hasta los 24 meses"):
        assert datum in row, datum
    # It adds no processor, and it leaves with the rest when she exports or deletes.
    assert "No hay ningún encargado nuevo" in row
    assert "`services/data_export.py`" in row and "el borrado de la cuenta" in row


@pytest.mark.parametrize("locale", LOCALES)
def test_the_landing_day_block_carries_its_own_medical_notice(locale):
    day = _catalog(locale)["home"]["day"]
    notice = day.get("disclaimer", "")
    assert NOT_A_SUBSTITUTE[locale] in notice
    # It names the emergency number the answer contract uses for ES and FR.
    assert "112" in notice
    # The 11px footnote under the CTA stays what it was: a statement about the data.
    assert notice != day["footnote"]


@pytest.mark.parametrize("locale", LOCALES)
def test_new_legal_prose_has_no_em_dash(locale):
    cat = _catalog(locale)
    for text in (
        cat["privacy"]["whereBody"],
        cat["professionals"]["whereBody"],
        cat["home"]["day"]["disclaimer"],
    ):
        assert "—" not in text
    assert "—" not in DPIA.read_text(encoding="utf-8").split("## 7. Actualizaciones")[-1]


#: What the AI usage counter adds up and what it never keeps (services/usage,
#: integrated 2026-11-08), per locale; and the count of "four numbers" that
#: stopped being the whole of what is counted.
USAGE_COUNTER = {
    "es": (["proveedor de IA", "tokens", "páginas", "segundos de audio",
            "no se guarda de quién es la llamada ni lo que decía"], "cuatro números agregados"),
    "en": (["AI provider", "tokens", "pages", "seconds of audio",
            "we keep neither whose call it was nor what it said"], "four aggregate numbers"),
    "fr": (["fournisseur d’IA", "tokens", "pages", "secondes d’audio",
            "on ne garde ni à qui est l’appel ni ce qu’il disait"], "quatre chiffres agrégés"),
}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_counters_section_declares_the_ai_usage_count(locale):
    privacy = _catalog(locale)["privacy"]
    says, stale = USAGE_COUNTER[locale]
    for phrase in says:
        assert phrase in privacy["countersBody"], (locale, phrase)
    assert stale not in privacy["whereBody"], locale


#: The clicks on our short links of the social networks (/r/<code>,
#: services/short_links, 2026-11-08): counted like a visit, per code, and the
#: counters section says so, and that the count says which post, not who.
SHORT_LINKS = {
    "es": ["adelia.godi.ai/r/", "qué publicación se abrió, no quién la abrió"],
    "en": ["adelia.godi.ai/r/", "which post was opened, not who opened it"],
    "fr": ["adelia.godi.ai/r/", "quelle publication a été ouverte, pas qui l’a ouverte"],
}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_counters_section_declares_the_short_link_clicks(locale):
    body = _catalog(locale)["privacy"]["countersBody"]
    for phrase in SHORT_LINKS[locale]:
        assert phrase in body, (locale, phrase)


#: How the counters section opens, per locale: (the claim it makes now, the one
#: it made before). "Four numbers a day" was the whole funnel (services/funnel)
#: until the short link clicks (#63) and the AI usage (#61) joined it, and the
#: same paragraph lists both further down, so the opening contradicted it.
COUNTERS_OPENING = {
    "es": ("contamos unos pocos números al día", "cuatro números al día"),
    "en": ("we count a few numbers a day", "four numbers a day"),
    "fr": ("on compte quelques chiffres par jour", "quatre chiffres par jour"),
}


@pytest.mark.parametrize("locale", LOCALES)
def test_the_counters_section_does_not_say_it_counts_only_four_numbers(locale):
    body = _catalog(locale)["privacy"]["countersBody"]
    says, stale = COUNTERS_OPENING[locale]
    assert stale not in body, locale
    assert says in body.split(":")[0], locale

