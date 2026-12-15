"""Servidor OPC UA del Robot ABB (puerto 4840) con modelo XML, Companion Specs (Robotics/DI),
Alarms & Conditions (Part 9), Histórico OPC UA y seguridad Basic256Sha256 + RBAC.

Modos de ejecución (desde la raíz del repositorio Proyecto_OPC-UA):
  - Puente real con ABB RobotStudio (RWS):
        python3 servers/robotstudio_opcua_4840.py
        python3 servers/robotstudio_opcua_4840.py --rws-host 192.168.1.50
  - Modo simulado autónomo (respaldo sin RobotStudio):
        python3 servers/robotstudio_opcua_4840.py --mock
"""

import argparse
import asyncio
import json
import requests
from requests.auth import HTTPDigestAuth
from asyncua import Server, ua, uamethod

from server_seguro import CustomUserManager, OperadorSoloLecturaRuleset
from alarms_history import (
    activar_historico,
    configurar_storage_historico,
    crear_emisor_alarma_ac,
    emitir_alarma_ac,
)

OPCUA_ENDPOINT = "opc.tcp://0.0.0.0:4840/robotstudio"
CAJAS_POR_CAPA = 4
CAJAS_POR_PALE = 12


def normalizar_programa(programa_entrada: str):
    """Mapea los nombres de patrón del middleware/PLC a los programas de RobotStudio."""
    texto = str(programa_entrada).strip().upper()
    if texto in ("PALET_1", "PALET1", "1", "TIPO_A", "LOTE_A", "CAJA_TIPO_A", "PATRON_A", "PROG_1"):
        return "PALET_1"
    if texto in ("PALET_2", "PALET2", "2", "TIPO_B", "LOTE_B", "CAJA_TIPO_B", "PATRON_B", "PROG_2"):
        return "PALET_2"
    return None


def parse_args():
    parser = argparse.ArgumentParser(description="Servidor OPC UA del Robot ABB (puerto 4840)")
    parser.add_argument(
        "--rws-host",
        default="localhost",
        help="IP o host donde corre ABB RobotStudio RWS (por defecto: localhost)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Ejecuta en modo simulado sin depender de RobotStudio RWS",
    )
    return parser.parse_args()


