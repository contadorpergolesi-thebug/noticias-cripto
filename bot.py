#!/usr/bin/env python3
"""
Lee feeds RSS de medios cripto y publica las novedades en un canal de Telegram.
Formato: titular + resumen corto + enlace (uso legal de titular + extracto breve).
"""

import html
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import requests
import socket
import urllib3.util.connection as urllib3_conexion

# Los servidores de GitHub no tienen IPv6: forzamos IPv4 para evitar
# el error "Network is unreachable" en webs que responden por IPv6.
urllib3_conexion.allowed_gai_family = lambda: socket.AF_INET

# ---------------------------------------------------------------------------
# CONFIGURACION — edita esta lista a tu gusto
# ---------------------------------------------------------------------------
FEEDS = {
    # Contenido propio: va primero para que tenga prioridad al publicar.
    "Cripto Contador · YouTube": "https://www.youtube.com/feeds/videos.xml?channel_id=UCCMRtM4Gx0QfrK7gPq0aeGA",
    "Cripto Contador · Blog": "https://cripto-contador.com/feed/",

    "BeInCrypto": "https://es.beincrypto.com/feed/",
    "Bit2Me News": "https://news.bit2me.com/feed/",
    "iProfesional": "https://www.iprofesional.com/rss/finanzas",
    # Retirados:
    # "DiarioBitcoin": "https://www.diariobitcoin.com/feed/",   # demasiada alerta de precio
    # "CriptoNoticias": "https://news.google.com/rss/search?q=site:criptonoticias.com&hl=es-419&gl=AR&ceid=AR:es",
    # Retirados por fallos persistentes en el origen (no se pueden leer):
    # "Cointelegraph": "https://news.google.com/rss/search?q=site:es.cointelegraph.com&hl=es-419&gl=AR&ceid=AR:es",
    # "iProUP": "https://www.iproup.com/rss/blockchain",
    # "Errepar": "https://blog.errepar.com/tag/criptomonedas/feed/",
}

# Medios generalistas: solo se publica si el titular menciona algo cripto.
FILTRO_POR_MEDIO = {
    "iProfesional": ["cripto", "bitcoin", "btc", "ethereum", "blockchain",
                     "stablecoin", "usdt", "billetera virtual", "tokeniz"],
}

# Los feeds cuyo nombre empieza asi se consideran contenido propio y pueden
# revisarse aparte, con mas frecuencia (ver el workflow "propios").
PREFIJO_PROPIO = "Cripto Contador"

ZONA = ZoneInfo("America/Argentina/Buenos_Aires")

# Horario de silencio: de madrugada las noticias NO se publican, quedan en
# cola y salen en la primera ronda de la manana. Asi no aparecen mensajes
# con sello de las 5 de la manana en el canal.
SILENCIO_DESDE = 0         # 00:00
SILENCIO_HASTA = 8         # 08:00

# Red de seguridad: si el canal lleva mas de estas horas sin publicar nada,
# una ronda nocturna si publica, pero callada (sin aviso en el telefono).
# Existe porque GitHub a veces pasa dias sin disparar ninguna ronda diurna, y
# sin esto el canal se queda mudo una semana entera sin que nadie se entere.
# Una noche normal nunca llega a este numero, asi que no se activa.
HORAS_PARA_ROMPER_EL_SILENCIO = 20

# Se activa solo cuando se publica de madrugada. No se toca a mano.
MODO_SILENCIOSO = False

HORA_PRECIOS = 9           # mensaje con cotizaciones (None para desactivar)
HORA_RESUMEN = 21          # resumen de titulares del dia (None para desactivar)

# Mensaje del sponsor: horas del dia en que se publica (lista vacia = desactivado)
HORAS_SPONSOR = [13]
# Imagen del sponsor (dejar "" para enviarlo como texto simple).
# Podes subir el archivo a este mismo repositorio y usar la direccion "raw".
IMAGEN_SPONSOR = ""
MENSAJE_SPONSOR = (
    "<b>Operá en Bybit</b>\n\n"
    "Somos partner oficial de Bybit. En Argentina el servicio local lo presta "
    "Luzpay S.A., PSAV registrado ante CNV con el N.º 48: no es una licencia "
    "integral ni garantiza los fondos, pero es más de lo que muestra la "
    "mayoría.\n\n"
    "Si querés abrir cuenta:\n"
    "https://partner.bybit.com/b/169032\n\n"
    "<i>Enlace de referido. Operar con apalancamiento implica riesgo de "
    "perder el capital invertido.</i>"
)

