# -*- coding: utf-8 -*-
"""Mínimo cliente de la API de bots de Telegram."""
import html
import json

import requests


class Telegram:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def _llamar(self, metodo, datos=None, archivos=None):
        if archivos:
            r = requests.post(self.base + metodo, data=datos, files=archivos, timeout=300)
        else:
            r = requests.post(self.base + metodo, json=datos or {}, timeout=60)
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(f"Telegram {metodo} {j.get('error_code')}: {j.get('description')}")
        return j["result"]

    def actualizaciones(self, offset):
        return self._llamar("getUpdates", {"offset": offset, "timeout": 0,
                                           "allowed_updates": ["message", "callback_query"]})

    def enviar(self, chat, texto, botones=None, responder_a=None):
        datos = {"chat_id": chat, "text": texto[:4096], "parse_mode": "HTML",
                 "disable_web_page_preview": True}
        if botones:
            datos["reply_markup"] = {"inline_keyboard": botones}
        if responder_a:
            datos["reply_parameters"] = {"message_id": responder_a, "allow_sending_without_reply": True}
        return self._llamar("sendMessage", datos)

    def enviar_audio(self, chat, mp3, titulo, interprete="EcoFinTax", nombre="episodio.mp3"):
        return self._llamar("sendAudio", {"chat_id": chat, "title": titulo, "performer": interprete},
                            {"audio": (nombre, mp3, "audio/mpeg")})

    def responder_boton(self, callback_id, texto=""):
        try:
            self._llamar("answerCallbackQuery", {"callback_query_id": callback_id, "text": texto})
        except Exception:  # el botón puede haber caducado: no pasa nada
            pass

    def descargar(self, file_id):
        info = self._llamar("getFile", {"file_id": file_id})
        token_base = self.base.replace("https://api.telegram.org/bot", "https://api.telegram.org/file/bot")
        r = requests.get(token_base + info["file_path"], timeout=120)
        r.raise_for_status()
        mime = "audio/ogg" if info["file_path"].endswith(".oga") or info["file_path"].endswith(".ogg") else "audio/mpeg"
        return r.content, mime

    def poner_webhook(self, url, secreto):
        return self._llamar("setWebhook", {"url": url, "secret_token": secreto,
                                           "allowed_updates": ["message", "callback_query"]})

    def quitar_webhook(self):
        return self._llamar("deleteWebhook", {})

    def quitar_botones(self, chat, mensaje_id):
        try:
            self._llamar("editMessageReplyMarkup", {"chat_id": chat, "message_id": mensaje_id,
                                                    "reply_markup": json.loads('{"inline_keyboard": []}')})
        except Exception:
            pass


def esc(texto):
    return html.escape(str(texto or ""), quote=False)


def trocear(texto, maximo=3800):
    trozos, actual = [], ""
    for linea in texto.split("\n"):
        if len(actual) + len(linea) + 1 > maximo:
            trozos.append(actual)
            actual = ""
        actual += linea + "\n"
    if actual.strip():
        trozos.append(actual)
    return trozos
