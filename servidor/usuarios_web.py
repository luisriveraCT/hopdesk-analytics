# -*- coding: utf-8 -*-
"""
===============================================================================
 LAS PÁGINAS DE CUENTAS DE HDA — Usuarios, Mi cuenta e invitación
===============================================================================
Páginas propias, servidas por la puerta (puerta.Middleware) antes que Shiny,
con el mismo estilo de la entrada y sin nada externo:

  /usuarios    Solo el administrador (permiso administrar_usuarios). Invitar
               (lector u operador), reenviar la invitación, restablecer la
               contraseña, cambiar el rol, desactivar, candado. Las cuentas de
               administrador no se tocan desde aquí: así nadie se deja fuera.
  /cuenta      Cualquier sesión: cambiar la propia contraseña (pide la
               actual; una actual equivocada cuenta en el tope de intentos).
  /invitacion  Sin sesión: el enlace de un solo uso (invitaciones.py). La
               persona elige su contraseña y entra.

Todo POST revisa Origin (lo hace la puerta) y el permiso en el momento.
Cada cambio va a la bitácora con quien lo hizo; nunca contraseñas ni enlaces.
===============================================================================
"""
import html
import time
from typing import Dict, Optional
from urllib.parse import parse_qs

import correo
import invitaciones
import puerta
import repositorio as repo

PERMISO = 'administrar_usuarios'
ROLES_INVITABLES = ('lector', 'operador')

ESTADOS = {'pendiente': 'Pendiente (sin contraseña)', 'activa': 'Activa',
           'desactivada': 'Desactivada', 'candado': 'Candado'}


def _e(x) -> str:
    return html.escape(str(x if x is not None else ''))


def estado_de(c: dict) -> str:
    if c.get('candado') is True:
        return 'candado'
    if c.get('activo') is not True:
        return 'desactivada'
    if not c.get('hash'):
        return 'pendiente'
    return 'activa'


def url_base(cab: Dict[str, str], scope) -> str:
    host = (cab.get('x-forwarded-host', '').split(',')[0].strip() or cab.get('host', '').strip())
    proto = cab.get('x-forwarded-proto', '').split(',')[0].strip().lower()
    if proto not in ('http', 'https'):
        proto = 'http' if scope.get('scheme') == 'http' and host.startswith(('localhost', '127.')) else 'https'
    return f'{proto}://{host}{scope.get("root_path") or ""}'


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------
def _boton(accion: str, usuario: str, texto: str, extra: str = '') -> str:
    return (f'<form method="post" action="usuarios"><input type="hidden" name="accion" value="{_e(accion)}">'
            f'<input type="hidden" name="usuario" value="{_e(usuario)}">{extra}'
            f'<button type="submit">{_e(texto)}</button></form>')