# Articulo del blog sobre Bybit: dias de la semana y hora en que se publica.
# Los dias van de 0 (lunes) a 6 (domingo). Lista vacia = desactivado.
DIAS_BYBIT_ARTICULO = [0, 3]   # lunes y jueves
HORA_BYBIT_ARTICULO = 19       # 19:00 (None para desactivar)
# Si esta en True, los dias que sale el articulo no se manda ademas el
# mensaje corto del sponsor (evita dos mensajes de Bybit el mismo dia).
EVITAR_BYBIT_DUPLICADO = True
MENSAJE_BYBIT_ARTICULO = (
    "<b>Bybit desde Argentina: qué es local y qué es internacional</b>\n\n"
    "Escribí una guía sobre cómo funciona el ecosistema de Bybit para alguien "
    "que opera desde acá: qué entidad presta cada servicio, cuánto cuesta la "
    "Card y qué límites tiene, y por qué usar una cuenta del exterior no hace "
    "desaparecer las obligaciones fiscales.\n\n"
    "El dato que conviene tener claro: el servicio local lo presta Luzpay S.A., "
    "PSAV registrado ante CNV con el N.º 48. Eso no es una licencia integral "
    "ni garantiza los fondos.\n\n"
    "Leela completa:\n"
    "https://cripto-contador.com/analisis-tecnico/"
    "bybit-argentinay-su-ecosistema-internacional/\n\n"
    "Para abrir cuenta:\n"
    "https://partner.bybit.com/b/169032\n\n"
    "<i>Contenido en colaboración con Bybit. Enlace de referido.</i>"
)

# Mensaje de Earn2Trade: dias de la semana y hora en que se publica.
# Los dias van de 0 (lunes) a 6 (domingo). Lista vacia = desactivado.
DIAS_EARN2TRADE = [1, 4]   # martes y viernes
HORA_EARN2TRADE = 17       # 17:00 (None para desactivar)
# Ojo: el ampersand del enlace de afiliado va escrito como "&amp;" porque
# los mensajes se envian en modo HTML. Telegram lo convierte solo al abrirlo.
MENSAJE_EARN2TRADE = (
    "<b>¿Sirven las cuentas de fondeo?</b>\n\n"
    "Me puse a revisar Earn2Trade en detalle y el Trader Career Path tiene "
    "lo mejor y lo peor del sector.\n\n"
    "Lo bueno: escalás de USD 25.000 a 400.000 sin comprar cuentas nuevas.\n\n"
    "Lo que nadie cuenta: la evaluación se paga por mes, y si retirás menos "
    "de cierto monto el split baja al 50%.\n\n"
    "Escribí la review completa con las 13 contras que encontré:\n"
    "https://cripto-contador.com/analisis-tecnico/"
    "earn2trade-en-2026-ventajas-desventajas-reglas-y-como-funcionan-sus-cuentas-de-fondeo/\n\n"
    "Si ya lo tenías decidido:\n"
    "https://www.earn2trade.com/trader-career-path"
    "?a_pid=criptocontador&amp;a_bid=8d7b4b9e\n\n"
    "<i>Enlace de afiliado. Operar futuros implica riesgo de perder el "
    "capital invertido.</i>"
)

MAX_POR_EJECUCION = 15     # tope de mensajes por ronda (evita inundar el canal)
LARGO_RESUMEN = 220        # caracteres del extracto
SEGUNDOS_ENTRE_MENSAJES = 4
ESTADO = Path("seen.json")  # historial de enlaces ya publicados

# Solo publica si el titular contiene alguna de estas palabras.
# Deja la lista vacia para publicar todo.
PALABRAS_CLAVE = []
# Ejemplo: PALABRAS_CLAVE = ["bitcoin", "ethereum", "sec", "etf"]

# ---------------------------------------------------------------------------

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TOKEN}/sendMessage"


def sanear_xml(respuesta) -> str:
    """Reintento para feeds mal formados: decodifica, quita la declaracion de
    codificacion (que suele venir mal) y borra caracteres invalidos."""
    texto = respuesta.text
    texto = re.sub(r"^\s*<\?xml[^>]*\?>", "", texto)
    texto = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", texto)
    texto = re.sub(r"&(?!(?:[a-zA-Z][a-zA-Z0-9]*|#[0-9]+|#x[0-9a-fA-F]+);)", "&amp;", texto)
    return texto.lstrip()


