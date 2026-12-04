# -*- coding: utf-8 -*-
"""
===============================================================================
 QUIÉN PUEDE ESCRIBIR DESDE EL TABLERO
===============================================================================
Toda escritura del servidor (capturas manuales, metas, reglas del detective)
pasa por `autorizar()`. Sin sesión identificada y sin permiso, no se aplica
nada.

DE DÓNDE SALE LA IDENTIDAD
--------------------------
Connect Cloud manda el correo de quien entra en el encabezado
`Shiny-Server-Credentials` (JSON con `user`) a las apps de Shiny para Python, y
en `RStudio-Connect-Credentials` a otros tipos de contenido. Lo garantiza SOLO
cuando el contenido está compartido en privado: en ese caso descarta lo que
mande el navegador y pone el valor él mismo. En contenido público nadie lo
garantiza, y un navegador podría mandar un encabezado inventado.

Por eso la identidad solo se cree si quien publicó declara que la app es
privada: variable de entorno `ANALITICA_ACCESO_PRIVADO=1`. Sin ella, en Connect
nadie tiene identidad y nadie escribe. Es lo correcto: una app pública no
puede saber quién es quien.

DE DÓNDE SALE EL ROL
--------------------
La configuración del cliente no guarda personas, a propósito (ver
configuracion/modelo.py). Quién tiene qué rol se declara en el entorno de la
publicación, fuera del repositorio y del HTML:

    ANALITICA_ACCESOS="correo1@dominio=administrador;correo2@dominio=operador"

El rol decide los permisos con `repositorio.puede()`, la única función de
autorización del sistema.

EN TU MÁQUINA
-------------
Con `ANALITICA_TABLERO_LOCAL=1` (actualizar.py --ver) todo sigue como antes:
quien está sentado frente a la app es el usuario del sistema operativo.
===============================================================================
"""
import getpass
import json
import os
from dataclasses import dataclass
from typing import Dict, Mapping, Optional

import repositorio as repo

VAR_LOCAL = 'ANALITICA_TABLERO_LOCAL'
VAR_PRIVADO = 'ANALITICA_ACCESO_PRIVADO'
VAR_ACCESOS = 'ANALITICA_ACCESOS'

# Solo los encabezados que Connect documenta y pone él mismo. Otros nombres
# genéricos de proxy (x-forwarded-user y parecidos) los puede mandar cualquier
# navegador, así que no se aceptan.
ENCABEZADOS_IDENTIDAD = ('shiny-server-credentials', 'rstudio-connect-credentials')

PERMISO_ENTRADAS = 'capturar_entradas'
PERMISO_METAS = 'cambiar_metas'
PERMISO_REGLAS = 'aprobar_reglas'


@dataclass(frozen=True)
class Decision:
    ok: bool
    usuario: str          # para firmar la bitácora; nunca vacío
    rol: str = ''
    motivo: str = ''      # por qué no, en palabras (registro y bitácora)
    codigo: str = ''      # por qué no, para que la página lo diga en su idioma:
                          # publica | sin_identidad | sin_rol | rol_insuficiente


def _env(entorno: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if entorno is None else entorno


def es_local(entorno: Optional[Mapping[str, str]] = None) -> bool:
    return _env(entorno).get(VAR_LOCAL, '').strip() == '1'


def es_privada(entorno: Optional[Mapping[str, str]] = None) -> bool:
    return _env(entorno).get(VAR_PRIVADO, '').strip() == '1'


def correo_de(cabeceras: Mapping[str, str]) -> Optional[str]:
    """El correo que Connect puso en los encabezados, o None."""
    bajas = {str(k).lower(): v for k, v in (cabeceras or {}).items()}
    for nombre in ENCABEZADOS_IDENTIDAD:
        crudo = bajas.get(nombre)
        if not crudo:
            continue
        try:
            usuario = json.loads(crudo).get('user')
        except (ValueError, AttributeError):
            continue
        if isinstance(usuario, str) and usuario.strip():
            return usuario.strip()
    return None


def accesos(entorno: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """{correo en minúsculas: rol} de ANALITICA_ACCESOS. Lo mal escrito se
    ignora: nunca da más acceso del declarado."""
    salida = {}
    for par in _env(entorno).get(VAR_ACCESOS, '').split(';'):
        if '=' not in par:
            continue
        correo, rol = (x.strip() for x in par.split('=', 1))
        if correo and rol in repo.ROLES:
            salida[correo.lower()] = rol
    return salida


def identidad(cabeceras: Mapping[str, str],
              entorno: Optional[Mapping[str, str]] = None) -> str:
    """Quién firma, para la bitácora. Nunca inventa un nombre."""
    if es_local(entorno):
        return f'{getpass.getuser()} (local)'
    if not es_privada(entorno):
        return '(sesión sin autenticar)'
    return correo_de(cabeceras) or '(sesión sin autenticar)'


def autorizar(cabeceras: Mapping[str, str], permiso: str,
              entorno: Optional[Mapping[str, str]] = None) -> Decision:
    """¿Esta sesión puede hacer `permiso`? Toda escritura del servidor pasa
    por aquí antes de tocar el almacén."""
    if permiso not in repo.PERMISOS:
        # Igual que puede(): un permiso mal escrito cierra, no abre.
        raise ValueError(f'Permiso desconocido: {permiso!r}')
    if es_local(entorno):
        return Decision(True, identidad(cabeceras, entorno), 'local')
    if not es_privada(entorno):
        return Decision(False, '(sesión sin autenticar)', '',
                        'No se guardó: la aplicación está publicada con acceso '
                        'público, así que no puede saber quién eres. Hay que '
                        'compartirla solo con usuarios específicos.', 'publica')
    correo = correo_de(cabeceras)
    if not correo:
        return Decision(False, '(sesión sin autenticar)', '',
                        'No se guardó: la sesión no trae tu identidad. Vuelve a '
                        'entrar con tu cuenta.', 'sin_identidad')
    rol = accesos(entorno).get(correo.lower())
    if not rol:
        return Decision(False, correo, '',
                        f'No se guardó: {correo} no tiene un rol asignado en esta '
                        f'aplicación.', 'sin_rol')
    if not repo.puede(rol, permiso):
        return Decision(False, correo, rol,
                        f'No se guardó: el rol «{rol}» no permite este cambio.',
                        'rol_insuficiente')
    return Decision(True, correo, rol)