def pagina_usuarios(padron: dict, modo_correo: str, mensaje: str = '', clase: str = 'bien',
                    enlace: str = '') -> str:
    filas = []
    for u, c in sorted(((padron or {}).get('usuarios') or {}).items()):
        if not isinstance(c, dict):
            continue
        est = estado_de(c)
        if c.get('rol') == 'administrador':
            acciones = '<span class="sub">Administrador</span>'
        else:
            opciones = ''.join(f'<option value="{r}"{" selected" if c.get("rol") == r else ""}>{r}</option>'
                               for r in ROLES_INVITABLES)
            acciones = _boton('rol', u, 'Cambiar rol',
                              f'<select name="rol" aria-label="Rol de {_e(u)}">{opciones}</select> ')
            if est == 'pendiente':
                acciones += _boton('reenviar', u, 'Reenviar invitación')
            elif est == 'activa':
                acciones += _boton('restablecer', u, 'Restablecer contraseña')
            acciones += (_boton('activar', u, 'Activar') if c.get('activo') is not True
                         else _boton('desactivar', u, 'Desactivar'))
            acciones += (_boton('quitar_candado', u, 'Quitar candado') if c.get('candado') is True
                         else _boton('candado', u, 'Candado'))
            acciones += _boton('quitar_huellas', u, 'Quitar huellas')
        filas.append(f'<tr><td><b>{_e(u)}</b></td><td>{_e(c.get("nombre"))}<br>'
                     f'<span class="sub">{_e(c.get("correo"))}</span></td><td>{_e(c.get("rol"))}</td>'
                     f'<td>{_e(ESTADOS[est])}</td><td>{acciones}</td></tr>')
    correo_txt = {'live': 'Las invitaciones se mandan por correo (mail.hopdesk.app).',
                  'sandbox': 'Correo en modo de prueba: no se manda nada; el enlace aparece aquí.',
                  }.get(modo_correo, 'El correo de HDA no está configurado: el enlace aparece aquí para '
                                     'que lo mandes tú (python servidor/alta_usuario.py correo).')
    bloque_enlace = (f'<p class="sub">Enlace de un solo uso (vence en 72 horas). Mándalo solo a esa persona:</p>'
                     f'<p class="enlace">{_e(enlace)}</p>') if enlace else ''
    opciones = ''.join(f'<option value="{r}"{" selected" if r == "operador" else ""}>{r}</option>'
                       for r in ROLES_INVITABLES)
    vacio = '<tr><td colspan="5">Sin cuentas.</td></tr>'
    tabla = ('<table><thead><tr><th>Usuario</th><th>Nombre</th><th>Rol</th><th>Estado</th>'
             '<th>Acciones</th></tr></thead><tbody>' + ("".join(filas) or vacio) + '</tbody></table>')
    # Invitar va ARRIBA: es lo que más se hace, y en una pantalla de ~630 px de
    # alto debajo de la lista quedaba fuera de la vista.
    cuerpo = f'''<p class="sub">Usuarios · <a href="./">volver al tablero</a></p>
{puerta.aviso_html(mensaje, clase)}{bloque_enlace}
<h2>Invitar a una persona</h2>
<p class="sub">{_e(correo_txt)}</p>
<form method="post" action="usuarios"><input type="hidden" name="accion" value="invitar">
<div class="fila">
<div><label for="i-usuario">Usuario</label><input id="i-usuario" name="usuario" maxlength="64" required
  autocapitalize="none" spellcheck="false" placeholder="ana.lopez"></div>
<div><label for="i-nombre">Nombre</label><input id="i-nombre" name="nombre" maxlength="120"></div>
<div><label for="i-correo">Correo</label><input id="i-correo" name="correo" type="email" maxlength="254"></div>
<div><label for="i-rol">Rol</label><select id="i-rol" name="rol">{opciones}</select></div>
</div>
<button type="submit">Invitar</button></form>
<p class="pie">Operador: captura entradas. Lector: solo ve. Cambiar metas y aprobar reglas es solo del administrador.</p>
<h2>Cuentas</h2>
{tabla}'''
    return puerta.documento('Usuarios', cuerpo, ancho=980)


MENSAJE_PASSKEY_NUEVA = 'Listo: ya puedes entrar con la huella o Face ID de este aparato.'


def pagina_cuenta(usuario: str, mensaje: str = '', clase: str = 'aviso', llaves=None,
                  con_passkey: bool = False) -> str:
    cuerpo = f'''<p class="sub">Mi cuenta · {_e(usuario)} · <a href="./">volver al tablero</a></p>
{puerta.aviso_html(mensaje, clase)}
<form method="post" action="cuenta">
<input type="text" name="usuario" value="{_e(usuario)}" autocomplete="username" hidden>
<label for="actual">Contraseña actual</label>
<input id="actual" name="actual" type="password" autocomplete="current-password" maxlength="{puerta.CONTRASENA_MAX}" required>
<label for="nueva">Contraseña nueva (al menos {puerta.CONTRASENA_MIN} caracteres)</label>
<input id="nueva" name="nueva" type="password" autocomplete="new-password" maxlength="{puerta.CONTRASENA_MAX}" required>
<label for="repetir">Repítela</label>
<input id="repetir" name="repetir" type="password" autocomplete="new-password" maxlength="{puerta.CONTRASENA_MAX}" required>
<button type="submit">Cambiar contraseña</button></form>
<p class="pie">Al cambiarla se cierran tus sesiones en otros navegadores.</p>'''
    if llaves is not None:
        import passkeys_web
        cuerpo += '\n' + passkeys_web.bloque_cuenta(llaves, con_passkey)
    return puerta.documento('Mi cuenta', cuerpo, passkey=con_passkey)