def limpiar(texto: str) -> str:
    """Quita etiquetas HTML y espacios sobrantes."""
    texto = re.sub(r"<[^>]+>", " ", texto or "")
    texto = html.unescape(texto)
    return re.sub(r"\s+", " ", texto).strip()


def recortar(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    corte = texto[:limite].rsplit(" ", 1)[0]
    return corte + "..."


def cargar_estado() -> dict:
    if ESTADO.exists():
        try:
            return json.loads(ESTADO.read_text())
        except json.JSONDecodeError:
            pass
    return {"vistos": [], "inicializado": False}


def hoy() -> str:
    return datetime.now(ZONA).strftime("%Y-%m-%d")


def en_silencio(ahora: datetime) -> bool:
    if SILENCIO_DESDE == SILENCIO_HASTA:
        return False
    if SILENCIO_DESDE < SILENCIO_HASTA:
        return SILENCIO_DESDE <= ahora.hour < SILENCIO_HASTA
    return ahora.hour >= SILENCIO_DESDE or ahora.hour < SILENCIO_HASTA


def horas_desde_ultima_publicacion(estado: dict, ahora: datetime):
    """Horas transcurridas desde la ultima noticia publicada.
    Devuelve None si no hay registro (bot nuevo o historial viejo)."""
    marca = estado.get("ultima_publicacion")
    if not marca:
        return None
    try:
        momento = datetime.fromisoformat(marca)
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=ZONA)
    return (ahora - momento).total_seconds() / 3600


def guardar_estado(estado: dict) -> None:
    # Conserva solo los ultimos 800 enlaces para que el archivo no crezca
    estado["vistos"] = estado["vistos"][-800:]
    ESTADO.write_text(json.dumps(estado, ensure_ascii=False, indent=1))


def construir_mensaje(medio: str, entrada) -> str:
    titulo = limpiar(entrada.get("title", "Sin titulo"))
    resumen = limpiar(entrada.get("summary", ""))
    enlace = entrada.get("link", "")

    partes = [f"<b>{html.escape(titulo)}</b>"]
    if resumen and resumen.lower() != titulo.lower():
        partes.append(html.escape(recortar(resumen, LARGO_RESUMEN)))
    partes.append(f'{html.escape(enlace)}\n\n<i>Fuente: {html.escape(medio)}</i>')
    return "\n\n".join(partes)


def enviar(texto: str) -> bool:
    try:
        r = requests.post(
            API,
            json={
                "chat_id": CHAT_ID,
                "text": texto,
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
                "disable_notification": MODO_SILENCIOSO,
            },
            timeout=30,
        )
    except requests.RequestException as e:
        print(f"  ! error de red: {e}")
        return False

    if r.status_code == 429:
        espera = r.json().get("parameters", {}).get("retry_after", 30)
        print(f"  ! limite de Telegram, esperando {espera}s")
        time.sleep(espera + 1)
        return enviar(texto)

    if not r.ok:
        print(f"  ! Telegram respondio {r.status_code}: {r.text[:200]}")
        return False
    return True


def interesa(medio: str, entrada) -> bool:
    titulo = limpiar(entrada.get("title", "")).lower()
    especifico = FILTRO_POR_MEDIO.get(medio)
    if especifico:
        return any(p.lower() in titulo for p in especifico)
    if not PALABRAS_CLAVE:
        return True
    return any(p.lower() in titulo for p in PALABRAS_CLAVE)


def enviar_foto(imagen: str, pie: str) -> bool:
    """Envia una imagen con texto al pie. Si falla, avisa y devuelve False."""
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
            json={"chat_id": CHAT_ID, "photo": imagen, "caption": pie,
                  "parse_mode": "HTML",
                  "disable_notification": MODO_SILENCIOSO},
            timeout=30,
        )
    except requests.RequestException as e:
        print(f"  ! error de red al enviar la imagen: {e}")
        return False
    if not r.ok:
        print(f"  ! Telegram rechazo la imagen {r.status_code}: {r.text[:200]}")
        return False
    return True


