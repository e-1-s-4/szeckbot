"""Lightweight multi-language i18n dictionary for bot responses and UI labels."""

from __future__ import annotations

SUPPORTED_LOCALES: tuple[str, ...] = ("en", "es", "pt-BR", "fr", "de")

LOCALE_NAMES: dict[str, str] = {
    "en": "English",
    "es": "Español",
    "pt-BR": "Português (Brasil)",
    "fr": "Français",
    "de": "Deutsch",
}

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "language_updated": "Server language set to **{language}**.",
        "user_language_updated": "Personal language set to **{language}**.",
        "channel_not_allowed": "Music commands are restricted to designated bot channels.",
        "blocked_content": "Your request was blocked by this server's content filter.",
        "playing_now": "Playing Now",
        "added_to_queue": "Added to Queue",
        "paused": "Playback paused.",
        "resumed": "Playback resumed.",
        "skipped": "Skipped **{title}**.",
        "stopped": "Playback stopped and queue cleared.",
        "disconnected": "Left the voice channel.",
        "settings_updated": "Settings Updated",
    },
    "es": {
        "language_updated": "Idioma del servidor cambiado a **{language}**.",
        "user_language_updated": "Idioma personal cambiado a **{language}**.",
        "channel_not_allowed": "Los comandos de música están restringidos a los canales permitidos.",
        "blocked_content": "Tu solicitud fue bloqueada por el filtro de moderación del servidor.",
        "playing_now": "Reproduciendo ahora",
        "added_to_queue": "Añadido a la cola",
        "paused": "Reproducción en pausa.",
        "resumed": "Reproducción reanudada.",
        "skipped": "Se saltó **{title}**.",
        "stopped": "Reproducción detenida y cola vaciada.",
        "disconnected": "Se desconectó del canal de voz.",
        "settings_updated": "Configuración actualizada",
    },
    "pt-BR": {
        "language_updated": "Idioma do servidor definido para **{language}**.",
        "user_language_updated": "Idioma pessoal definido para **{language}**.",
        "channel_not_allowed": "Os comandos de música estão restritos aos canais permitidos.",
        "blocked_content": "Seu pedido foi bloqueado pelo filtro de moderação do servidor.",
        "playing_now": "Tocando agora",
        "added_to_queue": "Adicionado à fila",
        "paused": "Reprodução pausada.",
        "resumed": "Reprodução retomada.",
        "skipped": "Pulou **{title}**.",
        "stopped": "Reprodução parada e fila limpa.",
        "disconnected": "Saiu do canal de voz.",
        "settings_updated": "Configurações atualizadas",
    },
    "fr": {
        "language_updated": "Langue du serveur définie sur **{language}**.",
        "user_language_updated": "Langue personnelle définie sur **{language}**.",
        "channel_not_allowed": "Les commandes musicales sont limitées aux salons autorisés.",
        "blocked_content": "Votre requête a été bloquée par le filtre de modération du serveur.",
        "playing_now": "Lecture en cours",
        "added_to_queue": "Ajouté à la file",
        "paused": "Lecture en pause.",
        "resumed": "Lecture reprise.",
        "skipped": "**{title}** passé.",
        "stopped": "Lecture arrêtée et file vidée.",
        "disconnected": "Déconnecté du salon vocal.",
        "settings_updated": "Paramètres mis à jour",
    },
    "de": {
        "language_updated": "Serversprache auf **{language}** festgelegt.",
        "user_language_updated": "Persönliche Sprache auf **{language}** festgelegt.",
        "channel_not_allowed": "Musikbefehle sind auf freigegebene Textkanäle beschränkt.",
        "blocked_content": "Deine Anfrage wurde vom Moderationsfilter dieses Servers blockiert.",
        "playing_now": "Wird abgespielt",
        "added_to_queue": "Zur Warteschlange hinzugefügt",
        "paused": "Wiedergabe pausiert.",
        "resumed": "Wiedergabe fortgesetzt.",
        "skipped": "**{title}** übersprungen.",
        "stopped": "Wiedergabe gestoppt und Warteschlange geleert.",
        "disconnected": "Sprachkanal verlassen.",
        "settings_updated": "Einstellungen aktualisiert",
    },
}


def resolve_locale(*candidates: str | None) -> str:
    for cand in candidates:
        if not cand:
            continue
        norm = cand.strip()
        if norm in SUPPORTED_LOCALES:
            return norm
        lower = norm.lower()
        for supported in SUPPORTED_LOCALES:
            if lower == supported.lower() or lower.startswith(supported.split("-", 1)[0]):
                return supported
    return "en"


def translate(key: str, *, locale: str = "en", **kwargs: object) -> str:
    loc = resolve_locale(locale)
    template = MESSAGES.get(loc, MESSAGES["en"]).get(key) or MESSAGES["en"].get(key, key)
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template