def pagina_invitacion(token: str, usuario: str, tipo: str, mensaje: str = '') -> str:
    titulo = 'Elige tu contraseña nueva' if tipo == 'restablecer' else 'Te damos la bienvenida a HDA'
    cuerpo = f'''<p class="sub">{_e(titulo)} · usuario <b>{_e(usuario)}</b></p>
{puerta.aviso_html(mensaje)}
<form method="post" action="invitacion">
<input type="hidden" name="t" value="{_e(token)}">
<input type="text" name="usuario" value="{_e(usuario)}" autocomplete="username" hidden>
<label for="nueva">Contraseña (al menos {puerta.CONTRASENA_MIN} caracteres)</label>
<input id="nueva" name="nueva" type="password" autocomplete="new-password" maxlength="{puerta.CONTRASENA_MAX}" required>
<label for="repetir">Repítela</label>
<input id="repetir" name="repetir" type="password" autocomplete="new-password" maxlength="{puerta.CONTRASENA_MAX}" required>
<button type="submit">Guardar y entrar</button></form>'''
    return puerta.documento('Invitación', cuerpo)


def pagina_vencida() -> str:
    return puerta.documento('Invitación', '<p class="sub">Analítica financiera · HopDesk</p>'
                            + puerta.aviso_html('El enlace venció o ya se usó. Pide uno nuevo al '
                                                'administrador de HDA.')
                            + '<p class="pie"><a href="./">Ir a la entrada</a></p>')


def pagina_sin_permiso() -> str:
    return puerta.documento('Usuarios', puerta.aviso_html('Esta página es solo del administrador.')
                            + '<p class="pie"><a href="./">Volver al tablero</a></p>')


# ---------------------------------------------------------------------------
# Lógica (sin ASGI: la prueban las pruebas directamente)
# ---------------------------------------------------------------------------
def campos_de(crudo: bytes) -> Dict[str, str]:
    try:
        q = parse_qs(crudo.decode('utf-8'), max_num_fields=12)
    except Exception:                                        # noqa: BLE001
        return {}
    return {k: v[0] for k, v in q.items() if v}


