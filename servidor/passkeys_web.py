# -*- coding: utf-8 -*-
"""
===============================================================================
 PASSKEYS DE HDA — lo que se ve y las rutas (la lógica está en passkeys.py)
===============================================================================
  GET  /passkeys.js            el script propio (sin nada externo)
  GET  /passkey/opciones       las opciones de navigator.credentials.get();
                               204 si están apagadas o el host no es el del RP
  POST /passkey/entrar         la respuesta del aparato -> la cookie de sesión
  POST /passkey/opciones_alta  (con sesión) las de navigator.credentials.create()
  POST /passkey/alta           (con sesión) {"respuesta": ..., "nombre": ...}

Los POST pasan por la revisión de Origin de la puerta (PAGINAS_PROPIAS). Las
páginas solo llevan script donde hay un botón de huella: la entrada y Mi
cuenta, y solo si las passkeys están encendidas en ese host. Ahí la CSP abre
script-src 'self' y connect-src 'self'; en las demás sigue sin scripts.
===============================================================================
"""
import html
import json

import passkeys as pkm
import puerta

RUTAS_PUBLICAS = ('/passkeys.js', '/passkey/opciones', '/passkey/entrar')
RUTAS_CON_SESION = ('/passkey/opciones_alta', '/passkey/alta')
RUTAS_POST = ('/passkey/entrar', '/passkey/opciones_alta', '/passkey/alta')

CSP_CON_SCRIPT = (b"default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
                  b"connect-src 'self'; form-action 'self'; base-uri 'none'")

MENSAJES_ALTA = {
    '': 'Listo: ya puedes entrar con la huella o Face ID de este aparato.',
    'repetida': 'Este aparato ya tenía su passkey.',
    'tope': f'Ya tienes {pkm.MAX_POR_USUARIO} passkeys; quita una antes de agregar otra.',
    'apagado': 'Las passkeys no están disponibles aquí.',
    'no_disponible': puerta.MENSAJES.get('no_disponible', 'No disponible. Intenta en un momento.'),
}
MENSAJE_ALTA_NO = 'No se guardó la passkey. Intenta de nuevo.'

JS = r"""'use strict';
(function () {
  if (!window.PublicKeyCredential || !navigator.credentials) return;
  if (document.documentElement.getAttribute('data-passkey') !== 'si') return;
  function dec(s) {
    s = s.replace(/-/g, '+').replace(/_/g, '/'); while (s.length % 4) s += '=';
    var b = atob(s), u = new Uint8Array(b.length);
    for (var i = 0; i < b.length; i++) u[i] = b.charCodeAt(i);
    return u.buffer;
  }
  function enc(buf) {
    var u = new Uint8Array(buf), s = '';
    for (var i = 0; i < u.length; i++) s += String.fromCharCode(u[i]);
    return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function lista(xs) { (xs || []).forEach(function (c) { c.id = dec(c.id); }); }
  function json(c) {
    var r = c.response, o = {id: c.id, rawId: enc(c.rawId), type: c.type,
      response: {clientDataJSON: enc(r.clientDataJSON)},
      clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {}};
    if (r.attestationObject) {
      o.response.attestationObject = enc(r.attestationObject);
      o.response.transports = r.getTransports ? r.getTransports() : [];
    } else {
      o.response.authenticatorData = enc(r.authenticatorData);
      o.response.signature = enc(r.signature);
      o.response.userHandle = r.userHandle ? enc(r.userHandle) : null;
    }
    return o;
  }
  function mostrar(id, si) { var e = document.getElementById(id); if (e) e.hidden = !si; }
  function enviar(url, cuerpo) {
    return fetch(url, {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(cuerpo || {})});
  }

  var entrar = document.getElementById('hda-passkey-entrar');
  if (entrar) {
    mostrar('hda-passkey-entrar', true);
    entrar.addEventListener('click', function () {
      mostrar('hda-passkey-error', false);
      entrar.disabled = true;
      fetch('passkey/opciones', {credentials: 'same-origin'}).then(function (r) {
        if (r.status !== 200) throw new Error('sin opciones');
        return r.json();
      }).then(function (o) {
        o.challenge = dec(o.challenge); lista(o.allowCredentials);
        return navigator.credentials.get({publicKey: o});
      }).then(function (c) { return enviar('passkey/entrar', json(c)); }).then(function (r) {
        if (r.status === 200) { window.location.href = './'; return; }
        throw new Error('rechazada');
      }).catch(function () {
        entrar.disabled = false; mostrar('hda-passkey-error', true);
      });
    });
  }

  var agregar = document.getElementById('hda-passkey-agregar');
  if (agregar) {
    mostrar('hda-passkey-agregar-fila', true);
    agregar.addEventListener('click', function () {
      var msg = document.getElementById('hda-passkey-msg');
      agregar.disabled = true;
      enviar('passkey/opciones_alta').then(function (r) {
        if (r.status !== 200) throw new Error('sin opciones');
        return r.json();
      }).then(function (o) {
        o.challenge = dec(o.challenge); o.user.id = dec(o.user.id); lista(o.excludeCredentials);
        return navigator.credentials.create({publicKey: o});
      }).then(function (c) {
        var n = document.getElementById('hda-passkey-nombre');
        return enviar('passkey/alta', {respuesta: json(c), nombre: n ? n.value : ''});
      }).then(function (r) { return r.json(); }).then(function (d) {
        if (d && d.ok) { window.location.href = 'cuenta?passkey=1'; return; }
        throw new Error((d && d.mensaje) || '');
      }).catch(function (e) {
        agregar.disabled = false;
        if (msg) { msg.textContent = (e && e.message) || 'No se guardó la passkey. Intenta de nuevo.'; msg.hidden = false; }
      });
    });
  }
})();
"""


