# -*- coding: utf-8 -*-
"""Piezas comunes: configuración, fuentes, IA (Claude/Gemini), guion y audio."""
import configparser
import html
import io
import json
import os
import re
import time
import unicodedata
from html.parser import HTMLParser

import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
DOCS = os.path.join(RAIZ, "docs")


# ------------------------------------------------------------------ config
def claves():
    c = {k: os.environ.get(k, "").strip() for k in
         ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "ELEVENLABS_API_KEY", "TELEGRAM_BOT_TOKEN")}
    faltan = [k for k, v in c.items() if not v and k != "GEMINI_API_KEY"]
    if faltan:
        raise SystemExit("Faltan secretos: " + ", ".join(faltan))
    return c


def ajustes():
    cp = configparser.ConfigParser()
    cp.read(os.path.join(RAIZ, "ajustes.ini"), encoding="utf-8")
    return cp


def leer_json(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return defecto


def guardar_json(ruta, datos):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


def slug(texto):
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return (re.sub(r"[^a-zA-Z0-9]+", "-", t).strip("-").lower()[:50]) or "episodio"


def extraer_json(texto):
    i, j = texto.find("{"), texto.rfind("}")
    if i == -1 or j == -1:
        raise ValueError("La respuesta no contiene JSON")
    return json.loads(texto[i:j + 1])


# ------------------------------------------------------------------ fuentes
class _Texto(HTMLParser):
    SALTA = ("script", "style", "nav", "header", "footer", "noscript")

    def __init__(self):
        super().__init__()
        self.partes, self._salta = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SALTA:
            self._salta += 1

    def handle_endtag(self, tag):
        if tag in self.SALTA and self._salta:
            self._salta -= 1
        if tag in ("p", "div", "li", "h1", "h2", "h3", "h4", "br", "tr"):
            self.partes.append("\n")

    def handle_data(self, data):
        if not self._salta:
            self.partes.append(data)


def html_a_texto(contenido):
    p = _Texto()
    p.feed(contenido)
    t = html.unescape("".join(p.partes))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()


def pdf_a_texto(datos):
    from pypdf import PdfReader
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(datos)).pages)


def cargar_fuente(url, limite=60000):
    r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0 EcoFinTaxPodcast"})
    r.raise_for_status()
    if "pdf" in r.headers.get("content-type", "").lower() or url.lower().endswith(".pdf"):
        texto = pdf_a_texto(r.content)
    else:
        r.encoding = r.apparent_encoding or r.encoding
        texto = html_a_texto(r.text)
    return texto[:limite]


def cargar_fuentes(urls, limite=60000):
    bloques, fallos = [], []
    for i, u in enumerate(urls, 1):
        try:
            bloques.append(f"--- FUENTE {i}: {u}\n{cargar_fuente(u, limite)}")
        except Exception as e:  # noqa: BLE001
            fallos.append(f"{u} ({e.__class__.__name__})")
    return "\n\n".join(bloques), fallos


# ------------------------------------------------------------------ IA
def claude(c, aj, system, prompt, max_tokens=8000, buscar_en=None):
    cuerpo = {"model": aj.get("modelos", "claude", fallback="claude-sonnet-5-5"), "max_tokens": max_tokens,
              "system": system, "messages": [{"role": "user", "content": prompt}]}
    if buscar_en is not None:
        herramienta = {"type": "web_search_20250305", "name": "web_search", "max_uses": 6}
        if buscar_en:
            herramienta["allowed_domains"] = buscar_en
        cuerpo["tools"] = [herramienta]
    for intento in range(3):
        r = requests.post("https://api.anthropic.com/v1/messages", json=cuerpo, timeout=600, headers={
            "x-api-key": c["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
            "content-type": "application/json"})
        if r.status_code == 200:
            return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
        if r.status_code in (429, 500, 529) and intento < 2:
            time.sleep(30)
            continue
        if buscar_en is not None and r.status_code == 400:
            cuerpo.pop("tools", None)  # si la búsqueda no está disponible, seguimos sin ella
            buscar_en = None
            continue
        raise RuntimeError(f"Claude {r.status_code}: {r.text[:300]}")
    raise RuntimeError("Claude no responde")


class ErrorGemini(Exception):
    pass


def gemini(c, modelo, prompt, buscar=True):
    cuerpo = {"contents": [{"parts": [{"text": prompt}]}]}
    if buscar:
        cuerpo["tools"] = [{"google_search": {}}]
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
                      headers={"x-goog-api-key": c["GEMINI_API_KEY"], "content-type": "application/json"},
                      json=cuerpo, timeout=300)
    if r.status_code != 200:
        raise ErrorGemini(f"{r.status_code} {modelo}")
    partes = r.json()["candidates"][0]["content"].get("parts", [])
    return "".join(p.get("text", "") for p in partes)