class Cuentas:
    """Lo que hacen las páginas, sobre la Puerta y su almacén."""

    def __init__(self, p: 'puerta.Puerta', enviar=correo.enviar):
        self.p = p
        self.enviar = enviar

    @property
    def almacen(self):
        return self.p._almacen_fn()

    def es_admin(self, sesion) -> bool:
        return sesion is not None and repo.puede(sesion.rol, PERMISO)

    def padron(self) -> dict:
        return self.p._leer(puerta.RUTA_PADRON, forzar=True) or {}

    def modo_correo(self) -> str:
        try:
            return correo.modo(correo.ajustes(self.almacen))
        except Exception:                                    # noqa: BLE001
            return 'sin_llave'

    def _enlace(self, usuario: str, tipo: str, por: str, base: str, cuenta: dict):
        """(mensaje, enlace a mostrar o '')."""
        token = invitaciones.emitir(self.almacen, usuario, tipo, por, ahora=self.p._reloj())
        url = f'{base}/invitacion?t={token}'
        destino = (cuenta or {}).get('correo') or ''
        env = correo.Envio(False, 'sin_llave')
        if destino:
            try:
                aj = correo.ajustes(self.almacen)
            except Exception:                                # noqa: BLE001
                aj = {}
            asunto, h, t = correo.mensaje_invitacion(tipo, usuario, (cuenta or {}).get('nombre', ''), por, url)
            env = self.enviar(aj, destino, asunto, h, t)
        self.p._anotar('invitacion', por, {'usuario': usuario, 'tipo': tipo,
                                           'correo': 'enviado' if env.ok and env.modo == 'live' else env.modo})
        if env.ok and env.modo == 'live':
            return f'Se mandó el enlace a {destino}.', ''
        motivo = ('no tiene correo' if not destino else
                  'el correo no está configurado' if env.modo == 'sin_llave' else
                  'el correo está en modo de prueba' if env.modo == 'sandbox' else
                  'el correo no se pudo mandar')
        return f'Listo, pero {motivo}: copia el enlace y mándaselo tú.', url

    def accion(self, sesion, f: Dict[str, str], base: str):
        """(mensaje, clase, enlace) de un POST de /usuarios."""
        if not self.es_admin(sesion):
            raise PermissionError
        acc = f.get('accion', '')
        u = puerta.normalizar_usuario(f.get('usuario', ''))
        por = sesion.usuario
        alm = self.almacen
        try:
            if acc == 'invitar':
                rol = f.get('rol', '')
                if rol not in ROLES_INVITABLES:
                    return 'Solo se invita como lector u operador.', 'aviso', ''
                cliente = repo.cliente_actual(alm).id
                puerta.crear_pendiente(alm, u, rol, cliente, f.get('nombre', '').strip(),
                                       f.get('correo', '').strip(), ahora=self.p._reloj())
                self.p.olvidar_cache()
                self.p._anotar('alta_usuario', por, {'usuario': u, 'rol': rol})
                msg, enlace = self._enlace(u, 'invitacion', por, base, self.padron()['usuarios'][u])
                return msg, 'bien', enlace
            cuenta = (self.padron().get('usuarios') or {}).get(u)
            if not isinstance(cuenta, dict):
                return f'La cuenta {u} no existe.', 'aviso', ''
            if cuenta.get('rol') == 'administrador' or u == por:
                return 'Las cuentas de administrador no se cambian desde aquí.', 'aviso', ''
            if acc in ('reenviar', 'restablecer'):
                if cuenta.get('activo') is not True or cuenta.get('candado') is True:
                    return 'La cuenta está desactivada o con candado.', 'aviso', ''
                msg, enlace = self._enlace(u, 'invitacion' if acc == 'reenviar' else 'restablecer',
                                           por, base, cuenta)
                return msg, 'bien', enlace
            if acc == 'quitar_huellas':
                import passkeys
                n = passkeys.Passkeys(self.p).quitar(u, por)
                return (f'Se quitaron {n} passkeys de {u}.' if n else f'{u} no tenía passkeys.'), 'bien', ''
            if acc == 'rol':
                rol = f.get('rol', '')
                if rol not in ROLES_INVITABLES:
                    return 'Solo lector u operador.', 'aviso', ''
                puerta.poner_campo(alm, u, 'rol', rol)
                detalle, msg = {'usuario': u, 'campo': 'rol', 'a': rol}, f'{u} ahora es {rol}.'
            elif acc in ('activar', 'desactivar', 'candado', 'quitar_candado'):
                campo, valor = {'activar': ('activo', True), 'desactivar': ('activo', False),
                                'candado': ('candado', True), 'quitar_candado': ('candado', False)}[acc]
                puerta.poner_campo(alm, u, campo, valor)
                if acc in ('desactivar', 'candado'):
                    invitaciones.anular_de(alm, u, ahora=self.p._reloj())
                detalle = {'usuario': u, 'campo': campo, 'a': valor}
                msg = {'activar': f'{u} está activa.', 'desactivar': f'{u} quedó desactivada.',
                       'candado': f'{u} tiene candado: ya no entra.',
                       'quitar_candado': f'{u} ya no tiene candado.'}[acc]
            else:
                return 'Acción desconocida.', 'aviso', ''
            self.p.olvidar_cache()
            self.p._anotar('cambio_usuario', por, detalle)
            return msg, 'bien', ''
        except puerta.ErrorCuenta as e:
            return f'No se cambió nada: {e}', 'aviso', ''

    def cambiar_propia(self, sesion, f: Dict[str, str]):
        """(ok, mensaje, cookie nueva o '')."""
        ahora = self.p._reloj()
        h = self.p.huella(sesion.usuario)
        if h is None:
            return False, puerta.MENSAJES['no_disponible'], ''
        espera = self.p.intentos.espera(h, ahora)
        if espera > 0:
            return False, puerta.MENSAJES['espera'].format(min=puerta._minutos(int(espera + 0.999))), ''
        cuenta = (self.padron().get('usuarios') or {}).get(sesion.usuario) or {}
        if not puerta.revisar_contrasena(f.get('actual', ''), cuenta.get('hash')):
            self.p._fallo(h, ahora, 'contrasena_actual')
            return False, 'La contraseña actual no es correcta.', ''
        if f.get('nueva', '') != f.get('repetir', ''):
            return False, 'Las contraseñas nuevas no coinciden.', ''
        try:
            puerta.poner_contrasena(self.almacen, sesion.usuario, f.get('nueva', ''), ahora=ahora)
        except puerta.ErrorCuenta as e:
            return False, str(e), ''
        self.p.intentos.acierto(h)
        self.p.olvidar_cache()
        self.p._anotar('cambio_usuario', sesion.usuario, {'usuario': sesion.usuario, 'campo': 'contrasena'})
        return True, 'Listo: tu contraseña cambió. Tus otras sesiones se cerraron.', \
            self.p.emitir(sesion.usuario, int(ahora))

    def usar_invitacion(self, f: Dict[str, str]):
        """(ok, mensaje, cookie, invitacion o None)."""
        token = f.get('t', '')
        inv = invitaciones.consultar(self.almacen, token, ahora=self.p._reloj())
        if inv is None:
            return False, 'vencida', '', None
        if f.get('nueva', '') != f.get('repetir', ''):
            return False, 'Las contraseñas no coinciden.', '', inv
        ahora = self.p._reloj()
        try:
            usuario = invitaciones.usar(self.almacen, token, f.get('nueva', ''), ahora=ahora)
        except puerta.ErrorCuenta as e:
            return False, ('vencida' if str(e) == 'vencida' else str(e)), '', inv
        self.p.olvidar_cache()
        self.p._anotar('cambio_usuario', usuario, {'usuario': usuario, 'campo': 'contrasena',
                                                   'por': inv.get('tipo')})
        return True, '', self.p.emitir(usuario, int(ahora)), inv


