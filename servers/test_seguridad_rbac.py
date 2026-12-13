"""T3.1: Validación extremo a extremo de seguridad OPC UA (Basic256Sha256, X.509 y RBAC).

Verifica automáticamente en 4840 (server_seguro), 4841 (plc_linea), 4842 (cinta_sensores) y 4850 (middleware):
1. Integridad de la carpeta pki/ y certificados X.509.
2. Rechazo de conexiones sin cifrado (SecurityPolicy=None).
3. Rechazo de conexiones anónimas (sin UserNameIdentityToken) y credenciales inválidas.
4. Matriz RBAC completa:
   - operador (op1234): lectura PERMITIDA, escritura BLOQUEADA, métodos BLOQUEADOS.
   - supervisor (sup1234): lectura PERMITIDA, escritura PERMITIDA, métodos PERMITIDOS.
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Optional

from asyncua import Client, ua
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NS_PALET = "http://upv.es/paletizacion"
NS_PROD = "http://upv.es/produccion"

PKI_FILES = {
    "server_cert": os.path.join(REPO_ROOT, "pki/own/certs/server_cert.der"),
    "server_key": os.path.join(REPO_ROOT, "pki/own/private/server_key.pem"),
    "client_cert": os.path.join(REPO_ROOT, "pki/own/certs/client_cert.der"),
    "client_key": os.path.join(REPO_ROOT, "pki/own/private/client_key.pem"),
}


def verify_pki() -> None:
    print("1) Verificando carpeta pki/ y certificados X.509...")
    for label, path in PKI_FILES.items():
        assert os.path.isfile(path) and os.path.getsize(path) > 0, f"Falta o está vacío: {path}"
        print(f"  [OK] {label}: {os.path.relpath(path, REPO_ROOT)} ({os.path.getsize(path)} bytes)")


async def make_secure_client(url: str, user: Optional[str], password: Optional[str]) -> Client:
    client = Client(url=url, timeout=4.0)
    if user is not None:
        client.set_user(user)
        client.set_password(password or "")
    await client.set_security(
        SecurityPolicyBasic256Sha256,
        certificate=PKI_FILES["client_cert"],
        private_key=PKI_FILES["client_key"],
        server_certificate=PKI_FILES["server_cert"],
    )
    return client


async def assert_rejected_no_security(label: str, url: str) -> None:
    try:
        async with Client(url=url, timeout=3.0):
            raise AssertionError(f"[{label}] ERROR: aceptó conexión sin cifrado (None)")
    except AssertionError:
        raise
    except Exception as exc:
        print(f"  [OK] {label} rechazó conexión sin cifrado (None): {type(exc).__name__}")


async def assert_rejected_anonymous(label: str, url: str) -> None:
    client = await make_secure_client(url, user=None, password=None)
    try:
        async with client:
            raise AssertionError(f"[{label}] ERROR: aceptó conexión anónima")
    except AssertionError:
        raise
    except Exception as exc:
        print(f"  [OK] {label} rechazó conexión anónima: {type(exc).__name__}")


async def assert_rejected_bad_credentials(label: str, url: str) -> None:
    client = await make_secure_client(url, user="supervisor", password="wrong_password")
    try:
        async with client:
            raise AssertionError(f"[{label}] ERROR: aceptó credenciales inválidas")
    except AssertionError:
        raise
    except Exception as exc:
        print(f"  [OK] {label} rechazó contraseña incorrecta: {type(exc).__name__}")


async def check_server_rbac(
    label: str,
    url: str,
    ns_uri: str,
    obj_name: str,
    read_var: str,
    write_spec: Optional[tuple[str, ua.Variant]],
    method_spec: tuple[str, list[ua.Variant]],
) -> None:
    print(f"\n--- Validando seguridad y RBAC en {label} ({url}) ---")
    await assert_rejected_no_security(label, url)
    await assert_rejected_anonymous(label, url)
    await assert_rejected_bad_credentials(label, url)

    # --- Rol operador (solo lectura) ---
    op = await make_secure_client(url, "operador", "op1234")
    async with op:
        idx = await op.get_namespace_index(ns_uri)
        obj = await op.nodes.objects.get_child([f"{idx}:{obj_name}"])
        n_read = await obj.get_child([f"{idx}:{read_var}"])
        val = await n_read.read_value()
        print(f"  [OK] operador lectura {obj_name}.{read_var} -> {val!r}")

        if write_spec is not None:
            w_var, w_val = write_spec
            n_write = await obj.get_child([f"{idx}:{w_var}"])
            try:
                await n_write.write_value(w_val)
                raise AssertionError(f"[{label}] ERROR: operador pudo escribir en {w_var}")
            except AssertionError:
                raise
            except Exception as exc:
                print(f"  [OK] operador escritura BLOQUEADA en {w_var}: {type(exc).__name__}")

        m_name, m_args = method_spec
        try:
            await obj.call_method(f"{idx}:{m_name}", *m_args)
            raise AssertionError(f"[{label}] ERROR: operador pudo invocar {m_name}()")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"  [OK] operador método BLOQUEADO {m_name}(): {type(exc).__name__}")

    # --- Rol supervisor (lectura + escritura + métodos) ---
    sup = await make_secure_client(url, "supervisor", "sup1234")
    async with sup:
        idx = await sup.get_namespace_index(ns_uri)
        obj = await sup.nodes.objects.get_child([f"{idx}:{obj_name}"])
        n_read = await obj.get_child([f"{idx}:{read_var}"])
        val = await n_read.read_value()
        print(f"  [OK] supervisor lectura {obj_name}.{read_var} -> {val!r}")

        if write_spec is not None:
            w_var, w_val = write_spec
            n_write = await obj.get_child([f"{idx}:{w_var}"])
            await n_write.write_value(w_val)
            print(f"  [OK] supervisor escritura PERMITIDA en {w_var}")

        m_name, m_args = method_spec
        res = await obj.call_method(f"{idx}:{m_name}", *m_args)
        print(f"  [OK] supervisor método PERMITIDO {m_name}() -> {res}")


async def run_validation() -> None:
    verify_pki()

    print("\n2) Lanzando servidores 4840 (base), 4841 (PLC), 4842 (Cinta) y 4850 (Middleware)...")
    procs = []
    for script, needs_stdin in [
        ("servers/server_seguro.py", False),
        ("servers/plc_linea.py", True),
        ("servers/cinta_sensores.py", True),
        ("middleware/middleware_supervision.py", False),
    ]:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            script,
            cwd=REPO_ROOT,
            stdin=asyncio.subprocess.PIPE if needs_stdin else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        procs.append(proc)

    try:
        await asyncio.sleep(5.0)

        await check_server_rbac(
            label="4840 (server_seguro)",
            url="opc.tcp://localhost:4840/produccion/server/",
            ns_uri=NS_PROD,
            obj_name="CeldaRobot",
            read_var="ConsignaVelocidad",
            write_spec=("ConsignaVelocidad", ua.Variant(75.0, ua.VariantType.Double)),
            method_spec=("PararCelda", []),
        )

        await check_server_rbac(
            label="4841 (plc_linea)",
            url="opc.tcp://localhost:4841/plc/linea",
            ns_uri=NS_PALET,
            obj_name="Linea1",
            read_var="TipoCajaLote",
            write_spec=("TipoCajaLote", ua.Variant("Caja_Tipo_B", ua.VariantType.String)),
            method_spec=(
                "PararLinea",
                [
                    ua.Variant("Prueba RBAC T3.1", ua.VariantType.String),
                    ua.Variant(False, ua.VariantType.Boolean),
                ],
            ),
        )

        await check_server_rbac(
            label="4842 (cinta_sensores)",
            url="opc.tcp://localhost:4842/cinta/sensores",
            ns_uri=NS_PALET,
            obj_name="Cinta1",
            read_var="VelocidadActual",
            write_spec=None,
            method_spec=("AjustarVelocidad", [ua.Variant(1.2, ua.VariantType.Double)]),
        )

        await check_server_rbac(
            label="4850 (middleware_supervision)",
            url="opc.tcp://localhost:4850/middleware/supervision",
            ns_uri=NS_PALET,
            obj_name="Cinta1",
            read_var="VelocidadActual",
            write_spec=None,
            method_spec=("AjustarVelocidad", [ua.Variant(1.0, ua.VariantType.Double)]),
        )

        print("\n✅ VALIDACIÓN T3.1 COMPLETA: Basic256Sha256, X.509, rechazo None/Anónimo y RBAC OK en 4840, 4841, 4842 y 4850.")
    finally:
        for proc in reversed(procs):
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    proc.kill()


if __name__ == "__main__":
    asyncio.run(run_validation())
