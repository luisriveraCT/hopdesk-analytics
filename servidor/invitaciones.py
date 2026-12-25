# -*- coding: utf-8 -*-
"""
===============================================================================
 INVITACIONES Y RESTABLECIMIENTOS DE HDA — un enlace, un uso, 72 horas
===============================================================================
El administrador da de alta a la persona sin contraseña (puerta.crear_pendiente)
y HDA emite un enlace. La persona lo abre y elige su contraseña. El mismo
mecanismo restablece una contraseña olvidada.

  · El enlace lleva 256 bits al azar. En el almacén se guarda solo su sha256
    (config/acceso/invitaciones.json): quien lea el archivo no puede usarlo.
  · Vence a las 72 horas y sirve UNA vez: se consume con una escritura
    condicional ANTES de poner la contraseña, así dos usos simultáneos no
    pueden pasar los dos.
  · Emitir uno nuevo para la misma persona anula los anteriores.
  · Desactivar la cuenta o ponerle candado no deja usar un enlace pendiente.
===============================================================================
"""
import hashlib
import secrets
import time
from typing import Optional

import puerta

RUTA = 'acceso/invitaciones.json'
VIGENCIA_S = 72 * 3600
TIPOS = ('invitacion', 'restablecer')
INTENTOS = 5


def _h(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _token_valido(token) -> bool:
    return isinstance(token, str) and 20 <= len(token) <= 100 and token.replace('-', '').replace('_', '').isalnum()


def _vigentes(datos, ahora: float) -> dict:
    inv = (datos or {}).get('invitaciones') if isinstance(datos, dict) else None
    return {k: v for k, v in (inv or {}).items()
            if isinstance(v, dict) and isinstance(v.get('vence'), (int, float)) and v['vence'] > ahora}


def emitir(almacen, usuario: str, tipo: str, por: str, ahora: Optional[float] = None) -> str:
    """Un enlace nuevo para `usuario`; anula los anteriores. Devuelve el token
    (solo para armar el enlace: no se guarda ni se registra)."""
    from almacen import actualizar_con_reintento
    if tipo not in TIPOS:
        raise ValueError(f'Tipo desconocido: {tipo!r}')
    t = time.time() if ahora is None else ahora
    token = secrets.token_urlsafe(32)

    def agregar(actual):
        inv = {k: v for k, v in _vigentes(actual, t).items() if v.get('usuario') != usuario}
        inv[_h(token)] = {'usuario': usuario, 'tipo': tipo, 'vence': int(t + VIGENCIA_S),
                          'creada': puerta.ahora_iso(t), 'por': por}
        return {'invitaciones': inv}
    actualizar_con_reintento(almacen, RUTA, agregar)
    return token


def anular_de(almacen, usuario: str, ahora: Optional[float] = None) -> None:
    from almacen import actualizar_con_reintento
    t = time.time() if ahora is None else ahora
    actualizar_con_reintento(almacen, RUTA, lambda a: {'invitaciones': {
        k: v for k, v in _vigentes(a, t).items() if v.get('usuario') != usuario}})


def consultar(almacen, token, ahora: Optional[float] = None) -> Optional[dict]:
    """La invitación vigente de `token` y su cuenta activa, o None."""
    if not _token_valido(token):
        return None
    t = time.time() if ahora is None else ahora
    ent = _vigentes(almacen.leer(RUTA)[0], t).get(_h(token))
    if not ent:
        return None
    padron = almacen.leer(puerta.RUTA_PADRON)[0]
    if puerta._cuenta_vigente(padron, ent.get('usuario')) is None:
        return None
    return dict(ent)


def usar(almacen, token, contrasena: str, ahora: Optional[float] = None) -> str:
    """Consume el enlace y pone la contraseña. Devuelve el usuario.
    ErrorCuenta si el enlace no sirve o la contraseña no cumple."""
    from almacen import ConflictoDeEscritura
    problema = puerta.problema_contrasena(contrasena)
    if problema:
        raise puerta.ErrorCuenta(problema)
    if not _token_valido(token):
        raise puerta.ErrorCuenta('vencida')
    t = time.time() if ahora is None else ahora
    h = _h(token)
    for _ in range(INTENTOS):
        datos, version = almacen.leer(RUTA)
        vig = _vigentes(datos, t)
        ent = vig.pop(h, None)
        if not ent:
            raise puerta.ErrorCuenta('vencida')
        if puerta._cuenta_vigente(almacen.leer(puerta.RUTA_PADRON)[0], ent.get('usuario')) is None:
            raise puerta.ErrorCuenta('vencida')
        try:
            almacen.escribir(RUTA, {'invitaciones': vig}, version)
        except ConflictoDeEscritura:
            continue
        puerta.poner_contrasena(almacen, ent['usuario'], contrasena, ahora=t)
        return ent['usuario']
    raise puerta.ErrorCuenta('vencida')