# ---------------------------------------------------------------------------
# ASGI (lo llama puerta.Middleware)
# ---------------------------------------------------------------------------
async def atender(ruta: str, scope, receive, send, cab, cuentas: Cuentas, sesion, seguro: bool):
    from starlette.concurrency import run_in_threadpool
    metodo = scope.get('method')
    if metodo == 'POST':
        crudo = await puerta._cuerpo(receive, puerta.MAX_CUERPO)
        if crudo is None:
            return await puerta._texto(send, 413, 'Petición demasiado grande.')
        f = campos_de(crudo)
    else:
        f = {k: v[0] for k, v in parse_qs((scope.get('query_string') or b'').decode('latin-1')).items() if v}

    if ruta == '/invitacion':
        if metodo != 'POST':
            inv = await run_in_threadpool(invitaciones.consultar, cuentas.almacen, f.get('t', ''),
                                          cuentas.p._reloj())
            if inv is None:
                return await puerta._pagina(send, 410, pagina_vencida())
            return await puerta._pagina(send, 200, pagina_invitacion(f['t'], inv['usuario'], inv['tipo']))
        ok, msg, galleta, inv = await run_in_threadpool(cuentas.usar_invitacion, f)
        if ok:
            valor = puerta.cookie_valor(galleta, puerta.DESLIZANTE_S, seguro).encode()
            return await puerta._responder(send, 303, b'', [(b'set-cookie', valor), (b'location', b'./'),
                                                            (b'cache-control', b'no-store')])
        if msg == 'vencida' or inv is None:
            return await puerta._pagina(send, 410, pagina_vencida())
        return await puerta._pagina(send, 400, pagina_invitacion(f.get('t', ''), inv['usuario'],
                                                                 inv['tipo'], msg))

    if ruta == '/cuenta':
        import passkeys
        import passkeys_web
        pk = passkeys.Passkeys(cuentas.p)
        con = await run_in_threadpool(passkeys_web.encendidas_aqui, pk, cab)

        async def mostrar(estado, msg='', clase='aviso', extra=()):
            try:
                llaves = await run_in_threadpool(pk.de_usuario, sesion.usuario)
            except Exception as e:                           # noqa: BLE001
                puerta._registro(f'cuenta: no se pudieron leer las passkeys ({type(e).__name__})')
                llaves = None
            return await puerta._pagina(send, estado, pagina_cuenta(sesion.usuario, msg, clase, llaves, con),
                                        extra, con_script=con)
        if metodo != 'POST':
            return await mostrar(200, MENSAJE_PASSKEY_NUEVA if f.get('passkey') == '1' else '', 'bien')
        if f.get('accion') == 'quitar_passkey':
            try:
                n = await run_in_threadpool(pk.quitar, sesion.usuario, sesion.usuario, f.get('id', ''))
            except Exception as e:                           # noqa: BLE001
                puerta._registro(f'cuenta: no se pudo quitar la passkey ({type(e).__name__})')
                return await mostrar(503, puerta.MENSAJES['no_disponible'])
            return await mostrar(200, 'Se quitó la passkey.' if n else 'Esa passkey ya no estaba.', 'bien')
        ok, msg, galleta = await run_in_threadpool(cuentas.cambiar_propia, sesion, f)
        if not ok:
            return await mostrar(400, msg)
        valor = puerta.cookie_valor(galleta, puerta.DESLIZANTE_S, seguro).encode()
        return await mostrar(200, msg, 'bien', [(b'set-cookie', valor)])

    # /usuarios
    if not cuentas.es_admin(sesion):
        return await puerta._pagina(send, 403, pagina_sin_permiso())
    mensaje, clase, enlace = '', 'bien', ''
    if metodo == 'POST':
        try:
            mensaje, clase, enlace = await run_in_threadpool(cuentas.accion, sesion, f,
                                                             url_base(cab, scope))
        except PermissionError:
            return await puerta._pagina(send, 403, pagina_sin_permiso())
        except Exception as e:                               # noqa: BLE001
            puerta._registro(f'usuarios: la acción falló ({type(e).__name__})')
            mensaje, clase = 'No se pudo hacer el cambio. Intenta de nuevo en un momento.', 'aviso'
    try:
        padron = await run_in_threadpool(cuentas.padron)
        modo = await run_in_threadpool(cuentas.modo_correo)
    except Exception as e:                                   # noqa: BLE001
        puerta._registro(f'usuarios: no se pudo leer el padrón ({type(e).__name__})')
        return await puerta._pagina(send, 503, puerta.documento(
            'Usuarios', puerta.aviso_html(puerta.MENSAJES['no_disponible'])))
    return await puerta._pagina(send, 200, pagina_usuarios(padron, modo, mensaje, clase, enlace))
