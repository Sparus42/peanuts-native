"""The game's language (DM_LANG): the system's language by default, as the Android app follows the phone's (GameLanguage.java), mapped to the console's codes
as the host maps DM_LANG (hle_oe.c dm_lang_code), then fitted to the languages the game has (its NACP's SupportedLanguageFlag), as the console does.
`"language": "<code>"` in settings.json (for every game, or under a game's title ID) picks one instead; a DM_LANG line of a game's "env" still wins."""
import os

# the NACP's SupportedLanguageFlag order (bit i), Nacp.LANGUAGES
NACP_LANGUAGES = ['en-US', 'en-GB', 'ja', 'fr', 'de', 'es-419', 'es', 'it', 'nl', 'fr-CA', 'pt', 'ru', 'ko', 'zh-Hant', 'zh-Hans', 'pt-BR']
CODES = NACP_LANGUAGES + ['pl', 'th']


def code(tag):
    """The console's code for a POSIX locale or BCP-47 tag ('fr_FR.UTF-8', 'zh-Hant-TW'), None when the console has no such language (or 'C' / 'POSIX')"""
    if not tag:
        return None
    t = tag.split('.', 1)[0].split('@', 1)[0].replace('_', '-')
    p = t.split('-')
    lang, script, region = p[0].lower(), '', ''
    for s in p[1:]:
        if len(s) == 4 and not script and not region:
            script = s.lower()
        elif len(s) in (2, 3) and not region:
            region = s.lower()
    if lang == 'ja':
        return 'ja'
    if lang == 'en':
        return 'en-US' if region in ('', 'us', 'ca', 'ph') else 'en-GB'
    if lang == 'fr':
        return 'fr-CA' if region == 'ca' else 'fr'
    if lang == 'es':
        return 'es' if region in ('', 'es') else 'es-419'
    if lang == 'pt':
        return 'pt-BR' if region == 'br' else 'pt'
    if lang == 'zh':
        return 'zh-Hant' if script == 'hant' or (not script and region in ('tw', 'hk', 'mo')) else 'zh-Hans'
    if lang in ('de', 'it', 'nl', 'ru', 'ko', 'pl', 'th'):
        return lang
    return None


def system_tag(environ=None):
    """The session's language: LC_ALL, else LC_MESSAGES, else LANG (what Steam passes on to a game it starts)"""
    e = os.environ if environ is None else environ
    for k in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        if e.get(k):
            return e[k]
    return None


def supported(c, flags):
    """The language the console hands a game for a wanted one: the code when the game has it, else the same language's other variant (en-US -> en-GB),
    else the game's first language. flags 0 (not known) and codes outside the NACP's sixteen (pl, th) come back as they are"""
    if c is None or not flags or c not in NACP_LANGUAGES or flags >> NACP_LANGUAGES.index(c) & 1:
        return c
    base = c.split('-', 1)[0]
    for i, l in enumerate(NACP_LANGUAGES):
        if flags >> i & 1 and l.split('-', 1)[0] == base:
            return l
    for i, l in enumerate(NACP_LANGUAGES):
        if flags >> i & 1:
            return l
    return c


def choose(choice, tag, flags):
    """DM_LANG's value: the chosen code, else the system's; None leaves the host's default (en-US) when neither is a console language and the game's
    languages are not known"""
    want = choice if choice in CODES else code(tag)
    if want is None and flags:
        want = 'en-US'   # the host's default must fit the game too (Xenoblade Chronicles 3's European release has no American English)
    return supported(want, flags)