def _e(x) -> str:
    return html.escape('' if x is None else str(x))


def bloque_entrada() -> str:
    """El botón de la entrada; nace oculto y el script lo muestra."""
    return ('<button type="button" id="hda-passkey-entrar" class="secundario" hidden>'
            'Entrar con huella o Face ID</button>\n'
            '<p id="hda-passkey-error" class="aviso" role="alert" hidden>No se pudo entrar con la passkey. '
            'Entra con tu contraseña.</p>\n<script src="passkeys.js"></script>')


def _fecha(t) -> str:
    import datetime as dt
    try:
        return dt.datetime.fromtimestamp(int(t), dt.timezone.utc).strftime('%Y-%m-%d')
    except Exception:                                        # noqa: BLE001
        return ''


def bloque_cuenta(llaves, con_script: bool) -> str:
    """La sección «Huella o Face ID» de Mi cuenta: las passkeys y quitar cada
    una; «Agregar» solo si las passkeys están encendidas en este host."""
    filas = ''.join(
        f'<tr><td>{_e(x.get("nombre") or "Sin nombre")}</td><td>{_e(_fecha(x.get("alta_en")))}</td>'
        f'<td>{_e(_fecha(x.get("ultimo_uso")) or "—")}</td><td><form method="post" action="cuenta">'
        f'<input type="hidden" name="accion" value="quitar_passkey">'
        f'<input type="hidden" name="id" value="{_e(x.get("id"))}">'
        f'<button type="submit">Quitar</button></form></td></tr>' for x in llaves)
    tabla = ('<table><thead><tr><th>Aparato</th><th>Alta</th><th>Último uso</th><th></th></tr></thead>'
             f'<tbody>{filas}</tbody></table>') if llaves else '<p class="sub">No tienes passkeys.</p>'
    agregar = ('<div id="hda-passkey-agregar-fila" hidden>'
               '<label for="hda-passkey-nombre">Nombre de este aparato</label>'
               '<input id="hda-passkey-nombre" maxlength="60" placeholder="Mi teléfono">'
               '<button type="button" id="hda-passkey-agregar">Agregar la huella de este aparato</button>'
               '<p id="hda-passkey-msg" class="aviso" role="alert" hidden></p></div>\n'
               '<script src="passkeys.js"></script>') if con_script else ''
    return (f'<h2>Huella o Face ID</h2>\n{tabla}\n{agregar}\n'
            '<p class="pie">Al cambiar tu contraseña se quitan todas tus passkeys.</p>')


