# -*- coding: utf-8 -*-
"""Genera docs/feed.xml (RSS de podcast compatible con Apple Podcasts y Spotify)."""
import datetime as dt
import email.utils
import os
from xml.sax.saxutils import escape

from .core import DOCS, DATA, leer_json, ajustes


def url_base():
    repo = os.environ.get("GITHUB_REPOSITORY", "usuario/ecofintax-podcast")
    dueno, nombre = repo.split("/", 1)
    return f"https://{dueno.lower()}.github.io/{nombre}"


def construir():
    aj = ajustes()
    base = url_base()
    episodios = leer_json(os.path.join(DATA, "episodios.json"), [])
    titulo = aj.get("podcast", "titulo", fallback="EcoFinTax Podcast")
    descripcion = aj.get("podcast", "descripcion", fallback="")
    autor = aj.get("podcast", "autor", fallback="EcoFinTax")
    email_ = aj.get("podcast", "email", fallback="")
    items = []
    for e in sorted(episodios, key=lambda x: x["fecha"], reverse=True):
        fecha = email.utils.format_datetime(dt.datetime.fromisoformat(e["fecha"]))
        segundos = int(e.get("segundos", 0))
        items.append(f"""    <item>
      <title>{escape(e['titulo'])}</title>
      <description>{escape(e.get('descripcion', ''))}</description>
      <enclosure url="{base}/audio/{e['archivo']}" length="{e['bytes']}" type="audio/mpeg"/>
      <guid isPermaLink="false">{escape(e['id'])}</guid>
      <pubDate>{fecha}</pubDate>
      <itunes:duration>{segundos // 60}:{segundos % 60:02d}</itunes:duration>
      <itunes:explicit>false</itunes:explicit>
    </item>""")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{escape(titulo)}</title>
    <link>{base}/</link>
    <atom:link href="{base}/feed.xml" rel="self" type="application/rss+xml"/>
    <language>es-es</language>
    <description>{escape(descripcion)}</description>
    <itunes:author>{escape(autor)}</itunes:author>
    <itunes:owner><itunes:name>{escape(autor)}</itunes:name><itunes:email>{escape(email_)}</itunes:email></itunes:owner>
    <itunes:image href="{base}/portada.png"/>
    <itunes:category text="Business"><itunes:category text="Investing"/></itunes:category>
    <itunes:explicit>false</itunes:explicit>
    <itunes:type>episodic</itunes:type>
{chr(10).join(items)}
  </channel>
</rss>
"""
    with open(os.path.join(DOCS, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(xml)
    return f"{base}/feed.xml"
