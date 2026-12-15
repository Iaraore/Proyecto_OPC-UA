import asyncio
import json
import requests
from requests.auth import HTTPDigestAuth
from asyncua import Server, ua, uamethod

try:
    from asyncua.server.user_managers import User, UserRole, UserManager
except ImportError:
    from asyncua.server.users import User, UserRole
    from asyncua.server.user_managers import UserManager

# ==============================================================================
# CONFIGURACIÓN (True = usa certs/ y contraseñas | False = prueba sin seguridad)
# ==============================================================================
USAR_SEGURIDAD = True

OPCUA_ENDPOINT = "opc.tcp://0.0.0.0:4840"
RWS_BASE = "http://localhost/rw/rapid/symbol/data/RAPID/T_ROB1/Module1"

# Ajusta estas contraseñas si Adrián definió otras en test_seguridad_rbac.py
USUARIOS_RBAC = {
    "operador": ("operador123", UserRole.User),       # Solo lectura
    "supervisor": ("supervisor123", UserRole.Admin),  # Lectura, escritura y métodos
}

# Sesión HTTP persistente para evitar saturar el servidor RWS de RobotStudio
rws_session = requests.Session()
rws_session.auth = HTTPDigestAuth("Default User", "robotics")


class RBACUserManager(UserManager):
    def get_user(self, iserver, username=None, password=None, certificate=None):
        if username in USUARIOS_RBAC:
            clave_ok, rol = USUARIOS_RBAC[username]
            if password == clave_ok:
                return User(role=rol)
        return None


def leer_rapid_rws(nombre_var):
    url = f"{RWS_BASE}/{nombre_var}?json=1"
    resp = rws_session.get(url, timeout=3)
    resp.raise_for_status()
    return resp.json()["_embedded"]["_state"][0]["value"]


def escribir_rapid_rws(nombre_var, nuevo_valor_str):
    url = f"{RWS_BASE}/{nombre_var}?action=set"
    payload = {"value": f'"{nuevo_valor_str}"'}
    resp = rws_session.post(url, data=payload, timeout=3)
    resp.raise_for_status()


def normalizar_programa(programa_entrada):
    texto = str(programa_entrada).strip().upper()
    if texto in ("PALET_1", "PALET1", "1", "TIPO_A", "LOTE_A", "PROG_1"):
        return "PALET_1"
    if texto in ("PALET_2", "PALET2", "2", "TIPO_B", "LOTE_B", "PROG_2"):
        return "PALET_2"
    return None


