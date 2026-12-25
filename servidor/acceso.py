# -*- coding: utf-8 -*-
"""
===============================================================================
 QUIÉN PUEDE ESCRIBIR DESDE EL TABLERO
===============================================================================
Toda escritura del servidor (capturas manuales, metas, reglas del detective)
pasa por `autorizar()`. Sin sesión de HDA y sin permiso, no se aplica nada.

DE DÓNDE SALE LA IDENTIDAD
--------------------------
De la sesión de HDA y de nada más (servidor/puerta.py): una cookie firmada que
solo se obtiene con la contraseña de una cuenta del padrón. El middleware de la
puerta la verifica al abrir el websocket y deja la sesión en el scope de la
conexión; `app.py` la lee de ahí.

Ya NO se leen los encabezados de Connect ni de un proxy, ni los roles del
entorno (ANALITICA_ACCESOS, ANALITICA_ACCESO_PRIVADO y
ANALITICA_ENCABEZADO_IDENTIDAD se retiraron): la app se va a mudar y su
seguridad no puede depender de la plataforma.

DE DÓNDE SALE EL ROL
--------------------
Del padrón, y se vuelve a leer en cada escritura (`cuenta_de`, con la caché
corta de la puerta): un cambio de rol, una cuenta desactivada o un candado
valen también para una pestaña que ya estaba abierta. El rol decide con
`repositorio.puede()`, la única función de autorización del sistema. Si el
padrón no se puede leer, no se escribe.

EN TU MÁQUINA
-------------
Con `ANALITICA_TABLERO_LOCAL=1` (actualizar.py --ver) todo sigue como antes:
quien está sentado frente a la app es el usuario del sistema operativo.
===============================================================================
"""
import getpass
import os
from dataclasses import dataclass
from typing import Callable, Mapping, Optional

import repositorio as repo

VAR_LOCAL = 'ANALITICA_TABLERO_LOCAL'

PERMISO_ENTRADAS = 'capturar_entradas'
PERMISO_METAS = 'cambiar_metas'
PERMISO_REGLAS = 'aprobar_reglas'

SIN_SESION = '(sesión sin autenticar)'


@dataclass(frozen=True)
class Decision:
    ok: bool
    usuario: str          # para firmar la bitácora; nunca vacío
    rol: str = ''
    motivo: str = ''      # por qué no, en palabras (registro y bitácora)
    codigo: str = ''      # por qué no, para que la página lo diga en su idioma:
                          # sin_identidad | sin_rol | rol_insuficiente


def _env(entorno: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if entorno is None else entorno


def es_local(entorno: Optional[Mapping[str, str]] = None) -> bool:
    return _env(entorno).get(VAR_LOCAL, '').strip() == '1'


def _usuario(sesion) -> Optional[str]:
    u = getattr(sesion, 'usuario', None)
    return u if isinstance(u, str) and u else None


def identidad(sesion, entorno: Optional[Mapping[str, str]] = None) -> str:
    """Quién firma, para la bitácora. Nunca inventa un nombre."""
    if es_local(entorno):
        return f'{getpass.getuser()} (local)'
    return _usuario(sesion) or SIN_SESION


def autorizar(sesion, permiso: str, entorno: Optional[Mapping[str, str]] = None,
              cuenta_de: Optional[Callable[[str], Optional[dict]]] = None) -> Decision:
    """¿Esta sesión puede hacer `permiso`? Toda escritura del servidor pasa
    por aquí antes de tocar el almacén. `cuenta_de(usuario)` da la cuenta
    vigente del padrón (None si no está activa); sin ella nadie escribe."""
    if permiso not in repo.PERMISOS:
        # Igual que puede(): un permiso mal escrito cierra, no abre.
        raise ValueError(f'Permiso desconocido: {permiso!r}')
    if es_local(entorno):
        return Decision(True, identidad(sesion, entorno), 'local')
    usuario = _usuario(sesion)
    if not usuario or cuenta_de is None:
        return Decision(False, SIN_SESION, '',
                        'No se guardó: la sesión no trae tu identidad. Vuelve a '
                        'entrar con tu cuenta.', 'sin_identidad')
    try:
        cuenta = cuenta_de(usuario)
    except Exception as e:                                   # noqa: BLE001
        return Decision(False, usuario, '',
                        f'No se guardó: no se pudo revisar tu cuenta '
                        f'({type(e).__name__}). Intenta de nuevo.', 'sin_identidad')
    if not cuenta:
        return Decision(False, usuario, '',
                        'No se guardó: tu cuenta ya no está activa. Vuelve a entrar.',
                        'sin_identidad')
    rol = cuenta.get('rol') if isinstance(cuenta.get('rol'), str) else ''
    if rol not in repo.ROLES:
        return Decision(False, usuario, '',
                        f'No se guardó: {usuario} no tiene un rol asignado en esta '
                        f'aplicación.', 'sin_rol')
    if not repo.puede(rol, permiso):
        return Decision(False, usuario, rol,
                        f'No se guardó: el rol «{rol}» no permite este cambio.',
                        'rol_insuficiente')
    return Decision(True, usuario, rol)