SYSTEM_GUION = """Eres guionista del podcast de EcoFinTax: fiscalidad, finanzas y economía "en idioma humano",
en español de España, para escuchar en el coche.

Contenido:
- Usa SOLO datos que estén en las FUENTES. Lo que no esté en las fuentes, no lo afirmes.
- Cada cifra, porcentaje, plazo o requisito debe poder rastrearse a una fuente. Lista en "fuentes" las normas o páginas usadas.
- Incluye al menos un ejemplo numérico sencillo y redondo.
- Cierra recordando que es información general y que cada caso conviene consultarlo con un asesor, y despide con "EcoFinTax".

Estilo (se va a ESCUCHAR):
- Frases cortas. Sin paréntesis, listas, abreviaturas raras ni artículos leídos tipo "68.1.b)": di "la Ley del IRPF".
- Cifras como se dicen: "un cuarenta por ciento", "tres mil euros", "dos mil veintiséis".
- Tono cercano, directo, con toque de humor suave. Nada de sonar a BOE.
- Primera frase: un gancho que diga por qué importa al oyente.
"""


def voces(aj):
    a = aj.get("voces", "nombre_a", fallback="Tony")
    b = aj.get("voces", "nombre_b", fallback="").strip()
    if b and aj.get("voces", "voice_id_b", fallback="").strip():
        return [a, b], (f"Formato: conversación natural entre {a} (presenta, pregunta lo que preguntaría el oyente "
                        f"y resume) y {b} (explica con ejemplos). Turnos cortos, que suene a charla real.")
    return [a], f"Formato: un único narrador, {a}, hablando al oyente de tú."


def escribir_guion(c, aj, tema, fuentes_txt, previo=None, notas=None, instruccion=None):
    minutos = aj.getint("episodio", "minutos", fallback=5)
    nombres, formato = voces(aj)
    prompt = (f"TEMA: {tema}\nDURACIÓN: unos {minutos} minutos, unas {minutos * 150} palabras.\n{formato}\n\n"
              'Devuelve SOLO un JSON: {"titulo": "...", "descripcion": "una o dos frases", "fuentes": ["..."], '
              f'"turnos": [{{"voz": "{nombres[0]}", "texto": "..."}}]}}. "voz" debe ser uno de: {", ".join(nombres)}.'
              f"\n\nFUENTES:\n{fuentes_txt or '(sin fuentes: usa solo conocimiento muy asentado y no des cifras dudosas)'}")
    if previo:
        prompt += "\n\nGUION ACTUAL:\n" + json.dumps(previo, ensure_ascii=False)
    if notas:
        prompt += ("\n\nOBSERVACIONES DEL REVISOR (otra IA). Corrige solo donde tenga razón según las fuentes:\n"
                   + json.dumps(notas, ensure_ascii=False))
    if instruccion:
        prompt += "\n\nCAMBIOS QUE PIDE EL EDITOR (prioritarios, aplícalos):\n" + instruccion
    return extraer_json(claude(c, aj, SYSTEM_GUION, prompt))