def _host(cab) -> str:
    return (cab.get('x-forwarded-host', '').split(',')[0].strip() or cab.get('host', '').strip())


def encendidas_aqui(pk: 'pkm.Passkeys', cab) -> bool:
    try:
        return pk.activo_en(_host(cab))
    except Exception:                                        # noqa: BLE001
        return False


async def _json(send, estado: int, datos, extra=()) -> None:
    await puerta._responder(send, estado, json.dumps(datos, ensure_ascii=False).encode('utf-8'),
                            [(b'content-type', b'application/json; charset=utf-8'),
                             (b'cache-control', b'no-store'),
                             (b'x-content-type-options', b'nosniff')] + list(extra))


async def atender(ruta: str, scope, receive, send, cab, pk: 'pkm.Passkeys', sesion, seguro: bool):
    """Las rutas de arriba. La puerta ya revisó Origin en los POST y la sesión
    en las RUTAS_CON_SESION."""
    from starlette.concurrency import run_in_threadpool
    metodo = scope.get('method')
    if ruta == '/passkeys.js':
        return await puerta._responder(send, 200, JS.encode('utf-8'),
                                       [(b'content-type', b'application/javascript; charset=utf-8'),
                                        (b'cache-control', b'no-cache'),
                                        (b'x-content-type-options', b'nosniff')])
    if ruta == '/passkey/opciones' and metodo in ('GET', 'HEAD'):
        if not await run_in_threadpool(encendidas_aqui, pk, cab):
            return await puerta._responder(send, 204, b'', [(b'cache-control', b'no-store')])
        o = await run_in_threadpool(pk.opciones_entrada)
        if o is None:
            return await puerta._responder(send, 204, b'', [(b'cache-control', b'no-store')])
        return await puerta._responder(send, 200, o.encode('utf-8'),
                                       [(b'content-type', b'application/json; charset=utf-8'),
                                        (b'cache-control', b'no-store')])
    if metodo != 'POST':
        return await puerta._texto(send, 405, 'Método no permitido.')
    crudo = await puerta._cuerpo(receive, pkm.MAX_RESPUESTA + 512)
    if crudo is None:
        return await puerta._texto(send, 413, 'Petición demasiado grande.')
    if not await run_in_threadpool(encendidas_aqui, pk, cab):
        return await _json(send, 404, {'ok': False})
    texto = crudo.decode('utf-8', errors='replace')

    if ruta == '/passkey/entrar':
        r = await run_in_threadpool(pk.entrar, texto)
        if r.ok:
            valor = puerta.cookie_valor(r.cookie, puerta.DESLIZANTE_S, seguro).encode()
            return await _json(send, 200, {'ok': True}, [(b'set-cookie', valor)])
        estado = {'espera': 429, 'no_disponible': 503}.get(r.motivo, 401)
        return await _json(send, estado, {'ok': False})

    if ruta == '/passkey/opciones_alta':
        o = await run_in_threadpool(pk.opciones_alta, sesion.usuario)
        if o is None:
            return await _json(send, 404, {'ok': False})
        return await puerta._responder(send, 200, o.encode('utf-8'),
                                       [(b'content-type', b'application/json; charset=utf-8'),
                                        (b'cache-control', b'no-store')])

    # /passkey/alta
    try:
        d = json.loads(texto)
        respuesta = json.dumps(d.get('respuesta')) if isinstance(d, dict) else ''
        nombre = str(d.get('nombre') or '') if isinstance(d, dict) else ''
    except Exception:                                        # noqa: BLE001
        respuesta, nombre = '', ''
    motivo = await run_in_threadpool(pk.alta, sesion.usuario, respuesta, nombre)
    return await _json(send, 200 if motivo == '' else 400,
                       {'ok': motivo == '', 'mensaje': MENSAJES_ALTA.get(motivo, MENSAJE_ALTA_NO)})
