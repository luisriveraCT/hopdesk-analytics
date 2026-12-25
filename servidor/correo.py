# -*- coding: utf-8 -*-
"""
===============================================================================
 EL CORREO DE HDA — el mismo servicio que HopDesk (Resend, mail.hopdesk.app)
===============================================================================
HDA manda sus invitaciones por el servicio de correo que ya usa HopDesk:
Resend, con el remitente verificado `noreply@mail.hopdesk.app`. Pero con SU
PROPIA llave de API: HDA no lee ni copia ninguna llave de HopDesk.

La llave vive en el almacén privado, en config/acceso/correo.json, como la
llave de la puerta. La guarda el administrador con

    python servidor/alta_usuario.py correo

que la pide sin eco. Nunca se imprime, no va al repositorio ni al entorno de
la plataforma. Con el texto «sandbox» no se manda nada (pruebas).

SIN LLAVE, NADA SE PIERDE: la pantalla de Usuarios le muestra al
administrador el enlace para que lo mande él. El correo es la comodidad, no
la única vía.

Igual que en HopDesk (R/email_service.R): sin Reply-To (hopdesk.app no recibe
correo), `to` es una lista de textos —no una lista dentro de otra: Resend
contesta 422—, y nada de seguimiento de aperturas ni de enlaces reescritos.
===============================================================================
"""
import html
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

RUTA = 'acceso/correo.json'
ENDPOINT = 'https://api.resend.com/emails'
REMITENTE = 'HDA · HopDesk <noreply@mail.hopdesk.app>'
TIEMPO_S = 10
_LLAVE_RE = re.compile(r're_[A-Za-z0-9_-]{8,200}')


@dataclass(frozen=True)
class Envio:
    ok: bool
    modo: str          # live | sandbox | sin_llave | error
    detalle: str = ''  # código, nunca la llave ni el cuerpo


def ajustes(almacen) -> dict:
    datos, _ = almacen.leer(RUTA)
    return datos if isinstance(datos, dict) else {}


def modo(aj: dict) -> str:
    k = (aj or {}).get('resend_api_key')
    if k == 'sandbox':
        return 'sandbox'
    if isinstance(k, str) and _LLAVE_RE.fullmatch(k):
        return 'live'
    return 'sin_llave'


def guardar_llave(almacen, llave: str) -> None:
    from almacen import actualizar_con_reintento
    if llave != 'sandbox' and not _LLAVE_RE.fullmatch(llave or ''):
        raise ValueError('Una llave de Resend empieza con «re_».')
    actualizar_con_reintento(almacen, RUTA, lambda a: dict(a or {}, resend_api_key=llave))


def cuerpo_resend(remitente: str, destino: str, asunto: str, html_: str, texto: str) -> bytes:
    return json.dumps({'from': remitente, 'to': [destino], 'subject': asunto,
                       'html': html_, 'text': texto}, ensure_ascii=False).encode('utf-8')


def _post(url: str, cuerpo: bytes, llave: str) -> int:
    req = urllib.request.Request(url, data=cuerpo, method='POST', headers={
        'Authorization': f'Bearer {llave}', 'Content-Type': 'application/json',
        'User-Agent': 'hda-correo'})
    try:
        with urllib.request.urlopen(req, timeout=TIEMPO_S) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def enviar(aj: dict, destino: str, asunto: str, html_: str, texto: str,
           post: Callable[[str, bytes, str], int] = _post) -> Envio:
    m = modo(aj)
    if m == 'sin_llave':
        return Envio(False, m)
    if m == 'sandbox':
        return Envio(True, m)
    try:
        estado = post(ENDPOINT, cuerpo_resend(aj.get('remitente') or REMITENTE, destino, asunto,
                                              html_, texto), aj['resend_api_key'])
    except Exception as e:                                   # noqa: BLE001
        print(f'[HDA] correo: no se pudo enviar ({type(e).__name__})', file=sys.stderr, flush=True)
        return Envio(False, 'error', type(e).__name__)
    if 200 <= estado < 300:
        return Envio(True, m)
    print(f'[HDA] correo: Resend contestó {estado}', file=sys.stderr, flush=True)
    return Envio(False, 'error', str(estado))


def mensaje_invitacion(tipo: str, usuario: str, nombre: str, por: str, url: str):
    """(asunto, html, texto) en español. El enlace va tal cual: sin seguimiento."""
    saludo = f'Hola{(" " + nombre) if nombre else ""}:'
    if tipo == 'restablecer':
        asunto = 'Restablece tu contraseña de HDA'
        frase = f'{por} pidió restablecer tu contraseña de HDA, la analítica financiera de HopDesk.'
        accion = 'Elige tu contraseña nueva'
    else:
        asunto = 'Tu acceso a HDA'
        frase = f'{por} te dio acceso a HDA, la analítica financiera de HopDesk.'
        accion = 'Elige tu contraseña'
    texto = (f'{saludo}\n\n{frase}\n\nTu usuario es: {usuario}\n\n{accion} en este enlace. '
             f'Sirve una sola vez y vence en 72 horas:\n{url}\n\n'
             f'Si no esperabas este correo, ignóralo.\n')
    e = html.escape
    html_ = (f'<div style="font-family:Arial,sans-serif;color:#1A2233;max-width:520px">'
             f'<p>{e(saludo)}</p><p>{e(frase)}</p>'
             f'<p>Tu usuario es: <b>{e(usuario)}</b></p>'
             f'<p><a href="{e(url)}" style="display:inline-block;background:#13213A;color:#fff;'
             f'padding:10px 18px;border-radius:8px;text-decoration:none">{e(accion)}</a></p>'
             f'<p style="color:#5A6474;font-size:13px">Sirve una sola vez y vence en 72 horas. '
             f'Si no esperabas este correo, ignóralo.</p></div>')
    return asunto, html_, texto