async def main():
    server = Server(user_manager=RBACUserManager()) if USAR_SEGURIDAD else Server()

    await server.init()
    server.set_endpoint(OPCUA_ENDPOINT)
    server.set_server_name("RobotStudio_IRB6700_4840")

    if USAR_SEGURIDAD:
        server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
        await server.load_certificate("certs/server_cert.der")
        await server.load_private_key("certs/server_key.pem")
        print("[SEGURIDAD ACTIVA] Basic256Sha256 (SignAndEncrypt) + certs/ cargados.")
    else:
        print("[MODO SIN SEGURIDAD] USAR_SEGURIDAD = False.")

    ns_proj = await server.register_namespace("http://proyectoopcua.local/RobotStudio")
    ns_rob = await server.register_namespace("http://opcfoundation.org/UA/Robotics/")
    ns_di = await server.register_namespace("http://opcfoundation.org/UA/DI/")

    robot_obj = await server.nodes.objects.add_object(ns_proj, "Robot1")

    # Nodos estándar Companion Specs (Robotics + DI)
    node_actual_pos = await robot_obj.add_variable(
        ns_rob, "ActualPosition", ua.Variant([0.0] * 6, ua.VariantType.Double)
    )
    node_category = await robot_obj.add_variable(
        ns_rob, "MotionDeviceCategory", ua.Variant("ArticulatedRobot", ua.VariantType.String)
    )
    node_in_control = await robot_obj.add_variable(
        ns_rob, "InControl", ua.Variant(True, ua.VariantType.Boolean)
    )
    node_health = await robot_obj.add_variable(
        ns_di, "DeviceHealth", ua.Variant("NORMAL", ua.VariantType.String)
    )

    # Variables específicas de paletización (Module1)
    node_patron = await robot_obj.add_variable(
        ns_proj, "PatronActivo", ua.Variant("PALET_1", ua.VariantType.String)
    )
    await node_patron.set_writable()

    node_estado = await robot_obj.add_variable(
        ns_proj, "EstadoRobot", ua.Variant("WAITING_BOX", ua.VariantType.String)
    )
    node_cajas = await robot_obj.add_variable(
        ns_proj, "CajasPaletizadas", ua.Variant(0.0, ua.VariantType.Double)
    )
    node_pale_act = await robot_obj.add_variable(
        ns_proj, "CajasEnPaleActual", ua.Variant(0.0, ua.VariantType.Double)
    )
    node_tiempo = await robot_obj.add_variable(
        ns_proj, "TiempoCicloCaja", ua.Variant(0.0, ua.VariantType.Double)
    )
    node_ejes = await robot_obj.add_variable(
        ns_proj, "PosicionEjes", ua.Variant([0.0] * 6, ua.VariantType.Double)
    )

    ultimo_patron = "PALET_1"
    fallos_consecutivos = 0
    rws_lock = asyncio.Lock()

    @uamethod
    async def cambiar_programa_robot(parent, nuevo_programa):
        nonlocal ultimo_patron
        try:
            destino = normalizar_programa(nuevo_programa)
            if not destino:
                msg_err = f"ERROR: Programa no reconocido ({nuevo_programa})"
                return ua.Variant(msg_err, ua.VariantType.String)

            async with rws_lock:
                await asyncio.to_thread(escribir_rapid_rws, "PatronActivo", destino)

            ultimo_patron = destino
            await node_patron.write_value(ua.Variant(destino, ua.VariantType.String))
            print(f"[MÉTODO OPC UA] CambiarProgramaRobot('{nuevo_programa}') -> {destino}")
            return ua.Variant(f"OK: Robot cambiado a {destino}", ua.VariantType.String)

        except Exception as e:
            print(f"[ERROR EN MÉTODO] CambiarProgramaRobot: {e}")
            return ua.Variant(f"ERROR RWS: {e}", ua.VariantType.String)

    await robot_obj.add_method(
        ns_proj,
        "CambiarProgramaRobot",
        cambiar_programa_robot,
        [ua.VariantType.String],
        [ua.VariantType.String],
    )

    print(f"Servidor OPC UA escuchando en {OPCUA_ENDPOINT}")
    print("Sincronizando con RobotStudio (pulsa Ctrl+C para detener)...\n")

    async with server:
        while True:
            try:
                async with rws_lock:
                    patron_opc = await node_patron.read_value()
                    destino_directo = normalizar_programa(patron_opc)
                    if destino_directo and destino_directo != ultimo_patron:
                        await asyncio.to_thread(escribir_rapid_rws, "PatronActivo", destino_directo)
                        ultimo_patron = destino_directo
                        await node_patron.write_value(ua.Variant(destino_directo, ua.VariantType.String))
                        print(f"[ESCRITURA OPC UA] PatronActivo cambiado a -> {destino_directo}")

                    estado_str = (await asyncio.to_thread(leer_rapid_rws, "EstadoRobot")).strip('"')
                    cajas_val = float(await asyncio.to_thread(leer_rapid_rws, "CajasPaletizadas"))
                    pale_val = float(await asyncio.to_thread(leer_rapid_rws, "CajasEnPaleActual"))
                    tiempo_val = float(await asyncio.to_thread(leer_rapid_rws, "TiempoCicloCaja"))
                    ejes_raw = await asyncio.to_thread(leer_rapid_rws, "PosicionEjes")
                    patron_rws = (await asyncio.to_thread(leer_rapid_rws, "PatronActivo")).strip('"')

                ejes_lista = [float(x) for x in json.loads(ejes_raw)]
                fallos_consecutivos = 0

                await node_estado.write_value(ua.Variant(estado_str, ua.VariantType.String))
                await node_cajas.write_value(ua.Variant(cajas_val, ua.VariantType.Double))
                await node_pale_act.write_value(ua.Variant(pale_val, ua.VariantType.Double))
                await node_tiempo.write_value(ua.Variant(tiempo_val, ua.VariantType.Double))
                await node_ejes.write_value(ua.Variant(ejes_lista, ua.VariantType.Double))
                await node_actual_pos.write_value(ua.Variant(ejes_lista, ua.VariantType.Double))

                salud = "FAILURE" if estado_str == "ERROR" else "NORMAL"
                await node_health.write_value(ua.Variant(salud, ua.VariantType.String))
                await node_in_control.write_value(ua.Variant(estado_str != "ERROR", ua.VariantType.Boolean))

                if patron_rws != ultimo_patron:
                    ultimo_patron = patron_rws
                    await node_patron.write_value(ua.Variant(patron_rws, ua.VariantType.String))

            except Exception as e:
                fallos_consecutivos += 1
                if fallos_consecutivos >= 3:
                    await node_health.write_value(ua.Variant("OFF_SPEC", ua.VariantType.String))
                print(f"Aviso RWS RobotStudio: {e}")

            await asyncio.sleep(0.3)


if __name__ == "__main__":
    asyncio.run(main())