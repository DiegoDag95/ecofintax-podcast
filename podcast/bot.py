# -*- coding: utf-8 -*-
"""
Orquestador.
  python -m podcast.bot diario  -> busca novedades (BOE, AEAT, ideas) y te manda un borrador por Telegram
  python -m podcast.bot poll    -> lee Telegram: aprobar, corregir, rehacer, pedir temas
  python -m podcast.bot cola    -> guiones terminados con Claude (carpeta cola/): Gemini verifica y, si está ok, publica
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import traceback
import uuid
from zoneinfo import ZoneInfo

import requests

from . import core, feed, voz
from .telegram import Telegram, esc, trocear

MADRID = ZoneInfo("Europe/Madrid")
ESTADO = os.path.join(core.DATA, "estado.json")
BORR = os.path.join(core.DATA, "borradores")
MSGS = os.path.join(core.DATA, "mensajes")
URL_RE = re.compile(r"https?://\S+")

AYUDA = ("<b>EcoFinTax Podcast</b> 🎙️\n\n"
         "Cada mañana (lunes a sábado) reviso el BOE, la AEAT y tu lista de ideas y te mando un guion.\n\n"
         "<b>Qué puedes hacer:</b>\n"
         "• Escríbeme o mándame una nota de voz con cualquier tema (y si quieres, enlaces) → te preparo un episodio.\n"
         "• Responde a un guion (por escrito o con audio) con lo que quieras cambiar → lo corrijo.\n"
         "• /idea texto → lo guardo para días sin novedades.\n"
         "• /ideas → ver la lista de ideas.\n"
         "• /feed → enlace del feed para tu app de podcasts.\n"
         "• /creditos → créditos de voz que te quedan.\n\n"
         "Los guiones se trabajan con Claude; aquí te aviso y me puedes mandar ideas por voz.")


def ahora():
    return dt.datetime.now(MADRID)


def estado():
    return core.leer_json(ESTADO, {"offset": 0, "chat_id": None, "historial": []})


def recordar_mensaje(mensaje_id, bid):
    os.makedirs(MSGS, exist_ok=True)
    with open(os.path.join(MSGS, str(mensaje_id)), "w", encoding="utf-8") as f:
        f.write(bid)


def borrador_de_mensaje(mensaje_id):
    ruta = os.path.join(MSGS, str(mensaje_id))
    if os.path.exists(ruta):
        return open(ruta, encoding="utf-8").read().strip()
    return estado().get("mensajes", {}).get(str(mensaje_id))


# ------------------------------------------------------------------ borradores
def nuevo_borrador(c, aj, tg, chat, tema, urls, origen):
    tg.enviar(chat, f"✍️ Preparando episodio: <b>{esc(tema)}</b>\nClaude escribe, Gemini revisa… (2-4 min)")
    limite = aj.getint("episodio", "max_caracteres_por_fuente", fallback=60000)
    if not urls:
        urls = buscar_fuentes(c, aj, tema)
    fuentes_txt, fallos = core.cargar_fuentes(urls, limite)
    guion, rev = core.producir_guion(c, aj, tema, fuentes_txt)
    b = {"id": ahora().strftime("%Y%m%d-%H%M") + "-" + uuid.uuid4().hex[:4], "tema": tema, "urls": urls,
         "origen": origen, "creado": ahora().isoformat(), "version": 1, "estado": "pendiente",
         "guion": guion, "revision": rev, "fallos_fuentes": fallos}
    guardar_borrador(b, fuentes_txt)
    if revisar_en_claude(aj):
        avisar_borrador(tg, chat, b)
    else:
        mostrar_borrador(tg, chat, b)
    return b


def buscar_fuentes(c, aj, tema):
    """Si el tema llega sin enlaces, Claude busca páginas oficiales concretas para escribir a partir de ellas."""
    try:
        r = core.extraer_json(core.claude(
            c, aj, "Eres documentalista fiscal. Buscas fuentes oficiales españolas concretas y vigentes.",
            f"TEMA: {tema}\nBusca de 2 a 4 páginas oficiales concretas (BOE, Agencia Tributaria, Hacienda, Seguridad "
            'Social) que expliquen este tema con la normativa vigente hoy. Devuelve SOLO un JSON: {"urls": ["..."]}',
            max_tokens=1500, buscar_en=["boe.es", "agenciatributaria.gob.es", "hacienda.gob.es", "seg-social.es",
                                        "lamoncloa.gob.es"]))
        return [u for u in r.get("urls", []) if u.startswith("http")][:4]
    except Exception:  # noqa: BLE001
        return []


def guardar_borrador(b, fuentes_txt=None):
    core.guardar_json(os.path.join(BORR, b["id"] + ".json"), b)
    if fuentes_txt is not None:
        with open(os.path.join(BORR, b["id"] + ".fuentes.txt"), "w", encoding="utf-8") as f:
            f.write(fuentes_txt)


def cargar_borrador(bid):
    b = core.leer_json(os.path.join(BORR, bid + ".json"), None)
    ruta = os.path.join(BORR, bid + ".fuentes.txt")
    fuentes = open(ruta, encoding="utf-8").read() if os.path.exists(ruta) else ""
    return b, fuentes


def mostrar_borrador(tg, chat, b):
    g, rev = b["guion"], b["revision"]
    texto = "\n\n".join(f"<b>{esc(t['voz'])}:</b> {esc(t['texto'])}" for t in g["turnos"])
    palabras = sum(len(t["texto"].split()) for t in g["turnos"])
    cab = (f"📝 <b>{esc(g.get('titulo'))}</b>  (v{b['version']}, ~{max(1, round(palabras / 150))} min)\n"
           f"<i>{esc(g.get('descripcion'))}</i>\n\n")
    ids = []
    for i, trozo in enumerate(trocear(cab + texto)):
        ids.append(tg.enviar(chat, trozo)["message_id"])
    avisos = rev.get("avisos", [])
    if rev.get("sin_revision"):
        r = "⚠️ <b>Gemini no ha podido revisar.</b> Comprueba tú las cifras."
    elif not avisos:
        r = f"✅ Revisión ({esc(rev.get('revisor', 'Gemini'))}): sin problemas."
    else:
        r = f"🔎 Revisión ({esc(rev.get('revisor', 'Gemini'))}): {len(avisos)} aviso(s)\n" + "\n".join(
            f"• [{esc(a.get('gravedad', '?'))}] «{esc(a.get('frase', ''))[:120]}» → {esc(a.get('problema', ''))}"
            for a in avisos[:6])
    if rev.get("corregidos"):
        r = f"🛠️ Claude ya corrigió {rev['corregidos']} aviso(s) del revisor.\n" + r
    fuentes = "\n".join(f"• {esc(f)}" for f in g.get("fuentes", [])[:6])
    if b.get("fallos_fuentes"):
        fuentes += "\n⚠️ No pude leer: " + esc(", ".join(b["fallos_fuentes"]))
    pie = (f"{r}\n\n<b>Fuentes</b>\n{fuentes}\n\n"
           "Para cambiar algo, <b>responde a este mensaje</b> diciendo qué.")
    botones = [[{"text": "✅ Aprobar y publicar", "callback_data": f"ok:{b['id']}"}],
               [{"text": "🔁 Rehacer", "callback_data": f"redo:{b['id']}"},
                {"text": "🗑️ Descartar", "callback_data": f"del:{b['id']}"}]]
    ids.append(tg.enviar(chat, pie, botones)["message_id"])
    for m in ids:
        recordar_mensaje(m, b["id"])


def corregir(c, aj, tg, chat, bid, instruccion):
    b, fuentes = cargar_borrador(bid)
    if not b or b["estado"] != "pendiente":
        tg.enviar(chat, "Ese guion ya no está pendiente.")
        return
    tg.enviar(chat, "🛠️ Aplicando tus cambios…")
    b["guion"], b["revision"] = core.producir_guion(c, aj, b["tema"], fuentes, previo=b["guion"],
                                                    instruccion=instruccion)
    b["version"] += 1
    guardar_borrador(b)
    mostrar_borrador(tg, chat, b)


def rehacer(c, aj, tg, chat, bid):
    b, fuentes = cargar_borrador(bid)
    if not b or b["estado"] != "pendiente":
        return
    tg.enviar(chat, "🔁 Lo rehago desde cero…")
    b["guion"], b["revision"] = core.producir_guion(c, aj, b["tema"], fuentes)
    b["version"] += 1
    guardar_borrador(b)
    mostrar_borrador(tg, chat, b)


def publicar(c, aj, tg, chat, bid):
    b, _ = cargar_borrador(bid)
    if not b or b["estado"] != "pendiente":
        tg.enviar(chat, "Ese guion ya estaba publicado o descartado.")
        return
    caracteres = sum(len(t["texto"]) for t in b["guion"]["turnos"])
    quedan = core.creditos(c)
    if quedan is not None and quedan < caracteres:
        tg.enviar(chat, f"⛔ No hay créditos de voz suficientes: hacen falta ~{caracteres:,} y quedan {quedan:,}. "
                        "Amplía el plan de ElevenLabs y vuelve a pulsar Aprobar.".replace(",", "."))
        return
    tg.enviar(chat, "🎙️ Grabando las voces… (1-3 min)")
    mp3, usados = core.generar_audio(c, aj, b["guion"])
    nombre = f"{b['id']}-{core.slug(b['guion']['titulo'])}.mp3"
    os.makedirs(os.path.join(core.DOCS, "audio"), exist_ok=True)
    with open(os.path.join(core.DOCS, "audio", nombre), "wb") as f:
        f.write(mp3)
    eps = core.leer_json(os.path.join(core.DATA, "episodios.json"), [])
    eps.append({"id": b["id"], "titulo": b["guion"]["titulo"], "descripcion": b["guion"].get("descripcion", ""),
                "archivo": nombre, "bytes": len(mp3), "segundos": int(len(mp3) * 8 / 128000),
                "fecha": ahora().isoformat(timespec="seconds"), "fuentes": b["guion"].get("fuentes", [])})
    core.guardar_json(os.path.join(core.DATA, "episodios.json"), eps)
    url = feed.construir()
    b["estado"] = "publicado"
    guardar_borrador(b)
    st = estado()
    st["historial"] = (st.get("historial", []) + [{"tema": b["tema"], "titulo": b["guion"]["titulo"],
                                                    "urls": b["urls"], "fecha": ahora().date().isoformat()}])[-60:]
    core.guardar_json(ESTADO, st)
    tg.enviar_audio(chat, mp3, b["guion"]["titulo"], nombre=nombre)
    quedan = core.creditos(c)
    extra = f"\nCréditos de voz restantes: {quedan:,}".replace(",", ".") if quedan is not None else ""
    tg.enviar(chat, f"✅ Publicado. Aparecerá en tu app de podcasts en unos minutos.\nFeed: {esc(url)}{extra}")


# ------------------------------------------------------------------ cola (guiones trabajados con Claude)
COLA = os.path.join(core.RAIZ, "cola")


def procesar_cola(c, aj, tg, chat):
    """Cada archivo cola/*.json es un guion terminado en una conversación con Claude.
    Gemini lo verifica; si no hay avisos altos o medios, se publica. Si los hay, se devuelve con los avisos."""
    if not os.path.isdir(COLA):
        return
    for nombre in sorted(os.listdir(COLA)):
        if not nombre.endswith(".json"):
            continue
        ruta = os.path.join(COLA, nombre)
        pet = core.leer_json(ruta, None)
        if not pet or pet.get("estado") not in (None, "", "lanzar"):
            continue
        guion = pet["guion"]
        urls = pet.get("urls", [])
        fuentes_txt = pet.get("fuentes_texto") or ""
        if pet.get("borrador"):
            _, fuentes_txt_b = cargar_borrador(pet["borrador"])
            fuentes_txt = fuentes_txt or fuentes_txt_b
        if urls:
            extra, _ = core.cargar_fuentes(urls, aj.getint("episodio", "max_caracteres_por_fuente", fallback=60000))
            fuentes_txt = (fuentes_txt + "\n\n" + extra).strip()
        rev = core.revisar_guion(c, aj, guion, fuentes_txt)
        serios = [a for a in rev.get("avisos", []) if a.get("gravedad") in ("alta", "media")]
        pet["revision"] = rev
        pet["revisado"] = ahora().isoformat(timespec="seconds")
        if rev.get("sin_revision") or serios:
            pet["estado"] = "devuelto"
            core.guardar_json(ruta, pet)
            motivo = ("Gemini no ha podido revisarlo" if rev.get("sin_revision")
                      else f"Gemini ha encontrado {len(serios)} aviso(s) importante(s)")
            tg.enviar(chat, f"↩️ <b>{esc(guion.get('titulo'))}</b>\n{motivo}. No lo publico: "
                            "ábrelo en Claude y lo repasamos.\n\n" + "\n".join(
                                f"• [{esc(a.get('gravedad'))}] «{esc(a.get('frase', ''))[:120]}» → {esc(a.get('problema', ''))}"
                                for a in serios[:6]))
            continue
        bid = pet.get("id") or (ahora().strftime("%Y%m%d-%H%M") + "-" + uuid.uuid4().hex[:4])
        b = {"id": bid, "tema": pet.get("tema") or guion.get("titulo", ""), "urls": urls, "origen": "claude",
             "creado": ahora().isoformat(), "version": 1, "estado": "pendiente", "guion": guion,
             "revision": rev, "fallos_fuentes": []}
        guardar_borrador(b, fuentes_txt)
        tg.enviar(chat, f"✅ Gemini da el visto bueno a <b>{esc(guion.get('titulo'))}</b>. Lo grabo y publico…")
        publicar(c, aj, tg, chat, bid)
        pet["estado"] = "publicado"
        pet["episodio"] = bid
        os.makedirs(os.path.join(COLA, "hecho"), exist_ok=True)
        core.guardar_json(os.path.join(COLA, "hecho", nombre), pet)
        os.remove(ruta)


def revisar_en_claude(aj):
    return aj.get("flujo", "revision", fallback="claude").strip().lower() == "claude"


def avisar_borrador(tg, chat, b):
    """Aviso corto en Telegram: el guion se trabaja en Claude."""
    g = b["guion"]
    puntos = g.get("plan") or []
    tg.enviar(chat, f"📝 <b>Borrador listo:</b> {esc(g.get('titulo'))}\n<i>{esc(g.get('descripcion'))}</i>\n"
              + ("\n".join(f"• {esc(p)}" for p in puntos[:5]) + "\n" if puntos else "")
              + f"\nÁbrelo en Claude y dile: «vamos con el borrador {b['id']}».")


# ------------------------------------------------------------------ diario
def candidatos_boe(fecha):
    url = f"https://www.boe.es/datosabiertos/api/boe/sumario/{fecha:%Y%m%d}"
    r = requests.get(url, headers={"Accept": "application/json"}, timeout=60)
    if r.status_code != 200:
        return []
    claves_ = re.compile(r"tribut|impuesto|fiscal|IVA|IRPF|Sociedades|Hacienda|Agencia Estatal de Administraci|"
                         r"aduan|deducci|Real Decreto-ley|Seguridad Social|cotizaci", re.I)
    out = []

    def recorrer(nodo, seccion="", depto=""):
        if isinstance(nodo, list):
            for n in nodo:
                recorrer(n, seccion, depto)
            return
        if not isinstance(nodo, dict):
            return
        if "identificador" in nodo and "titulo" in nodo:
            if seccion in ("1", "3") and (claves_.search(nodo["titulo"]) or "HACIENDA" in depto.upper()):
                web = nodo.get("url_html")
                web = web.get("texto") if isinstance(web, dict) else web
                out.append({"id": nodo["identificador"], "titulo": nodo["titulo"], "departamento": depto,
                            "url": web or f"https://www.boe.es/diario_boe/txt.php?id={nodo['identificador']}"})
            return
        if "departamento" in nodo:
            seccion = str(nodo.get("codigo", seccion))
        elif "codigo" in nodo and "nombre" in nodo and ("epigrafe" in nodo or "item" in nodo):
            depto = nodo["nombre"]
        for v in nodo.values():
            if isinstance(v, (dict, list)):
                recorrer(v, seccion, depto)

    recorrer(r.json().get("data", {}))
    return out[:40]


SYSTEM_EDITOR = """Eres el editor del podcast de EcoFinTax (fiscalidad y finanzas para personas normales, autónomos y pymes en España).
Cada mañana decides el tema del episodio del día. Prioridad:
1) Novedades fiscales/financieras publicadas en las últimas 48 horas que afecten a mucha gente (BOE, Agencia Tributaria, Hacienda).
2) Plazos o campañas de Hacienda que estén a punto de vencer.
3) Si no hay nada relevante, una idea de la lista de ideas.
No repitas temas del historial reciente. Las fuentes deben ser URLs oficiales concretas (boe.es, agenciatributaria.gob.es, hacienda.gob.es) cuando sea actualidad.
Devuelve SOLO un JSON: {"tema": "...", "urls": ["..."], "motivo": "una frase", "idea_usada": "texto exacto de la idea o vacío", "otras": ["otros temas que podrían valer otro día"]}."""


def diario(c, aj, tg, chat):
    hoy = ahora()
    boe = candidatos_boe(hoy.date())
    ideas = leer_ideas()
    st = estado()
    prompt = (f"HOY: {hoy:%A %d/%m/%Y}\n\nCANDIDATOS DEL BOE DE HOY:\n"
              + ("\n".join(f"- {x['titulo']} ({x['departamento']}) {x['url']}" for x in boe) or "(ninguno)")
              + "\n\nBusca también novedades de la Agencia Tributaria y Hacienda de las últimas 48 horas.\n\n"
              "LISTA DE IDEAS:\n" + ("\n".join(f"- {i}" for i in ideas) or "(vacía)")
              + "\n\nHISTORIAL RECIENTE:\n" + "\n".join(f"- {h['fecha']}: {h['titulo']}" for h in st.get("historial", [])[-20:]))
    eleccion = core.extraer_json(core.claude(c, aj, SYSTEM_EDITOR, prompt, max_tokens=3000,
                                             buscar_en=["agenciatributaria.gob.es", "hacienda.gob.es", "boe.es",
                                                        "lamoncloa.gob.es", "seg-social.es"]))
    tema = (eleccion.get("tema") or "").strip()
    if not tema:
        tg.enviar(chat, "☕ Hoy no he encontrado nada que merezca episodio. Mándame un tema si quieres uno.")
        return
    if eleccion.get("idea_usada"):
        guardar_ideas([i for i in ideas if i.strip() != eleccion["idea_usada"].strip()])
    otras = eleccion.get("otras") or []
    tg.enviar(chat, f"☀️ <b>Buenos días.</b> Tema de hoy: {esc(tema)}\n<i>{esc(eleccion.get('motivo', ''))}</i>"
              + ("\n\nOtros posibles: " + esc("; ".join(otras[:3])) if otras else ""))
    nuevo_borrador(c, aj, tg, chat, tema, eleccion.get("urls") or [], "diario")


# ------------------------------------------------------------------ ideas
RUTA_IDEAS = os.path.join(core.RAIZ, "ideas.txt")


def leer_ideas():
    if not os.path.exists(RUTA_IDEAS):
        return []
    with open(RUTA_IDEAS, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def guardar_ideas(ideas):
    with open(RUTA_IDEAS, "w", encoding="utf-8") as f:
        f.write("# Una idea por línea. El bot las usa los días sin novedades.\n" + "\n".join(ideas) + "\n")


# ------------------------------------------------------------------ poll
def poll(c, aj, tg):
    st = estado()
    try:
        pend = tg.actualizaciones(st.get("offset", 0))
    except RuntimeError as e:
        if "webhook" in str(e).lower() or "409" in str(e) or "Conflict" in str(e):
            print("Webhook activo: no hace falta leer Telegram por sondeo.")
            return
        raise
    for u in pend:
        st = estado()
        st["offset"] = u["update_id"] + 1
        core.guardar_json(ESTADO, st)
        try:
            atender(c, aj, tg, u)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            chat = estado().get("chat_id")
            if chat:
                tg.enviar(chat, f"❌ Algo ha fallado: {esc(str(e))[:500]}")


def atender(c, aj, tg, u):
    st = estado()
    if "callback_query" in u:
        q = u["callback_query"]
        chat = q["message"]["chat"]["id"]
        if chat != st.get("chat_id"):
            return
        tg.responder_boton(q["id"], "Recibido")
        accion, bid = q["data"].split(":", 1)
        tg.quitar_botones(chat, q["message"]["message_id"])
        if accion == "ok":
            publicar(c, aj, tg, chat, bid)
        elif accion == "redo":
            rehacer(c, aj, tg, chat, bid)
        elif accion == "del":
            b, _ = cargar_borrador(bid)
            if b:
                b["estado"] = "descartado"
                guardar_borrador(b)
            tg.enviar(chat, "🗑️ Descartado.")
        return

    m = u.get("message") or {}
    chat, texto = m.get("chat", {}).get("id"), (m.get("text") or m.get("caption") or "").strip()
    audio = m.get("voice") or m.get("audio")
    if chat and audio and chat == st.get("chat_id"):
        try:
            datos, mime = tg.descargar(audio["file_id"])
            texto = voz.transcribir(c, aj, datos, audio.get("mime_type") or mime)
        except Exception as e:  # noqa: BLE001
            tg.enviar(chat, f"🎤 No he podido entender el audio ({esc(str(e))[:200]}). Prueba a escribirlo.")
            return
        if not texto:
            tg.enviar(chat, "🎤 No he entendido nada en el audio. ¿Me lo repites?")
            return
        tg.enviar(chat, f"🎤 He entendido: <i>{esc(texto)}</i>", responder_a=m.get("message_id"))
    if not chat or not texto:
        return
    if not st.get("chat_id"):
        st["chat_id"] = chat
        core.guardar_json(ESTADO, st)
        tg.enviar(chat, "🔗 Bot vinculado a este chat. Solo te obedeceré a ti.\n\n" + AYUDA)
        return
    if chat != st["chat_id"]:
        return
    if texto.startswith(("/start", "/ayuda", "/help")):
        tg.enviar(chat, AYUDA)
    elif texto.startswith("/ideas"):
        ideas = leer_ideas()
        tg.enviar(chat, "💡 <b>Ideas guardadas</b>\n" + ("\n".join(f"• {esc(i)}" for i in ideas) or "(ninguna)"))
    elif texto.startswith("/idea"):
        idea = texto[5:].strip()
        if idea:
            guardar_ideas(leer_ideas() + [idea])
            tg.enviar(chat, f"💡 Guardada: {esc(idea)}")
    elif texto.startswith("/feed"):
        tg.enviar(chat, f"Pega esta URL en Apple Podcasts / Overcast / Pocket Casts (añadir por URL):\n{feed.url_base()}/feed.xml")
    elif texto.startswith("/creditos"):
        q = core.creditos(c)
        tg.enviar(chat, f"Créditos de voz restantes: {q:,}".replace(",", ".") if q is not None else "No he podido consultarlo.")
    elif m.get("reply_to_message") and borrador_de_mensaje(m["reply_to_message"]["message_id"]):
        corregir(c, aj, tg, chat, borrador_de_mensaje(m["reply_to_message"]["message_id"]), texto)
    elif texto.startswith("/"):
        tg.enviar(chat, AYUDA)
    else:
        urls = URL_RE.findall(texto)
        tema = URL_RE.sub("", texto).strip() or "Explica la novedad de este enlace"
        nuevo_borrador(c, aj, tg, chat, tema, urls, "telegram")


def secreto_webhook(token):
    return hashlib.sha256(("ecofintax:" + token).encode()).hexdigest()[:40]


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else "poll"
    c, aj = core.claves(), core.ajustes()
    tg = Telegram(c["TELEGRAM_BOT_TOKEN"])
    if modo == "poll":
        poll(c, aj, tg)
    elif modo == "update":
        u = json.loads(os.environ.get("UPDATE_JSON") or "{}")
        if not u:
            return
        try:
            atender(c, aj, tg, u)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            chat = estado().get("chat_id")
            if chat:
                tg.enviar(chat, f"❌ Algo ha fallado: {esc(str(e))[:500]}")
    elif modo == "webhook":
        url = os.environ.get("WEBHOOK_URL", "").strip()
        if url:
            tg.poner_webhook(url, secreto_webhook(c["TELEGRAM_BOT_TOKEN"]))
            print("Webhook activado:", url)
        else:
            tg.quitar_webhook()
            print("Webhook desactivado: vuelve el sondeo cada 10 minutos.")
    elif modo == "diario":
        poll(c, aj, tg)  # por si hay algo pendiente
        chat = estado().get("chat_id")
        if not chat:
            print("Aún no hay chat vinculado: escribe al bot primero.")
            return
        try:
            diario(c, aj, tg, chat)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            tg.enviar(chat, f"❌ El episodio del día ha fallado: {esc(str(e))[:500]}")
    elif modo == "cola":
        chat = estado().get("chat_id")
        try:
            procesar_cola(c, aj, tg, chat)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            if chat:
                tg.enviar(chat, f"❌ Fallo al lanzar el guion: {esc(str(e))[:500]}")
    elif modo == "feed":
        print(feed.construir())


if __name__ == "__main__":
    main()