def enviar_sponsor(estado: dict, ahora: datetime) -> None:
    """Mensaje del sponsor, una vez por cada hora configurada.
    Si una tanda falla, se recupera en la siguiente del mismo dia."""
    pendientes = [h for h in HORAS_SPONSOR if ahora.hour >= h]
    if not pendientes:
        return
    # Los dias que sale el articulo de Bybit, el mensaje corto no se manda.
    if EVITAR_BYBIT_DUPLICADO and ahora.weekday() in DIAS_BYBIT_ARTICULO:
        return
    hora_objetivo = max(pendientes)
    marca = f"{hoy()}-{hora_objetivo}"
    if estado.get("sponsor_enviado") == marca:
        return
    if IMAGEN_SPONSOR:
        ok = enviar_foto(IMAGEN_SPONSOR, MENSAJE_SPONSOR)
        if not ok:                      # si la imagen falla, mandamos el texto
            ok = enviar(MENSAJE_SPONSOR)
    else:
        ok = enviar(MENSAJE_SPONSOR)

    if ok:
        estado["sponsor_enviado"] = marca
        print("Enviado el mensaje del sponsor.")


def enviar_bybit_articulo(estado: dict, ahora: datetime) -> None:
    """Articulo del blog sobre Bybit, los dias configurados en
    DIAS_BYBIT_ARTICULO. Si la tanda falla, se recupera en la siguiente
    ronda del mismo dia."""
    if HORA_BYBIT_ARTICULO is None or not DIAS_BYBIT_ARTICULO:
        return
    if ahora.weekday() not in DIAS_BYBIT_ARTICULO:
        return
    if ahora.hour < HORA_BYBIT_ARTICULO:
        return
    if estado.get("bybit_articulo_enviado") == hoy():
        return
    if enviar(MENSAJE_BYBIT_ARTICULO):
        estado["bybit_articulo_enviado"] = hoy()
        print("Enviado el articulo de Bybit.")


def enviar_earn2trade(estado: dict, ahora: datetime) -> None:
    """Mensaje de Earn2Trade, los dias configurados en DIAS_EARN2TRADE.
    Si la tanda falla, se recupera en la siguiente ronda del mismo dia."""
    if HORA_EARN2TRADE is None or not DIAS_EARN2TRADE:
        return
    if ahora.weekday() not in DIAS_EARN2TRADE:
        return
    if ahora.hour < HORA_EARN2TRADE:
        return
    if estado.get("earn2trade_enviado") == hoy():
        return
    if enviar(MENSAJE_EARN2TRADE):
        estado["earn2trade_enviado"] = hoy()
        print("Enviado el mensaje de Earn2Trade.")


def enviar_precios(estado: dict) -> None:
    """Cotizaciones de BTC y ETH, una vez por dia."""
    if HORA_PRECIOS is None or estado.get("precios_enviado") == hoy():
        return
    try:
        r = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": "bitcoin,ethereum", "vs_currencies": "usd",
                    "include_24hr_change": "true"},
            timeout=30,
        )
        r.raise_for_status()
        datos = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"  ! no se pudieron obtener precios: {e}")
        return

    lineas = ["<b>Cotizaciones de hoy</b>", ""]
    for clave, nombre in (("bitcoin", "Bitcoin (BTC)"), ("ethereum", "Ethereum (ETH)")):
        info = datos.get(clave)
        if not info:
            continue
        precio = info.get("usd", 0)
        cambio = info.get("usd_24h_change", 0) or 0
        signo = "+" if cambio >= 0 else ""
        lineas.append(f"{nombre}: USD {precio:,.0f} ({signo}{cambio:.2f}% en 24h)")

    if len(lineas) <= 2:
        return
    lineas.append("")
    lineas.append("<i>Datos: CoinGecko</i>")
    if enviar("\n".join(lineas)):
        estado["precios_enviado"] = hoy()
        print("Enviadas las cotizaciones del dia.")


def enviar_resumen(estado: dict) -> None:
    """Resumen de titulares publicados durante el dia."""
    if HORA_RESUMEN is None or estado.get("resumen_enviado") == hoy():
        return
    titulos = estado.get("resumen", {}).get("titulos", [])
    if not titulos:
        estado["resumen_enviado"] = hoy()
        return

    lineas = [f"<b>Resumen del dia — {len(titulos)} noticias</b>", ""]
    for t in titulos[:25]:
        lineas.append(f"• {html.escape(t)}")
    if len(titulos) > 25:
        lineas.append(f"\n<i>y {len(titulos) - 25} mas</i>")

    if enviar("\n".join(lineas)):
        estado["resumen_enviado"] = hoy()
        print(f"Enviado el resumen con {len(titulos)} titulares.")


def anotar_en_resumen(estado: dict, titulo: str) -> None:
    resumen = estado.setdefault("resumen", {"fecha": hoy(), "titulos": []})
    if resumen.get("fecha") != hoy():
        resumen["fecha"] = hoy()
        resumen["titulos"] = []
    resumen["titulos"].append(titulo)