def revisar_guion(c, aj, guion, fuentes_txt):
    if not c.get("GEMINI_API_KEY"):
        return {"avisos": [], "sin_revision": True}
    prompt = ("Eres un asesor fiscal español muy exigente revisando el guion de un podcast antes de grabarlo. "
              "Comprueba CADA dato (cifras, porcentajes, plazos, requisitos, normas, fechas) contra las FUENTES y, "
              "si puedes, en fuentes oficiales (BOE, AEAT, Hacienda). Señala simplificaciones engañosas.\n"
              'Devuelve SOLO un JSON: {"avisos": [{"gravedad": "alta"|"media"|"baja", "frase": "texto exacto", '
              '"problema": "...", "correccion": "..."}]}. Si todo es correcto, avisos vacío.\n\n'
              "GUION:\n" + json.dumps(guion, ensure_ascii=False) + "\n\nFUENTES:\n" + (fuentes_txt or "(ninguna)"))
    principal = aj.get("modelos", "gemini", fallback="gemini-flash-latest")
    reserva = aj.get("modelos", "gemini_reserva", fallback="gemini-flash-lite-latest")
    for i, (modelo, buscar) in enumerate([(principal, True), (principal, False), (reserva, False)]):
        try:
            r = extraer_json(gemini(c, modelo, prompt, buscar))
            r["revisor"] = f"{modelo}{' + Google' if buscar else ''}"
            return r
        except ErrorGemini as e:
            if "429" in str(e) and i == 0:
                time.sleep(40)
        except (ValueError, KeyError, IndexError):
            pass
    return {"avisos": [], "sin_revision": True}


def producir_guion(c, aj, tema, fuentes_txt, previo=None, instruccion=None):
    """Claude escribe -> Gemini revisa -> si hay avisos serios, Claude corrige -> Gemini revisa otra vez."""
    guion = escribir_guion(c, aj, tema, fuentes_txt, previo=previo, instruccion=instruccion)
    rev = revisar_guion(c, aj, guion, fuentes_txt)
    serios = [a for a in rev.get("avisos", []) if a.get("gravedad") in ("alta", "media")]
    if serios:
        guion = escribir_guion(c, aj, tema, fuentes_txt, previo=guion, notas=serios)
        rev2 = revisar_guion(c, aj, guion, fuentes_txt)
        rev2["corregidos"] = len(serios)
        rev = rev2
    return guion, rev


# ------------------------------------------------------------------ audio
def pronunciacion():
    reglas = []
    ruta = os.path.join(RAIZ, "pronunciacion.txt")
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            for l in f:
                l = l.strip()
                if l and not l.startswith("#") and "=" in l:
                    a, b = l.split("=", 1)
                    reglas.append((a.strip(), b.strip()))
    return reglas


def creditos(c):
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription",
                         headers={"xi-api-key": c["ELEVENLABS_API_KEY"]}, timeout=30)
        if r.status_code == 200:
            d = r.json()
            return d.get("character_limit", 0) - d.get("character_count", 0)
    except requests.RequestException:
        pass
    return None


def generar_audio(c, aj, guion):
    nombres, _ = voces(aj)
    ids = {nombres[0]: aj.get("voces", "voice_id_a").strip()}
    if len(nombres) > 1:
        ids[nombres[1]] = aj.get("voces", "voice_id_b").strip()
    modelo = aj.get("modelos", "elevenlabs", fallback="eleven_multilingual_v2")
    reglas = pronunciacion()
    turnos = [t for t in guion["turnos"] if t.get("texto")]
    textos = []
    for t in turnos:
        x = t["texto"]
        for a, b in reglas:
            x = re.sub(r"\b" + re.escape(a) + r"\b", b, x)
        textos.append(x)
    trozos = []
    for i, (t, txt) in enumerate(zip(turnos, textos)):
        voz = ids.get(t["voz"]) or ids[nombres[0]]
        cuerpo = {"text": txt, "model_id": modelo}
        if modelo != "eleven_v3":
            if i > 0 and turnos[i - 1]["voz"] == t["voz"]:
                cuerpo["previous_text"] = textos[i - 1]
            if i + 1 < len(turnos) and turnos[i + 1]["voz"] == t["voz"]:
                cuerpo["next_text"] = textos[i + 1]
        for intento in range(3):
            r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voz}?output_format=mp3_44100_128",
                              headers={"xi-api-key": c["ELEVENLABS_API_KEY"], "content-type": "application/json"},
                              json=cuerpo, timeout=300)
            if r.status_code == 200:
                trozos.append(r.content)
                break
            if r.status_code in (429, 500, 503) and intento < 2:
                time.sleep(15)
                continue
            raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:300]}")
    return b"".join(trozos), sum(len(t) for t in textos)