async def main():
    args = parse_args()
    rws_base = f"http://{args.rws_host}/rw/rapid/symbol/data/RAPID/T_ROB1/Module1"

    rws_session = requests.Session()
    rws_session.auth = HTTPDigestAuth("Default User", "robotics")

    def leer_rapid_rws(nombre_var: str) -> str:
        url = f"{rws_base}/{nombre_var}?json=1"
        resp = rws_session.get(url, timeout=3)
        resp.raise_for_status()
        return resp.json()["_embedded"]["_state"][0]["value"]

    def escribir_rapid_rws(nombre_var: str, nuevo_valor_str: str) -> None:
        url = f"{rws_base}/{nombre_var}?action=set"
        payload = {"value": f'"{nuevo_valor_str}"'}
        resp = rws_session.post(url, data=payload, timeout=3)
        resp.raise_for_status()

    # 1) Configuración de servidor seguro + RBAC + Histórico nativo
    server = Server(user_manager=CustomUserManager())
    await server.init()
    configurar_storage_historico(server, "servers/history_robot.sqlite")

    server.set_endpoint(OPCUA_ENDPOINT)
    server.set_server_name("RobotStudio_IRB6700_4840")
    await server.set_application_uri("urn:upv:opcua:server")
    await server.load_certificate("pki/own/certs/server_cert.der")
    await server.load_private_key("pki/own/private/server_key.pem")
    server.set_security_policy(
        [ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt],
        permission_ruleset=OperadorSoloLecturaRuleset(),
    )
    server.set_identity_tokens([ua.UserNameIdentityToken])

    # 2) Importar Companion Specs + modelo XML común
    for spec in [
        "models/companion_specs/Opc.Ua.Di.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.IA.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.Machinery.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.Robotics.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.PackML.NodeSet2.xml",
    ]:
        await server.import_xml(spec, strict_mode=False)

    await server.import_xml("models/ProyectoOPCUA/proyectoopcua.xml", strict_mode=False)

    idx = await server.get_namespace_index("http://upv.es/paletizacion")
    idx_rob = await server.get_namespace_index("http://opcfoundation.org/UA/Robotics/")
    idx_di = await server.get_namespace_index("http://opcfoundation.org/UA/DI/")

    robot_obj = await server.nodes.objects.get_child([f"{idx}:Robot1"])

    # 3) Variables propias de Robot1 (del XML)
    node_estado = await robot_obj.get_child([f"{idx}:EstadoRobot"])
    node_cajas = await robot_obj.get_child([f"{idx}:CajasPaletizadas"])
    node_pale_act = await robot_obj.get_child([f"{idx}:CajasEnPaleActual"])
    node_capa = await robot_obj.get_child([f"{idx}:CapaActual"])
    node_progreso = await robot_obj.get_child([f"{idx}:ProgresoPale"])
    node_tiempo = await robot_obj.get_child([f"{idx}:TiempoCicloCaja"])
    node_patron = await robot_obj.get_child([f"{idx}:PatronActivo"])

    await node_estado.write_value("PICKING" if args.mock else "WAITING_BOX")
    await node_cajas.write_value(ua.Variant(0, ua.VariantType.UInt32))
    await node_pale_act.write_value(ua.Variant(0, ua.VariantType.UInt16))
    await node_capa.write_value(ua.Variant(1, ua.VariantType.UInt16))
    await node_progreso.write_value(ua.Variant(0.0, ua.VariantType.Double))
    await node_tiempo.write_value(ua.Variant(4.5, ua.VariantType.Double))
    await node_patron.write_value("PALET_1")
    await node_patron.set_writable()

    # 4) Variables estándar Companion Specs (Robotics + DI)
    await robot_obj.add_property(idx_di, "Manufacturer", ua.LocalizedText("ABB / UPV"))
    await robot_obj.add_property(idx_di, "Model", ua.LocalizedText("IRB 6700 Paletizacion"))
    await robot_obj.add_property(idx_di, "SerialNumber", "UPV-ROB-001")
    node_health = await robot_obj.add_variable(idx_di, "DeviceHealth", "NORMAL")

    node_actual_pos = await robot_obj.add_variable(
        idx_rob, "ActualPosition", ua.Variant([0.0] * 6, ua.VariantType.Double)
    )
    await robot_obj.add_variable(idx_rob, "MotionDeviceCategory", "ArticulatedRobot")
    node_in_control = await robot_obj.add_variable(idx_rob, "InControl", True)

    # 5) Emisor estándar OPC UA Alarms & Conditions (Part 9)
    evgen = await crear_emisor_alarma_ac(server, robot_obj)

    estado_interno = {
        "ultimo_patron": "PALET_1",
        "alarma_actual": None,
        "mock_modo": "NORMAL",  # NORMAL | WAITING_BOX | ERROR
        "cajas": 0,
        "cajas_pale": 0,
    }
    rws_lock = asyncio.Lock()

    async def actualizar_alarma_ac(nueva_condicion, mensaje: str, severidad: int):
        anterior = estado_interno["alarma_actual"]
        if nueva_condicion == anterior:
            return
        estado_interno["alarma_actual"] = nueva_condicion
        if nueva_condicion is not None:
            await emitir_alarma_ac(
                evgen,
                source_name="Robot1",
                condition_name=nueva_condicion,
                message=mensaje,
                severity=severidad,
                active=True,
            )
        elif anterior is not None:
            await emitir_alarma_ac(
                evgen,
                source_name="Robot1",
                condition_name=anterior,
                message="Condición normalizada en Robot1 (DeviceHealth=NORMAL).",
                severity=100,
                active=False,
                acked=True,
            )

    # 6) Método CambiarProgramaRobot enlazado del XML:
    #    Input: (NombrePatron: String)
    #    Output: (Exito: Boolean, PatronAnterior: String, Mensaje: String)
    metodo_prog = await robot_obj.get_child([f"{idx}:CambiarProgramaRobot"])

    @uamethod
    async def cambiar_programa_robot(parent, nombre_patron):
        anterior = estado_interno["ultimo_patron"]
        try:
            destino = normalizar_programa(nombre_patron)
            if not destino:
                return [
                    ua.Variant(False, ua.VariantType.Boolean),
                    ua.Variant(anterior, ua.VariantType.String),
                    ua.Variant(f"Programa no reconocido: {nombre_patron}", ua.VariantType.String),
                ]

            if not args.mock:
                async with rws_lock:
                    await asyncio.to_thread(escribir_rapid_rws, "PatronActivo", destino)

            estado_interno["ultimo_patron"] = destino
            await node_patron.write_value(ua.Variant(destino, ua.VariantType.String))
            print(f"[MÉTODO OPC UA] CambiarProgramaRobot('{nombre_patron}') -> {destino}")
            return [
                ua.Variant(True, ua.VariantType.Boolean),
                ua.Variant(anterior, ua.VariantType.String),
                ua.Variant(f"Robot cambiado a {destino}", ua.VariantType.String),
            ]
        except Exception as exc:
            print(f"[ERROR CambiarProgramaRobot]: {exc}")
            return [
                ua.Variant(False, ua.VariantType.Boolean),
                ua.Variant(anterior, ua.VariantType.String),
                ua.Variant(f"Error RWS: {exc}", ua.VariantType.String),
            ]

    server.link_method(metodo_prog, cambiar_programa_robot)

    async def bucle_rws():
        fallos_consecutivos = 0
        while True:
            try:
                async with rws_lock:
                    patron_opc = await node_patron.read_value()
                    destino_directo = normalizar_programa(patron_opc)
                    if destino_directo and destino_directo != estado_interno["ultimo_patron"]:
                        await asyncio.to_thread(escribir_rapid_rws, "PatronActivo", destino_directo)
                        estado_interno["ultimo_patron"] = destino_directo
                        await node_patron.write_value(ua.Variant(destino_directo, ua.VariantType.String))
                        print(f"[ESCRITURA OPC UA] PatronActivo cambiado a -> {destino_directo}")

                    estado_str = (await asyncio.to_thread(leer_rapid_rws, "EstadoRobot")).strip('"')
                    cajas_val = max(0, int(float(await asyncio.to_thread(leer_rapid_rws, "CajasPaletizadas"))))
                    pale_val = max(0, int(float(await asyncio.to_thread(leer_rapid_rws, "CajasEnPaleActual"))))
                    tiempo_val = float(await asyncio.to_thread(leer_rapid_rws, "TiempoCicloCaja"))
                    ejes_raw = await asyncio.to_thread(leer_rapid_rws, "PosicionEjes")
                    patron_rws = (await asyncio.to_thread(leer_rapid_rws, "PatronActivo")).strip('"')

                ejes_lista = [float(x) for x in json.loads(ejes_raw)][:6]
                while len(ejes_lista) < 6:
                    ejes_lista.append(0.0)
                fallos_consecutivos = 0

                capa_val = min(3, (pale_val // CAJAS_POR_CAPA) + 1)
                progreso_val = min(100.0, round((pale_val / CAJAS_POR_PALE) * 100.0, 2))

                await node_estado.write_value(ua.Variant(estado_str, ua.VariantType.String))
                await node_cajas.write_value(ua.Variant(cajas_val, ua.VariantType.UInt32))
                await node_pale_act.write_value(ua.Variant(pale_val, ua.VariantType.UInt16))
                await node_capa.write_value(ua.Variant(capa_val, ua.VariantType.UInt16))
                await node_progreso.write_value(ua.Variant(progreso_val, ua.VariantType.Double))
                await node_tiempo.write_value(ua.Variant(tiempo_val, ua.VariantType.Double))
                await node_actual_pos.write_value(ua.Variant(ejes_lista, ua.VariantType.Double))

                if estado_str == "ERROR":
                    await node_health.write_value("FAILURE")
                    await node_in_control.write_value(False)
                    await actualizar_alarma_ac("FalloRobot", "Fallo crítico en RobotStudio (EstadoRobot=ERROR)", 900)
                else:
                    await node_health.write_value("NORMAL")
                    await node_in_control.write_value(True)
                    await actualizar_alarma_ac(None, "", 100)

                if patron_rws and patron_rws != estado_interno["ultimo_patron"]:
                    estado_interno["ultimo_patron"] = patron_rws
                    await node_patron.write_value(ua.Variant(patron_rws, ua.VariantType.String))

            except Exception as exc:
                fallos_consecutivos += 1
                if fallos_consecutivos >= 3:
                    await node_health.write_value("OFF_SPEC")
                    await node_in_control.write_value(False)
                    await actualizar_alarma_ac("PerdidaRWS", f"Sin conexión RWS con RobotStudio ({args.rws_host})", 500)
                if fallos_consecutivos in (1, 3) or fallos_consecutivos % 20 == 0:
                    print(f"[Aviso RWS RobotStudio] {exc}")

            await asyncio.sleep(0.5)

    async def bucle_mock():
        paso = 0
        while True:
            await asyncio.sleep(2.0)
            try:
                modo = estado_interno["mock_modo"]
                if modo == "ERROR":
                    await node_estado.write_value("ERROR")
                    await node_health.write_value("FAILURE")
                    await node_in_control.write_value(False)
                    await actualizar_alarma_ac("FalloRobot", "Fallo simulado de robot (EstadoRobot=ERROR)", 900)
                    continue
                if modo == "WAITING_BOX":
                    await node_estado.write_value("WAITING_BOX")
                    await node_health.write_value("CHECK_FUNCTION")
                    await node_in_control.write_value(True)
                    continue

                await node_health.write_value("NORMAL")
                await node_in_control.write_value(True)
                await actualizar_alarma_ac(None, "", 100)

                paso += 1
                if paso % 2 == 1:
                    await node_estado.write_value("PICKING")
                    ejes = [15.0, -20.0, 35.0, 0.0, 45.0, 10.0]
                else:
                    estado_interno["cajas"] += 1
                    estado_interno["cajas_pale"] += 1
                    if estado_interno["cajas_pale"] >= CAJAS_POR_PALE:
                        await node_estado.write_value("PALLET_FULL")
                        estado_interno["cajas_pale"] = 0
                    else:
                        await node_estado.write_value("PLACING")
                    ejes = [-30.0, 10.0, 25.0, 5.0, 60.0, -15.0]

                pale_val = estado_interno["cajas_pale"]
                capa_val = min(3, (pale_val // CAJAS_POR_CAPA) + 1)
                progreso_val = min(100.0, round((pale_val / CAJAS_POR_PALE) * 100.0, 2))

                await node_cajas.write_value(ua.Variant(estado_interno["cajas"], ua.VariantType.UInt32))
                await node_pale_act.write_value(ua.Variant(pale_val, ua.VariantType.UInt16))
                await node_capa.write_value(ua.Variant(capa_val, ua.VariantType.UInt16))
                await node_progreso.write_value(ua.Variant(progreso_val, ua.VariantType.Double))
                await node_tiempo.write_value(ua.Variant(4.0, ua.VariantType.Double))
                await node_actual_pos.write_value(ua.Variant(ejes, ua.VariantType.Double))
            except Exception as exc:
                print(f"[ERROR bucle_mock] {exc}")

    modo_txt = "MODO MOCK (simulado)" if args.mock else f"PUENTE RWS -> {rws_base}"
    print(f"Servidor OPC UA Robot1 escuchando en {OPCUA_ENDPOINT} [{modo_txt}]")
    if args.mock:
        print("Comandos consola mock: n (normal) | w (WAITING_BOX) | e (ERROR + alarma A&C) | v (ver) | q (salir)")

    async with server:
        await activar_historico(
            server,
            robot_obj,
            [node_estado, node_cajas, node_pale_act, node_progreso, node_patron, node_health],
        )

        worker = asyncio.create_task(bucle_mock() if args.mock else bucle_rws())
        try:
            if args.mock:
                while True:
                    try:
                        cmd = (await asyncio.to_thread(input, "\nROBOT> ")).strip().lower()
                    except EOFError:
                        await asyncio.sleep(1)
                        continue
                    if cmd == "n":
                        estado_interno["mock_modo"] = "NORMAL"
                        print("-> Robot restaurado a modo NORMAL.")
                    elif cmd == "w":
                        estado_interno["mock_modo"] = "WAITING_BOX"
                        print("-> Robot en WAITING_BOX (simulación inanición).")
                    elif cmd == "e":
                        estado_interno["mock_modo"] = "ERROR"
                        print("-> Fallo de robot inyectado (ERROR + alarma A&C).")
                    elif cmd == "v":
                        print(
                            f"Estado={await node_estado.read_value()} | "
                            f"Cajas={await node_cajas.read_value()} | "
                            f"Pale={await node_pale_act.read_value()}/{CAJAS_POR_PALE} | "
                            f"Patron={await node_patron.read_value()} | "
                            f"Health={await node_health.read_value()}"
                        )
                    elif cmd == "q":
                        break
            else:
                await worker
        finally:
            worker.cancel()


if __name__ == "__main__":
    asyncio.run(main())