def main() -> int:
    global MODO_SILENCIOSO
    ahora = datetime.now(ZONA)
    estado = cargar_estado()

    # De madrugada, por regla general, las noticias esperan a la manana.
    # La excepcion es que el canal lleve demasiadas horas mudo: ahi se publica
    # igual, pero callado, para que una falla de GitHub no lo deje en silencio
    # varios dias.
    noche = en_silencio(ahora)
    MODO_SILENCIOSO = noche
    esperar_a_la_manana = False
    if noche:
        horas = horas_desde_ultima_publicacion(estado, ahora)
        if horas is not None and horas < HORAS_PARA_ROMPER_EL_SILENCIO:
            esperar_a_la_manana = True
            print(f"Ronda nocturna ({ahora:%H:%M}): las noticias quedan en cola "
                  f"(hace {horas:.1f}h que se publico).")
        else:
            detalle = "nunca" if horas is None else f"hace {horas:.1f}h"
            print(f"Ronda nocturna ({ahora:%H:%M}): se publica sin notificacion "
                  f"porque el canal lleva demasiado mudo (ultima vez: {detalle}).")

    # Modo "solo propios": revisa unicamente el blog y YouTube, sin mensajes fijos.
    solo_propios = os.environ.get("SOLO_PROPIOS") == "1"
    if solo_propios:
        feeds = {k: v for k, v in FEEDS.items() if k.startswith(PREFIJO_PROPIO)}
        print("Modo contenido propio.")
    else:
        feeds = FEEDS
        # Tareas de horario fijo. Usamos ">=" para que, si una tanda falla,
        # el mensaje salga igual en la siguiente del mismo dia.
        if HORA_PRECIOS is not None and ahora.hour >= HORA_PRECIOS:
            enviar_precios(estado)
        if HORA_RESUMEN is not None and ahora.hour >= HORA_RESUMEN:
            enviar_resumen(estado)
        enviar_sponsor(estado, ahora)
        enviar_bybit_articulo(estado, ahora)
        enviar_earn2trade(estado, ahora)

    if esperar_a_la_manana:
        guardar_estado(estado)
        return 0

    vistos = set(estado["vistos"])
    primera_vez = not estado["inicializado"]

    nuevas = []
    NAVEGADOR = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml, text/html, */*",
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    }

    for medio, url in feeds.items():
        print(f"Leyendo {medio}...")
        try:
            respuesta = requests.get(url, headers=NAVEGADOR, timeout=30)
            respuesta.raise_for_status()
            feed = feedparser.parse(respuesta.content)
        except requests.RequestException as e:
            print(f"  ! no se pudo descargar: {e}")
            continue
        if feed.bozo and not feed.entries:
            # Segundo intento: algunos feeds traen caracteres que rompen el XML.
            feed = feedparser.parse(sanear_xml(respuesta))
        if not feed.entries:
            print(f"  ! no se pudo leer: {feed.get('bozo_exception')}")
            continue
        for entrada in feed.entries[:40]:
            clave = entrada.get("id") or entrada.get("link")
            if not clave or clave in vistos:
                continue
            vistos.add(clave)
            if interesa(medio, entrada):
                nuevas.append((medio, entrada, clave))
            else:
                # Descartada por el filtro: no volver a evaluarla.
                estado["vistos"].append(clave)

    if primera_vez:
        # En el primer arranque no publicamos el historico entero.
        estado["vistos"].extend(clave for _, _, clave in nuevas)
        estado["inicializado"] = True
        guardar_estado(estado)
        print(f"Primera ejecucion: {len(nuevas)} noticias marcadas como vistas, sin publicar.")
        return 0

    print(f"{len(nuevas)} noticias nuevas")
    enviadas = 0
    for medio, entrada, clave in nuevas[:MAX_POR_EJECUCION]:
        titulo = limpiar(entrada.get("title", ""))
        if enviar(construir_mensaje(medio, entrada)):
            enviadas += 1
            estado["vistos"].append(clave)
            anotar_en_resumen(estado, titulo)
            estado["ultima_publicacion"] = ahora.isoformat()
            print(f"  -> {titulo[:70]}")
        time.sleep(SEGUNDOS_ENTRE_MENSAJES)

    guardar_estado(estado)
    pendientes = max(0, len(nuevas) - enviadas)
    print(f"Publicadas {enviadas} noticias. Quedan {pendientes} en cola.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
