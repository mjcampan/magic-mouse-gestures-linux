"""Minimal translation table for every user-facing string.

English is the source language: literals stay readable in the code, and the table
maps them to Spanish. The active language comes from `MMGEST_LANG` when set,
otherwise from the session locale, so a Spanish desktop gets Spanish without any
configuration and the English wording never disappears from the code base.

Templates are translated *before* formatting, so a placeholder can move or repeat:

    tf("Saved (backup: {name})", name=path.name)
"""

from __future__ import annotations

import os

LANGUAGES = ("en", "es")

CATALOG_ES: dict[str, str] = {
    # -- window chrome ---------------------------------------------------
    "Apply": "Aplicar",
    "Reset to defaults": "Volver a los valores por defecto",
    "Restore last backup": "Restaurar la última copia",
    "Edit file manually": "Editar el archivo a mano",
    "Gestures": "Gestos",
    "Sensitivity": "Sensibilidad",
    "Calibrate": "Calibrar",
    "Status": "Estado",
    "Cancel": "Cancelar",
    "Continue": "Continuar",
    "Add": "Agregar",
    "Test": "Probar",
    # -- gestures page ---------------------------------------------------
    "Capture a key combination instead of typing codes. Two gestures must not "
    "press the same combination.":
        "Capturá una combinación de teclas en vez de escribir códigos. Dos gestos "
        "no pueden usar la misma combinación.",
    "Capture": "Capturar",
    "Change": "Cambiar",
    "Unbind this gesture": "Desasignar este gesto",
    "not bound": "sin asignar",
    "unbound": "sin asignar",
    "{title} now presses {keys}": "{title} ahora presiona {keys}",
    "Pressed {keys}": "Se presionó {keys}",
    "Failed: {detail}": "Falló: {detail}",
    "Conflicts": "Conflictos",
    "none": "ninguno",
    "Add a gesture": "Agregar un gesto",
    "Bind another finger count or direction": "Asigná otro número de dedos o dirección",
    "Kind": "Tipo",
    "Fingers": "Dedos",
    "Direction": "Dirección",
    "Double tap": "Doble toque",
    "Triple tap": "Triple toque",
    "Swipe": "Swipe",
    "left": "izquierda",
    "right": "derecha",
    "up": "arriba",
    "down": "abajo",
    "{title} already exists": "{title} ya existe",
    # -- key capture dialog ---------------------------------------------
    "Capture for {title}": "Captura para {title}",
    "Press the key combination now": "Presioná la combinación de teclas",
    "Modifiers are captured as you hold them. Esc cancels.":
        "Los modificadores se capturan mientras los mantenés apretados. Esc cancela.",
    "Press the key combination now…": "Presioná la combinación de teclas…",
    "{name} has no input-event code yet": "Todavía no hay código de entrada para {name}",
    "GNOME grabs Super combinations such as Super+A before the window sees them, "
    "so choose those here.":
        "GNOME se queda con las combinaciones con Super como Super+A antes de que "
        "la ventana las reciba, así que elegilas acá.",
    "Use this combination": "Usar esta combinación",
    "modifiers only": "solo modificadores",
    # -- sensitivity page ------------------------------------------------
    "Ranges, defaults and hints come from the daemon's own limits. Use Calibrate "
    "to see the effect on your hardware.":
        "Rangos, valores por defecto y recomendaciones salen de los límites del "
        "propio daemon. Usá Calibrar para ver el efecto en tu hardware.",
    "{range} {unit} · default {default} · raise when {raise_when}; lower when "
    "{lower_when}":
        "{range} {unit} · por defecto {default} · subilo cuando {raise_when}; bajalo "
        "cuando {lower_when}",
    # -- calibrate page --------------------------------------------------
    "Reads the mouse read-only while the daemon keeps working. Perform a gesture "
    "and watch the numbers against the current thresholds.":
        "Lee el mouse en modo lectura mientras el daemon sigue funcionando. Hacé un "
        "gesto y mirá los números contra los umbrales actuales.",
    "Live reading": "Lectura en vivo",
    "Nothing is pressed while calibrating": "No se presiona ninguna tecla mientras calibra",
    "Fingers on the surface": "Dedos apoyados",
    "Travel (fraction of the surface)": "Recorrido (fracción de la superficie)",
    "Contact duration": "Duración del contacto",
    "Would be recognised as": "Se reconocería como",
    "{travel} of {threshold} needed": "{travel} de {threshold} necesarios",
    "{travel} of {threshold} needed — over the threshold":
        "{travel} de {threshold} necesarios — supera el umbral",
    "{ms} ms": "{ms} ms",
    "The mouse went away; stop and retry.": "El mouse se desconectó; detené y reintentá.",
    # -- status page -----------------------------------------------------
    "Daemon": "Daemon",
    "Key dispatcher": "Despachador de teclas",
    "Configuration": "Configuración",
    "Language": "Idioma",
    "Backups": "Copias de respaldo",
    "Mouse": "Mouse",
    "any Apple Magic Mouse": "cualquier Apple Magic Mouse",
    "Recent log": "Registro reciente",
    "Last lines": "Últimas líneas",
    "no log lines": "sin líneas de registro",
    "enabled": "habilitado",
    "disabled": "deshabilitado",
    "invalid configuration: {error}": "configuración inválida: {error}",
    # -- dialogs and toasts ----------------------------------------------
    "Invalid configuration": "Configuración inválida",
    "Could not write the file": "No se pudo escribir el archivo",
    "Saved and the daemon restarted": "Guardado y el daemon se reinició",
    "Saved and the daemon restarted (backup: {name})":
        "Guardado y el daemon se reinició (copia: {name})",
    "Saved, but the daemon did not restart": "Se guardó, pero el daemon no se reinició",
    "Restart": "Reiniciar",
    "Restart mmgest.service": "Reiniciar mmgest.service",
    "Daemon restarted": "Daemon reiniciado",
    "The daemon did not restart": "El daemon no se reinició",
    "Reset every value?": "¿Volver todo a los valores por defecto?",
    "Thresholds and bindings return to their defaults.":
        "Los umbrales y las asignaciones vuelven a sus valores por defecto.",
    "Defaults restored — press Apply to write them":
        "Valores por defecto restaurados — presioná Aplicar para escribirlos",
    "There are no backups yet": "Todavía no hay copias de respaldo",
    "Could not restore": "No se pudo restaurar",
    "Restored {name}": "Restaurado {name}",
    "Restore the last backup?": "¿Restaurar la última copia?",
    "{name} will replace the current configuration and the daemon will restart.":
        "{name} va a reemplazar la configuración actual y el daemon se va a reiniciar.",
    # -- knob metadata ---------------------------------------------------
    "Tap travel": "Recorrido del toque",
    "Tap duration": "Duración del toque",
    "Double-tap gap": "Pausa entre toques",
    "Tap grouping window": "Ventana de agrupación de toques",
    "Fingers per swipe": "Dedos por swipe",
    "Swipe distance": "Distancia del swipe",
    "Swipe axis dominance": "Dominancia de eje del swipe",
    "Swipe start window": "Ventana de inicio del swipe",
    "Stale contact timeout": "Timeout de contactos fantasma",
    "ms": "ms",
    "fraction of the surface": "fracción de la superficie",
    "fingers": "dedos",
    "ratio": "proporción",
    "taps are being dropped": "se te escapan toques",
    "a small movement counts as a tap": "un movimiento chico cuenta como toque",
    "slow taps are ignored": "tus toques lentos no se registran",
    "long touches count as taps": "un toque largo cuenta como toque",
    "your double taps are slow": "tus dobles toques son pausados",
    "two separate taps trigger": "dos toques separados se encadenan",
    "both fingers of a two-finger tap should count as one":
        "los dos dedos de un toque con dos dedos deberían contar como uno",
    "fingers lifting apart split a tap": "dedos que se levantan separados parten un toque",
    "swipes are hard to trigger": "te cuesta disparar los swipes",
    "you want swipes with fewer fingers": "querés swipes con menos dedos",
    "swipes fire while scrolling": "los swipes disparan mientras scrolleás",
    "swipes feel unresponsive": "los swipes no responden",
    "diagonal movements fire as swipes": "un movimiento diagonal dispara como swipe",
    "near-horizontal swipes miss": "los swipes casi horizontales no se registran",
    "your fingers land slowly": "tus dedos aterrizan lentos",
    "a stray contact during a scroll becomes a swipe":
        "un dedo que roza durante el scroll se vuelve swipe",
    "the mouse sleeps mid-touch often": "el mouse se duerme seguido a mitad de un toque",
    "gestures stop after a silent gap": "los gestos se cortan tras un silencio",
    # -- gesture titles and hints ---------------------------------------
    "Double tap, 1 finger": "Doble toque, 1 dedo",
    "Double tap, {n} fingers": "Doble toque, {n} dedos",
    "Triple tap, 1 finger": "Triple toque, 1 dedo",
    "Triple tap, {n} fingers": "Triple toque, {n} dedos",
    "Swipe {n} finger {direction}": "Swipe de {n} dedo hacia {direction}",
    "Swipe {n} fingers {direction}": "Swipe de {n} dedos hacia {direction}",
    "Tap the surface twice with {n} finger without dragging.":
        "Tocá la superficie dos veces con {n} dedo, sin arrastrar.",
    "Tap the surface twice with {n} fingers without dragging.":
        "Tocá la superficie dos veces con {n} dedos, sin arrastrar.",
    "Tap the surface three times with {n} finger without dragging.":
        "Tocá la superficie tres veces con {n} dedo, sin arrastrar.",
    "Tap the surface three times with {n} fingers without dragging.":
        "Tocá la superficie tres veces con {n} dedos, sin arrastrar.",
    "Land {n} fingers together and slide them {direction}, at least the configured "
    "fraction of the surface, mostly along one axis.":
        "Apoyá {n} dedos juntos y deslizalos hacia {direction}, al menos la fracción "
        "de superficie configurada y casi sobre un solo eje.",
    "{left} and {right} both press {keys}": "{left} y {right} usan la misma combinación: {keys}",
    "{title}: unreadable key combination {spec}":
        "{title}: combinación de teclas ilegible {spec}",
}


def _detect_language() -> str:
    forced = os.environ.get("MMGEST_LANG", "").strip().lower()
    if forced[:2] in LANGUAGES:
        return forced[:2]
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(variable, "")
        if value[:2].lower() in LANGUAGES:
            return value[:2].lower()
    return "en"


LANGUAGE = _detect_language()

USER_LANGUAGE = LANGUAGE  # alias kept explicit for tests


def set_language(language: str) -> None:
    """Force a language (used by tests and by --lang on the command line)."""
    global LANGUAGE
    language = language[:2].lower()
    if language not in LANGUAGES:
        raise ValueError(f"unsupported language: {language}")
    LANGUAGE = language


def T(text: str) -> str:
    """Translate one literal, leaving it untouched when there is no translation."""
    if LANGUAGE == "es":
        return CATALOG_ES.get(text, text)
    return text


def tf(template: str, **values: object) -> str:
    """Translate a template, then format it with the given values."""
    return T(template).format(**values)


def language_name() -> str:
    return {"es": "español", "en": "English"}.get(LANGUAGE, LANGUAGE)
